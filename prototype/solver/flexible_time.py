"""Opt-in variable-time allocator that prioritizes weekly offering coverage."""

import time
from collections.abc import Callable

from ortools.sat.python import cp_model
from pydantic import BaseModel, Field, field_validator

from prototype.inputs.course_profiles import get_course_profile
from prototype.inputs.sections import get_section
from prototype.models import CourseProfile, Meeting, Room, Section
from prototype.solver.room_allocator import (
    Assignment,
    SolverResult,
    _candidate_rooms_for_meeting,
    _first_year_bonus,
    _resource_bonus,
    PREFERRED_BONUS,
)
from prototype.time_utils import to_minutes


class FlexibleTimePolicy(BaseModel):
    flexible_time: bool = False
    slot_minutes: int = Field(default=30, gt=0)
    minimum_meeting_minutes: int = Field(default=60, gt=0)
    owner_minimum_meeting_minutes: int = Field(default=120, gt=0)
    minimum_weekly_meetings_per_offering: int = Field(default=1, gt=0)

    @field_validator("slot_minutes")
    @classmethod
    def _slot_must_divide_day(cls, value: int) -> int:
        if 24 * 60 % value:
            raise ValueError("slot_minutes must divide 1440 minutes evenly")
        return value

    def validate_minimum_alignment(self) -> None:
        for field_name in ("minimum_meeting_minutes", "owner_minimum_meeting_minutes"):
            if getattr(self, field_name) % self.slot_minutes:
                raise ValueError(f"{field_name} must be a multiple of slot_minutes")


def _hhmm(minutes: int) -> str:
    minutes %= 24 * 60
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


class _StopAtKnownObjectiveBound(cp_model.CpSolverSolutionCallback):
    """Stop as soon as an incumbent reaches a model-independent upper bound."""

    def __init__(
        self,
        objective,
        upper_bound: int,
        snapshot_variables: list[cp_model.IntVar],
    ):
        super().__init__()
        self.objective = objective
        self.upper_bound = upper_bound
        self.snapshot_variables = snapshot_variables
        self.bound_reached = False
        self.solution_values: dict[int, int] | None = None

    def on_solution_callback(self) -> None:
        if self.value(self.objective) >= self.upper_bound:
            self.bound_reached = True
            # CpSolver's response after StopSearch() is not guaranteed to retain
            # the exact incumbent that triggered this callback. Preserve it now
            # for the next-stage hint and, if this is the final stage, export.
            self.solution_values = {
                variable.index: self.value(variable)
                for variable in self.snapshot_variables
            }
            self.stop_search()


def _replace_solution_hints(
    model: cp_model.CpModel,
    solver: cp_model.CpSolver,
    variables: list[cp_model.IntVar],
    solution_values: dict[int, int] | None = None,
) -> None:
    """Warm-start the next lexicographic stage from the current solution."""
    model.clear_hints()
    seen_indices = set()
    for variable in variables:
        if variable.index in seen_indices:
            continue
        seen_indices.add(variable.index)
        value = (
            solution_values[variable.index]
            if solution_values is not None
            else solver.value(variable)
        )
        model.add_hint(variable, value)


