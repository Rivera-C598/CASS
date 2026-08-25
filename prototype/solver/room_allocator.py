from ortools.sat.python import cp_model
from pydantic import BaseModel, Field

from prototype.models import Meeting, Room, Section, CourseProfile
from prototype.time_utils import to_minutes
from prototype.solver.candidates import candidate_rooms, meets_min_resources
from prototype.inputs.sections import get_section
from prototype.inputs.course_profiles import get_course_profile

# Escape-valve design: every F2F meeting gets an "unassigned" boolean alongside
# its room-choice booleans, with a huge negative weight on being unassigned.
# This keeps the model always feasible (room conflicts never make the whole
# solve fail) while still making the solver work as hard as possible to avoid
# leaving a meeting unassigned -- exactly the "report UNSATISFIED, never crash"
# behavior design doc §7 and §10 require.
UNASSIGNED_PENALTY = 1_000_000
STRONGLY_PREFERRED_BONUS = 50
PREFERRED_BONUS = 5
FIRST_YEAR_PRIORITY_BONUS = 20


class Assignment(BaseModel):
    meeting_index: int
    room_code: str | None = None
    reasons: list[str] = Field(default_factory=list)


class SolverResult(BaseModel):
    """Allocation plus the evidence needed to judge whether it is final.

    Sequence methods preserve the original list-like API while callers migrate
    to the explicit `assignments` field.
    """
    assignments: list[Assignment] = Field(default_factory=list)
    status: str
    is_optimal: bool
    time_limit_reached: bool = False
    wall_time_seconds: float = 0.0
    objective_value: float | None = None
    best_objective_bound: float | None = None

    def __iter__(self):
        return iter(self.assignments)

    def __len__(self) -> int:
        return len(self.assignments)

    def __getitem__(self, index):
        return self.assignments[index]


def _resource_bonus(profile: CourseProfile, room: Room) -> int:
    bonus = 0
    is_comlab = room.room_type == "COMPUTER_LAB"
    is_specialized = room.room_type == "SPECIALIZED_LAB"
    if profile.comlab_requirement == "STRONGLY_PREFERRED" and is_comlab:
        bonus += STRONGLY_PREFERRED_BONUS
    if profile.specialized_requirement == "STRONGLY_PREFERRED" and is_specialized:
        bonus += STRONGLY_PREFERRED_BONUS
    if profile.comlab_requirement == "PREFERRED" and is_comlab:
        bonus += PREFERRED_BONUS
    if profile.specialized_requirement == "PREFERRED" and is_specialized:
        bonus += PREFERRED_BONUS
    return bonus


def _first_year_bonus(meeting: Meeting, profile: CourseProfile, room: Room) -> int:
    # year_level lives on Meeting (per-offering), not Section (per-cohort roster) --
    # Section only carries section_code/headcount, so this reads meeting.year_level.
    is_comlab = room.room_type == "COMPUTER_LAB"
    wants_comlab = profile.comlab_requirement in ("STRONGLY_PREFERRED", "PREFERRED")
    if meeting.year_level == 1 and is_comlab and wants_comlab:
        return FIRST_YEAR_PRIORITY_BONUS
    return 0


