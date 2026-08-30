from ortools.sat.python import cp_model
from pydantic import BaseModel, Field

from prototype.models import CourseProfile, Day, Meeting, Room, Section
from prototype.time_utils import to_minutes
from prototype.solver.candidates import (
    candidate_rooms,
    has_specialized_resource,
    meets_min_resources,
    room_available_for_instructor,
)
from prototype.inputs.sections import get_section
from prototype.inputs.course_profiles import get_course_profile

# Escape-valve design: every physical meeting gets an "unassigned" boolean
# alongside its room-choice booleans. Dynamic, dominance-safe penalties below
# keep the model feasible while enforcing the institutional priority order:
# owner meetings first, then total assigned, then REQUIRED needs, then ordinary
# room preferences. Fixed bonuses cannot enforce that order in a global
# objective because many lower-priority meetings can otherwise outscore one
# owner meeting.
STRONGLY_PREFERRED_BONUS = 50
PREFERRED_BONUS = 5
FIRST_YEAR_PRIORITY_BONUS = 20
LAST_RESORT_PENALTY = 500
MAX_TRAVEL_PENALTY = 500


def _room_desirability_penalty(room: Room) -> int:
    return (
        (LAST_RESORT_PENALTY if room.use_priority == "LAST_RESORT" else 0)
        + min(room.travel_penalty, MAX_TRAVEL_PENALTY)
    )


class Assignment(BaseModel):
    meeting_index: int
    room_code: str | None = None
    reasons: list[str] = Field(default_factory=list)
    dropped_repeat: bool = False
    adjusted: bool = False
    locked: bool = False
    original_start_time: str | None = None
    original_end_time: str | None = None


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
    scheduled_meetings: list[Meeting] | None = None
    adjustments: list[dict] = Field(default_factory=list)
    physical_offerings: int | None = None
    covered_offerings: int | None = None
    uncovered_offerings: int | None = None
    requested_room_matches: int | None = None
    requested_room_assignments: int | None = None
    preferred_type_matches: int | None = None
    preferred_type_assignments: int | None = None
    last_resort_assignments: int | None = None
    historical_room_matches: int | None = None
    historical_room_assignments: int | None = None
    coverage_by_priority: dict[str, dict[str, int]] = Field(default_factory=dict)

    def __iter__(self):
        return iter(self.assignments)

    def __len__(self) -> int:
        return len(self.assignments)

    def __getitem__(self, index):
        return self.assignments[index]


def _resource_bonus(profile: CourseProfile, room: Room) -> int:
    bonus = 0
    is_comlab = room.room_type == "COMPUTER_LAB"
    is_specialized = (
        room.room_type == "SPECIALIZED_LAB"
        and has_specialized_resource(room, profile)
    )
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


def _has_required_need(profile: CourseProfile) -> bool:
    return (
        profile.comlab_requirement == "REQUIRED"
        or profile.specialized_requirement == "REQUIRED"
        or bool(profile.min_resources)
    )


def _candidate_rooms_for_meeting(
    section: Section,
    profile: CourseProfile,
    rooms: list[Room],
    owned_rooms: list[Room],
    day: Day,
    instructor: str,
) -> list[Room]:
    """Apply structural room rules plus the institution's owner placement rule.

    An instructor with one or more owned rooms may only be placed in those
    rooms. Non-owners still see owned rooms as ordinary candidates, so those
    rooms remain shareable whenever no owner meeting overlaps the slot.
    """
    structural_candidates = candidate_rooms(
        section, profile, rooms, day=day, instructor=instructor,
    )
    if not owned_rooms:
        return structural_candidates
    owned_codes = {room.room_code for room in owned_rooms}
    return [room for room in structural_candidates if room.room_code in owned_codes]