def solve_flexible_time_allocation(
    meetings: list[Meeting],
    rooms: list[Room],
    sections: dict[str, Section],
    course_profiles: dict[str, CourseProfile],
    policy: FlexibleTimePolicy,
    time_limit_seconds: float = 120,
    progress_callback: Callable[[int, int, str, str], None] | None = None,
) -> SolverResult:
    policy.validate_minimum_alignment()
    slot = policy.slot_minutes
    model = cp_model.CpModel()
    physical_indices = [
        index for index, meeting in enumerate(meetings)
        if meeting.modality in {"F2F", "HYBRID"}
    ]
    if not physical_indices:
        return SolverResult(
            assignments=[
                Assignment(meeting_index=index, room_code=meeting.room)
                for index, meeting in enumerate(meetings)
            ],
            status="OPTIMAL",
            is_optimal=True,
            wall_time_seconds=0.0,
            scheduled_meetings=list(meetings),
            adjustments=[],
            physical_offerings=0,
            covered_offerings=0,
            uncovered_offerings=0,
        )
    owner_rooms: dict[str, list[Room]] = {}
    for room in rooms:
        if room.owner_instructor:
            owner_rooms.setdefault(room.owner_instructor, []).append(room)

    active: dict[int, cp_model.IntVar] = {}
    start_vars: dict[int, cp_model.IntVar] = {}
    duration_vars: dict[int, cp_model.IntVar] = {}
    retained_duration_vars: dict[int, cp_model.IntVar] = {}
    shift_vars: dict[int, cp_model.IntVar] = {}
    end_vars: dict[int, cp_model.IntVar] = {}
    room_vars: dict[tuple[int, str], cp_model.IntVar] = {}
    candidates_by_meeting: dict[int, list[Room]] = {}
    original_bounds: dict[int, tuple[int, int]] = {}
    intervals_by_room = {room.room_code: [] for room in rooms}
    intervals_by_instructor: dict[str, list] = {}
    intervals_by_section: dict[str, list] = {}

    for index in physical_indices:
        meeting = meetings[index]
        original_start = to_minutes(meeting.day, meeting.start_time)
        original_end = to_minutes(meeting.day, meeting.end_time)
        if original_start % slot or original_end % slot:
            raise ValueError(
                f"{meeting.instructor}/{meeting.course_code}/{meeting.section}: "
                f"{meeting.start_time}-{meeting.end_time} is not aligned to {slot}-minute slots"
            )
        start_bound, end_bound = original_start // slot, original_end // slot
        original_bounds[index] = (start_bound, end_bound)
        owned = owner_rooms.get(meeting.instructor, [])
        minimum_minutes = (
            policy.owner_minimum_meeting_minutes if owned
            else policy.minimum_meeting_minutes
        )
        minimum_slots = minimum_minutes // slot
        maximum_slots = end_bound - start_bound

        is_active = model.NewBoolVar(f"active_{index}")
        active[index] = is_active
        if maximum_slots < minimum_slots:
            model.Add(is_active == 0)
            minimum_slots = max(1, maximum_slots)
        start = model.NewIntVar(start_bound, max(start_bound, end_bound - minimum_slots), f"start_{index}")
        duration = model.NewIntVar(minimum_slots, max(minimum_slots, maximum_slots), f"duration_{index}")
        end = model.NewIntVar(start_bound + minimum_slots, max(start_bound + minimum_slots, end_bound), f"end_{index}")
        start_vars[index], duration_vars[index], end_vars[index] = start, duration, end
        model.Add(end == start + duration)
        model.Add(end <= end_bound)
        retained_duration = model.NewIntVar(0, maximum_slots, f"retained_duration_{index}")
        model.Add(retained_duration == duration).OnlyEnforceIf(is_active)
        model.Add(retained_duration == 0).OnlyEnforceIf(is_active.Not())
        retained_duration_vars[index] = retained_duration
        shift = model.NewIntVar(0, maximum_slots, f"shift_{index}")
        model.Add(shift == start - start_bound).OnlyEnforceIf(is_active)
        model.Add(shift == 0).OnlyEnforceIf(is_active.Not())
        shift_vars[index] = shift

        section = get_section(sections, meeting.section)
        profile = get_course_profile(course_profiles, meeting.course_code)
        candidates = _candidate_rooms_for_meeting(section, profile, rooms, owned)
        candidates_by_meeting[index] = candidates
        choices = []
        for room in candidates:
            choice = model.NewBoolVar(f"assign_{index}_{room.room_code}")
            room_vars[(index, room.room_code)] = choice
            choices.append(choice)
            intervals_by_room[room.room_code].append(
                model.NewOptionalIntervalVar(start, duration, end, choice, f"room_interval_{index}_{room.room_code}")
            )
        model.Add(sum(choices) == is_active)
        shared_interval = model.NewOptionalIntervalVar(
            start, duration, end, is_active, f"meeting_interval_{index}"
        )
        intervals_by_instructor.setdefault(meeting.instructor, []).append(shared_interval)
        intervals_by_section.setdefault(meeting.section, []).append(shared_interval)

    for interval_group in (
        list(intervals_by_room.values())
        + list(intervals_by_instructor.values())
        + list(intervals_by_section.values())
    ):
        if interval_group:
            model.AddNoOverlap(interval_group)

    offering_indices: dict[tuple[str, str, str], list[int]] = {}
    for index in physical_indices:
        meeting = meetings[index]
        offering_indices.setdefault(
            (meeting.instructor, meeting.course_code, meeting.section), []
        ).append(index)
    covered_vars = {}
    for number, (offering, indices) in enumerate(offering_indices.items()):
        covered = model.NewBoolVar(f"covered_{number}")
        covered_vars[offering] = covered
        model.Add(sum(active[index] for index in indices) >= policy.minimum_weekly_meetings_per_offering * covered)
        model.Add(sum(active[index] for index in indices) <= len(indices) * covered)

    owner_offerings = [
        covered for offering, covered in covered_vars.items()
        if offering[0] in owner_rooms
    ]
    coverage_expr = sum(covered_vars.values())
    owner_coverage_expr = sum(owner_offerings)
    owner_minutes_expr = sum(
        retained_duration_vars[index] for index in physical_indices
        if meetings[index].instructor in owner_rooms
    )
    total_minutes_expr = sum(retained_duration_vars.values())

    shift_terms = list(shift_vars.values())
    gap_terms = []
    by_instructor_day: dict[tuple[str, str], list[int]] = {}
    for index in physical_indices:
        meeting = meetings[index]
        by_instructor_day.setdefault((meeting.instructor, meeting.day), []).append(index)
    for indices in by_instructor_day.values():
        indices.sort(key=lambda index: original_bounds[index][0])
        for left, right in zip(indices, indices[1:]):
            if original_bounds[left][1] > original_bounds[right][0]:
                continue
            both = model.NewBoolVar(f"both_{left}_{right}")
            model.Add(both <= active[left])
            model.Add(both <= active[right])
            model.Add(both >= active[left] + active[right] - 1)
            max_gap = original_bounds[right][1] - original_bounds[left][0]
            gap = model.NewIntVar(0, max_gap, f"gap_{left}_{right}")
            model.Add(gap == start_vars[right] - end_vars[left]).OnlyEnforceIf(both)
            model.Add(gap == 0).OnlyEnforceIf(both.Not())
            gap_terms.append(gap)

    room_preference_terms = []
    maximum_room_score_by_meeting: dict[int, int] = {}
    for index in physical_indices:
        meeting = meetings[index]
        section = get_section(sections, meeting.section)
        profile = get_course_profile(course_profiles, meeting.course_code)
        candidate_scores = []
        for room in candidates_by_meeting[index]:
            score = _resource_bonus(profile, room) + _first_year_bonus(meeting, profile, room)
            score -= min(room.capacity - section.headcount, PREFERRED_BONUS - 1)
            candidate_scores.append(score)
            room_preference_terms.append(room_vars[(index, room.room_code)] * score)
        maximum_room_score_by_meeting[index] = max([0, *candidate_scores])
    convenience_expr = -100 * sum(gap_terms) - sum(shift_terms) + sum(room_preference_terms)

    owner_maximum_minutes = sum(
        original_bounds[index][1] - original_bounds[index][0]
        for index in physical_indices
        if meetings[index].instructor in owner_rooms
    )
    total_maximum_minutes = sum(
        original_bounds[index][1] - original_bounds[index][0]
        for index in physical_indices
    )
    stages = [
        ("weekly offering coverage", coverage_expr, len(covered_vars), False),
        (
            "owner offering coverage", owner_coverage_expr,
            len(owner_offerings), not owner_offerings,
        ),
        (
            "owner teaching minutes", owner_minutes_expr,
            owner_maximum_minutes, owner_maximum_minutes == 0,
        ),
        ("total teaching minutes", total_minutes_expr, total_maximum_minutes, False),
        (
            "convenience and room preferences",
            convenience_expr,
            sum(maximum_room_score_by_meeting.values()),
            False,
        ),
    ]
    hint_variables = [
        *active.values(),
        *start_vars.values(),
        *duration_vars.values(),
        *retained_duration_vars.values(),
        *shift_vars.values(),
        *end_vars.values(),
        *room_vars.values(),
        *covered_vars.values(),
        *gap_terms,
    ]
    started = time.monotonic()
    final_solver = None
    final_status = cp_model.UNKNOWN
    final_solution_values: dict[int, int] | None = None
    final_objective_value: int | None = None
    all_stages_optimal = True
    for stage_index, (
        stage_name, objective, theoretical_upper_bound, is_constant,
    ) in enumerate(stages):
        if progress_callback:
            progress_callback(stage_index + 1, len(stages), stage_name, "optimizing")
        if is_constant:
            if progress_callback:
                progress_callback(
                    stage_index + 1, len(stages), stage_name, "optimal (known bound)",
                )
            if stage_index < len(stages) - 1:
                model.Add(objective == 0)
            continue
        remaining = time_limit_seconds - (time.monotonic() - started)
        if remaining <= 0:
            all_stages_optimal = False
            break
        model.Maximize(objective)
        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = remaining
        solver.parameters.num_search_workers = 8
        bound_stopper = _StopAtKnownObjectiveBound(
            objective, theoretical_upper_bound, hint_variables,
        )
        status = solver.solve(model, bound_stopper)
        final_solver, final_status = solver, status
        optimum = (
            theoretical_upper_bound if bound_stopper.bound_reached
            else int(round(solver.value(objective)))
            if status in (cp_model.OPTIMAL, cp_model.FEASIBLE)
            else None
        )
        known_bound_reached = (
            optimum is not None and optimum >= theoretical_upper_bound
        )
        if progress_callback:
            progress_callback(
                stage_index + 1, len(stages), stage_name,
                "optimal (known bound)" if known_bound_reached
                else "optimal" if status == cp_model.OPTIMAL
                else solver.StatusName(status).lower(),
            )
        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            all_stages_optimal = False
            break
        if status != cp_model.OPTIMAL and not known_bound_reached:
            all_stages_optimal = False
            break
        final_solution_values = bound_stopper.solution_values
        final_objective_value = optimum
        _replace_solution_hints(
            model, solver, hint_variables, bound_stopper.solution_values,
        )
        if stage_index < len(stages) - 1:
            model.Add(objective == optimum)

    if final_solver is None or final_status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        status_name = "UNKNOWN" if final_solver is None else final_solver.StatusName(final_status)
        assignments = [
            Assignment(
                meeting_index=index,
                room_code=meeting.room if meeting.modality not in {"F2F", "HYBRID"} else None,
                reasons=[] if meeting.modality not in {"F2F", "HYBRID"} else [f"flexible solver did not converge (status: {status_name})"],
            )
            for index, meeting in enumerate(meetings)
        ]
        return SolverResult(assignments=assignments, status=status_name, is_optimal=False)

    solver = final_solver
    def solution_value(variable: cp_model.IntVar) -> int:
        if final_solution_values is not None:
            return final_solution_values[variable.index]
        return solver.value(variable)

    active_indices = {
        index for index in physical_indices if solution_value(active[index])
    }
    covered_offerings = {
        offering for offering, indices in offering_indices.items()
        if any(index in active_indices for index in indices)
    }
    scheduled_meetings = list(meetings)
    assignments = []
    adjustments = []
    for index, meeting in enumerate(meetings):
        if index not in physical_indices:
            assignments.append(Assignment(meeting_index=index, room_code=meeting.room))
            continue
        offering = (meeting.instructor, meeting.course_code, meeting.section)
        original_start, original_end = original_bounds[index]
        if index in active_indices:
            scheduled_start = solution_value(start_vars[index]) * slot
            scheduled_end = solution_value(end_vars[index]) * slot
            room_code = next(
                room.room_code for room in candidates_by_meeting[index]
                if solution_value(room_vars[(index, room.room_code)])
            )
            adjusted = scheduled_start != original_start * slot or scheduled_end != original_end * slot
            scheduled_meetings[index] = Meeting.model_validate({
                **meeting.model_dump(),
                "start_time": _hhmm(scheduled_start),
                "end_time": _hhmm(scheduled_end),
                "room": None,
            })
            assignment = Assignment(
                meeting_index=index, room_code=room_code, adjusted=adjusted,
                original_start_time=meeting.start_time, original_end_time=meeting.end_time,
            )
            outcome = "ADJUSTED" if adjusted else "UNCHANGED"
            retained = scheduled_end - scheduled_start
        else:
            dropped = offering in covered_offerings
            assignment = Assignment(
                meeting_index=index, room_code=None, dropped_repeat=dropped,
                original_start_time=meeting.start_time, original_end_time=meeting.end_time,
                reasons=[
                    "optional repeated block dropped after weekly offering coverage was satisfied"
                    if dropped else
                    "weekly offering could not be covered within the selected rooms and availability windows"
                ],
            )
            outcome = "DROPPED_REPEAT" if dropped else "UNCOVERED"
            room_code = None
            retained = 0
        assignments.append(assignment)
        adjustments.append({
            "meeting_index": index,
            "instructor": meeting.instructor,
            "course_code": meeting.course_code,
            "section": meeting.section,
            "day": meeting.day,
            "original_start_time": meeting.start_time,
            "original_end_time": meeting.end_time,
            "scheduled_start_time": scheduled_meetings[index].start_time if index in active_indices else None,
            "scheduled_end_time": scheduled_meetings[index].end_time if index in active_indices else None,
            "room_code": room_code,
            "outcome": outcome,
            "retained_minutes": retained,
            "removed_minutes": (original_end - original_start) * slot - retained,
            "reason": "; ".join(assignment.reasons),
        })

    status_name = "OPTIMAL" if all_stages_optimal else solver.StatusName(final_status)
    return SolverResult(
        assignments=assignments,
        status=status_name,
        is_optimal=all_stages_optimal,
        time_limit_reached=not all_stages_optimal,
        wall_time_seconds=time.monotonic() - started,
        objective_value=(
            final_objective_value
            if final_objective_value is not None
            else solver.ObjectiveValue()
        ),
        best_objective_bound=(
            final_objective_value if all_stages_optimal
            else solver.BestObjectiveBound()
        ),
        scheduled_meetings=scheduled_meetings,
        adjustments=adjustments,
        physical_offerings=len(offering_indices),
        covered_offerings=len(covered_offerings),
        uncovered_offerings=len(offering_indices) - len(covered_offerings),
    )