def explain_unsatisfied(section: Section, profile: CourseProfile, rooms: list[Room]) -> list[str]:
    """Per-room reasons for the CONFLICTS sheet (design doc §7/§9, parent doc §40
    style). A candidate room that's simply not chosen is reported as lost to a
    higher-priority assignment -- the only other reasons a room can be excluded
    are structural (capacity, required type, required resource)."""
    if not rooms:
        # An empty/misloaded room roster is a real, diagnosable condition -- report
        # it explicitly rather than returning [] (design's "never a silent failure"
        # principle would otherwise be violated by the CONFLICTS sheet showing a
        # bare "unassigned, no reason given").
        return ["no rooms configured"]
    reasons = []
    for room in rooms:
        if room.capacity < section.headcount:
            reasons.append(f"{room.room_code}: capacity {room.capacity} < required {section.headcount}")
        elif profile.comlab_requirement == "REQUIRED" and room.room_type != "COMPUTER_LAB":
            reasons.append(f"{room.room_code}: not a COMPUTER_LAB (required)")
        elif profile.specialized_requirement == "REQUIRED" and room.room_type != "SPECIALIZED_LAB":
            reasons.append(f"{room.room_code}: not a SPECIALIZED_LAB (required)")
        elif not meets_min_resources(room, profile.min_resources):
            reasons.append(f"{room.room_code}: missing required resources {profile.min_resources}")
        else:
            reasons.append(f"{room.room_code}: occupied by a higher-priority assignment at this time")
    return reasons