def explain_unsatisfied(
    meeting: Meeting,
    section: Section,
    profile: CourseProfile,
    rooms: list[Room],
    owned_rooms: list[Room],
    meeting_bounds: tuple[int, int],
    occupancy_by_room_day: dict[tuple[str, str], list[tuple[int, int, Meeting]]],
) -> list[str]:
    """Return structural and solved-occupancy reasons for an unassigned meeting."""
    if not rooms:
        # An empty/misloaded room roster is a real, diagnosable condition -- report
        # it explicitly rather than returning [] (design's "never a silent failure"
        # principle would otherwise be violated by the CONFLICTS sheet showing a
        # bare "unassigned, no reason given").
        return ["no rooms configured"]
    reasons = []
    owned_codes = {room.room_code for room in owned_rooms}
    for room in rooms:
        if owned_rooms and room.room_code not in owned_codes:
            reasons.append(
                f"{room.room_code}: not owned by {meeting.instructor}; owner instructors "
                f"are restricted to {sorted(owned_codes)}"
            )
        elif not room_available_for_instructor(room, meeting.day, meeting.instructor):
            reserved_for = room.reserved_instructor_by_day.get(meeting.day)
            reasons.append(
                f"{room.room_code}: reserved for {reserved_for} on {meeting.day}"
                if reserved_for
                else f"{room.room_code}: unavailable on {meeting.day}"
            )
        elif room.capacity < section.headcount:
            reasons.append(f"{room.room_code}: capacity {room.capacity} < required {section.headcount}")
        elif (
            room.allowed_course_codes
            and profile.course_code.casefold()
            not in {course_code.casefold() for course_code in room.allowed_course_codes}
        ):
            reasons.append(
                f"{room.room_code}: restricted to courses {room.allowed_course_codes}"
            )
        elif profile.comlab_requirement == "REQUIRED" and room.room_type != "COMPUTER_LAB":
            reasons.append(f"{room.room_code}: not a COMPUTER_LAB (required)")
        elif profile.specialized_requirement == "REQUIRED" and (
            room.room_type != "SPECIALIZED_LAB"
            or not has_specialized_resource(room, profile)
        ):
            required = (
                f" with resource {profile.specialized_resource!r}"
                if profile.specialized_resource else ""
            )
            reasons.append(f"{room.room_code}: not a SPECIALIZED_LAB{required} (required)")
        elif not meets_min_resources(room, profile.min_resources):
            reasons.append(f"{room.room_code}: missing required resources {profile.min_resources}")
        else:
            occupant = None
            meeting_start, meeting_end = meeting_bounds
            for other_start, other_end, other in occupancy_by_room_day.get(
                (room.room_code, meeting.day), []
            ):
                if meeting_start < other_end and other_start < meeting_end:
                    occupant = other
                    break
            if occupant is not None and room.owner_instructor == occupant.instructor:
                reasons.append(
                    f"{room.room_code}: occupied by owner {room.owner_instructor} at this time"
                )
            elif occupant is not None:
                reasons.append(
                    f"{room.room_code}: occupied by {occupant.instructor} at this time"
                )
            elif room.owner_instructor and room.owner_instructor != meeting.instructor:
                reasons.append(
                    f"{room.room_code}: owned by {room.owner_instructor}; no conflicting "
                    "occupant was found in this solution"
                )
            else:
                reasons.append(f"{room.room_code}: no conflicting occupant was found in this solution")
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
    candidates_by_meeting: dict[int, list[Room]] = {}
    profiles_by_meeting: dict[int, CourseProfile] = {}
    meeting_bounds_by_index: dict[int, tuple[int, int]] = {}
    intervals_by_room: dict[str, list] = {room.room_code: [] for room in rooms}
    owned_rooms_by_instructor: dict[str, list[Room]] = {}
    for room in rooms:
        if room.owner_instructor:
            owned_rooms_by_instructor.setdefault(room.owner_instructor, []).append(room)
    # HYBRID still has a physical attendance component, so it consumes a room
    # and participates in NoOverlap exactly like F2F. ONLINE/ALM do not.
    physical_indices = [i for i, m in enumerate(meetings) if m.modality in {"F2F", "HYBRID"}]

    for i in physical_indices:
        meeting = meetings[i]
        section = get_section(sections, meeting.section)
        profile = get_course_profile(course_profiles, meeting.course_code)
        profiles_by_meeting[i] = profile
        owned_rooms = owned_rooms_by_instructor.get(meeting.instructor, [])
        candidates = _candidate_rooms_for_meeting(
            section, profile, rooms, owned_rooms, meeting.day, meeting.instructor,
        )
        candidates_by_meeting[i] = candidates
        u = model.NewBoolVar(f"unassigned_{i}")
        unassigned_vars[i] = u
        room_bools = []
        start = to_minutes(meeting.day, meeting.start_time)
        end = to_minutes(meeting.day, meeting.end_time)
        meeting_bounds_by_index[i] = (start, end)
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

    # Each penalty dominates the maximum combined movement of every tier below
    # it. This makes the global objective truly hierarchical: many ordinary
    # preferences cannot add up and displace one owner meeting.
    physical_count = max(1, len(physical_indices))
    max_preference_swing = physical_count * (
        STRONGLY_PREFERRED_BONUS + FIRST_YEAR_PRIORITY_BONUS + PREFERRED_BONUS - 1
        + LAST_RESORT_PENALTY + MAX_TRAVEL_PENALTY
    )
    required_penalty = max_preference_swing + 1
    assignment_penalty = physical_count * required_penalty + max_preference_swing + 1
    owner_penalty = (
        physical_count * assignment_penalty
        + physical_count * required_penalty
        + max_preference_swing
        + 1
    )

    objective_terms = []
    for i in physical_indices:
        meeting = meetings[i]
        section = get_section(sections, meeting.section)
        profile = profiles_by_meeting[i]
        unassigned_weight = assignment_penalty
        if _has_required_need(profile):
            unassigned_weight += required_penalty
        if owned_rooms_by_instructor.get(meeting.instructor):
            unassigned_weight += owner_penalty
        objective_terms.append(unassigned_vars[i] * (-unassigned_weight))
        for room in candidates_by_meeting[i]:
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
            weight -= _room_desirability_penalty(room)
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

    assigned_room_by_index: dict[int, str | None] = {}
    for i, meeting in enumerate(meetings):
        if i not in physical_indices:
            assigned_room_by_index[i] = meeting.room
            continue
        assigned_room = None
        for room in candidates_by_meeting[i]:
            var = assign_vars.get((i, room.room_code))
            if var is not None and solver.Value(var) == 1:
                assigned_room = room.room_code
                break
        assigned_room_by_index[i] = assigned_room

    occupancy_by_room_day: dict[
        tuple[str, str], list[tuple[int, int, Meeting]]
    ] = {}
    for index in physical_indices:
        room_code = assigned_room_by_index[index]
        if room_code is None:
            continue
        start, end = meeting_bounds_by_index[index]
        meeting = meetings[index]
        occupancy_by_room_day.setdefault((room_code, meeting.day), []).append(
            (start, end, meeting)
        )

    assignments = []
    for i, meeting in enumerate(meetings):
        assigned_room = assigned_room_by_index[i]
        if i not in physical_indices:
            assignments.append(Assignment(meeting_index=i, room_code=assigned_room, reasons=[]))
            continue
        if assigned_room is not None:
            assignments.append(Assignment(meeting_index=i, room_code=assigned_room, reasons=[]))
        else:
            section = get_section(sections, meeting.section)
            profile = profiles_by_meeting[i]
            reasons = explain_unsatisfied(
                meeting,
                section,
                profile,
                rooms,
                owned_rooms=owned_rooms_by_instructor.get(meeting.instructor, []),
                meeting_bounds=meeting_bounds_by_index[i],
                occupancy_by_room_day=occupancy_by_room_day,
            )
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