def solve_room_allocation(
    meetings: list[Meeting],
    rooms: list[Room],
    sections: dict[str, Section],
    course_profiles: dict[str, CourseProfile],
    time_limit_seconds: float = 120,
) -> SolverResult:
    model = cp_model.CpModel()
    assign_vars: dict[tuple[int, str], cp_model.IntVar] = {}
    unassigned_vars: dict[int, cp_model.IntVar] = {}
    intervals_by_room: dict[str, list] = {room.room_code: [] for room in rooms}
    # HYBRID still has a physical attendance component, so it consumes a room
    # and participates in NoOverlap exactly like F2F. ONLINE/ALM do not.
    physical_indices = [i for i, m in enumerate(meetings) if m.modality in {"F2F", "HYBRID"}]

    for i in physical_indices:
        meeting = meetings[i]
        section = get_section(sections, meeting.section)
        profile = get_course_profile(course_profiles, meeting.course_code)
        candidates = candidate_rooms(section, profile, rooms)
        u = model.NewBoolVar(f"unassigned_{i}")
        unassigned_vars[i] = u
        room_bools = []
        start = to_minutes(meeting.day, meeting.start_time)
        end = to_minutes(meeting.day, meeting.end_time)
        for room in candidates:
            x = model.NewBoolVar(f"assign_{i}_{room.room_code}")
            assign_vars[(i, room.room_code)] = x
            room_bools.append(x)
            interval = model.NewOptionalIntervalVar(start, end - start, end, x, f"interval_{i}_{room.room_code}")
            intervals_by_room[room.room_code].append(interval)
        model.Add(sum(room_bools) + u == 1)

    for intervals in intervals_by_room.values():
        if intervals:
            model.AddNoOverlap(intervals)

    objective_terms = []
    for i in physical_indices:
        meeting = meetings[i]
        section = get_section(sections, meeting.section)
        profile = get_course_profile(course_profiles, meeting.course_code)
        objective_terms.append(unassigned_vars[i] * (-UNASSIGNED_PENALTY))
        for room in candidate_rooms(section, profile, rooms):
            x = assign_vars[(i, room.room_code)]
            weight = _resource_bonus(profile, room) + _first_year_bonus(meeting, profile, room)
            # Capacity-tightness is the lowest-priority tier (design doc §7, S007) --
            # it must only break ties among rooms that already satisfy every tier
            # above it, never outweigh them. Clamped to strictly less than
            # PREFERRED_BONUS so an oversized room's capacity slack (unbounded,
            # since real room rosters have real spread) can never overpower a
            # STRONGLY_PREFERRED/first-year match the way an unclamped subtraction
            # would (caught by code review: a 200-capacity COMLAB losing to a
            # snug 21-capacity CLASSROOM for a 20-student STRONGLY_PREFERRED
            # comlab course, silently inverting the documented tier order).
            capacity_slack = room.capacity - section.headcount  # >= 0, candidate_rooms already filtered
            weight -= min(capacity_slack, PREFERRED_BONUS - 1)
            objective_terms.append(x * weight)

    if objective_terms:
        model.Maximize(sum(objective_terms))

    solver = cp_model.CpSolver()
    # Found in whole-system review: 30s was nowhere near enough at real-university
    # scale (~800 F2F meetings, ~90 rooms) -- the same real input produced wildly
    # different assigned-counts across repeated runs (0/800, 77/800, 772/800),
    # because CP-SAT was hitting the time limit before proving optimality, not
    # because the model genuinely differed run to run. Confirmed 120s reliably
    # reaches OPTIMAL (800/800) on that same real dataset. num_search_workers is
    # pinned (not left at the "auto" default) so search behavior doesn't also vary
    # with whatever core count/contention happens to be available on a given run.
    solver.parameters.max_time_in_seconds = time_limit_seconds
    solver.parameters.num_search_workers = 8
    status = solver.Solve(model)
    status_name = solver.StatusName(status)
    wall_time = solver.WallTime()

    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        # The model is provably always feasible (every meeting's escape-valve
        # "unassigned" boolean has no other constraint on it), so this should
        # never actually happen at this project's scale -- but solver.Value(x)
        # does NOT raise on an UNKNOWN/unsolved status, it silently returns 0
        # for every variable, which would otherwise make every F2F meeting look
        # like a genuine room conflict ("occupied by a higher-priority
        # assignment") instead of the real cause (solver didn't converge in
        # time). Surface that distinctly rather than trusting fabricated values.
        status_name = solver.StatusName(status)
        assignments = []
        for i, meeting in enumerate(meetings):
            if i not in physical_indices:
                assignments.append(Assignment(meeting_index=i, room_code=meeting.room, reasons=[]))
            else:
                assignments.append(Assignment(
                    meeting_index=i, room_code=None,
                    reasons=[f"solver did not converge (status: {status_name})"],
                ))
        return SolverResult(
            assignments=assignments,
            status=status_name,
            is_optimal=False,
            wall_time_seconds=wall_time,
        )

    # status == FEASIBLE means the time limit was hit before the solver could
    # prove optimality -- a real result exists, but explain_unsatisfied()'s
    # "occupied by a higher-priority assignment" reason can be flatly WRONG in
    # this case: the room may simply never have been explored, not actually
    # occupied. Found in whole-system review (real 30s-budget runs produced
    # hundreds of plausible-looking-but-inaccurate reasons this way). Flag it
    # honestly instead of letting a time-limited result masquerade as a
    # confidently-explained room shortage.
    time_limited = status == cp_model.FEASIBLE

    assignments = []
    for i, meeting in enumerate(meetings):
        if i not in physical_indices:
            assignments.append(Assignment(meeting_index=i, room_code=meeting.room, reasons=[]))
            continue
        section = get_section(sections, meeting.section)
        profile = get_course_profile(course_profiles, meeting.course_code)
        assigned_room = None
        for room in candidate_rooms(section, profile, rooms):
            var = assign_vars.get((i, room.room_code))
            if var is not None and solver.Value(var) == 1:
                assigned_room = room.room_code
                break
        if assigned_room is not None:
            assignments.append(Assignment(meeting_index=i, room_code=assigned_room, reasons=[]))
        else:
            reasons = explain_unsatisfied(section, profile, rooms)
            if time_limited:
                reasons = [
                    "NOTE: solver hit its time limit before proving optimality -- "
                    "the reasons below may be inaccurate (a room may simply not have "
                    "been explored yet, not genuinely occupied). Re-running or raising "
                    "time_limit_seconds may resolve this."
                ] + reasons
            assignments.append(Assignment(meeting_index=i, room_code=None, reasons=reasons))
    return SolverResult(
        assignments=assignments,
        status=status_name,
        is_optimal=status == cp_model.OPTIMAL,
        time_limit_reached=time_limited,
        wall_time_seconds=wall_time,
        objective_value=solver.ObjectiveValue(),
        best_objective_bound=solver.BestObjectiveBound(),
    )
