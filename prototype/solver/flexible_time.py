"""Opt-in variable-time allocator that prioritizes weekly offering coverage."""

import time
from collections.abc import Callable

from ortools.sat.python import cp_model
from pydantic import BaseModel, Field, field_validator, model_validator

from prototype.inputs.course_profiles import get_course_profile
from prototype.inputs.sections import get_section
from prototype.models import CourseProfile, LockedAssignment, Meeting, Room, RoomType, Section
from prototype.solver.room_allocator import (
    Assignment,
    SolverResult,
    _candidate_rooms_for_meeting,
    _first_year_bonus,
    _room_desirability_penalty,
    _resource_bonus,
    PREFERRED_BONUS,
)
from prototype.solver.candidates import room_available_for_instructor
from prototype.time_utils import to_minutes


class InstructorPreference(BaseModel):
    preferred_room_codes: list[str] = Field(default_factory=list)
    preferred_room_types: list[RoomType] = Field(default_factory=list)
    preferred_zones: list[str] = Field(default_factory=list)

    @field_validator("preferred_room_codes", "preferred_zones")
    @classmethod
    def _normalize_text_lists(cls, values: list[str]) -> list[str]:
        normalized = [value.strip() for value in values]
        if any(not value for value in normalized):
            raise ValueError("preference lists cannot contain empty values")
        if len(normalized) != len(set(normalized)):
            raise ValueError("preference lists cannot contain duplicates")
        return normalized

    @field_validator("preferred_room_types")
    @classmethod
    def _unique_room_types(cls, values: list[RoomType]) -> list[RoomType]:
        if len(values) != len(set(values)):
            raise ValueError("preferred_room_types cannot contain duplicates")
        return values


class OfferingRoomPreference(BaseModel):
    instructor: str
    course_code: str
    section: str
    preferred_room_codes: list[str]

    @field_validator("instructor", "course_code", "section")
    @classmethod
    def _normalize_identity(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("offering room preference identity fields cannot be empty")
        return value

    @field_validator("preferred_room_codes")
    @classmethod
    def _normalize_rooms(cls, values: list[str]) -> list[str]:
        normalized = [value.strip() for value in values]
        if not normalized or any(not value for value in normalized):
            raise ValueError("offering room preferences need at least one non-empty room code")
        if len(normalized) != len(set(normalized)):
            raise ValueError("offering room preference codes cannot contain duplicates")
        return normalized

    def key(self) -> tuple[str, str, str]:
        return self.instructor, self.course_code, self.section


class FlexibleTimePolicy(BaseModel):
    flexible_time: bool = False
    slot_minutes: int = Field(default=30, gt=0)
    minimum_meeting_minutes: int = Field(default=60, gt=0)
    owner_minimum_meeting_minutes: int = Field(default=120, gt=0)
    minimum_weekly_meetings_per_offering: int = Field(default=1, gt=0)
    num_search_workers: int = Field(default=8, ge=1, le=64)
    final_stage_reserve_seconds: float = Field(default=0, ge=0)
    instructor_room_preferences: dict[str, str] = Field(default_factory=dict)
    instructor_preferences: dict[str, InstructorPreference] = Field(default_factory=dict)
    offering_room_preferences: list[OfferingRoomPreference] = Field(default_factory=list)

    @field_validator("instructor_room_preferences", mode="before")
    @classmethod
    def _normalize_room_preferences(cls, value):
        if not isinstance(value, dict):
            return value
        normalized = {}
        for instructor, room_code in value.items():
            if not isinstance(instructor, str) or not instructor.strip():
                raise ValueError("instructor room preference names must be non-empty strings")
            if not isinstance(room_code, str) or not room_code.strip():
                raise ValueError("instructor room preference room codes must be non-empty strings")
            clean_instructor = instructor.strip()
            if clean_instructor in normalized:
                raise ValueError(
                    f"duplicate instructor room preference after trimming: {clean_instructor!r}"
                )
            normalized[clean_instructor] = room_code.strip()
        return normalized

    @field_validator("instructor_preferences", mode="before")
    @classmethod
    def _normalize_instructor_preferences(cls, value):
        if not isinstance(value, dict):
            return value
        normalized = {}
        for instructor, preference in value.items():
            if not isinstance(instructor, str) or not instructor.strip():
                raise ValueError("instructor preference names must be non-empty strings")
            clean_instructor = instructor.strip()
            if clean_instructor in normalized:
                raise ValueError(
                    f"duplicate instructor preference after trimming: {clean_instructor!r}"
                )
            normalized[clean_instructor] = preference
        return normalized

    def preference_for(self, instructor: str) -> InstructorPreference:
        preference = self.instructor_preferences.get(instructor, InstructorPreference())
        legacy_room = self.instructor_room_preferences.get(instructor)
        if legacy_room and legacy_room not in preference.preferred_room_codes:
            preference = preference.model_copy(update={
                "preferred_room_codes": [legacy_room, *preference.preferred_room_codes],
            })
        return preference

    @model_validator(mode="after")
    def _unique_offering_room_preferences(self) -> "FlexibleTimePolicy":
        keys = [preference.key() for preference in self.offering_room_preferences]
        if len(keys) != len(set(keys)):
            raise ValueError("offering_room_preferences contains duplicate offerings")
        return self

    def historical_rooms_for(self, meeting: Meeting) -> set[str]:
        key = (meeting.instructor, meeting.course_code, meeting.section)
        return {
            room_code
            for preference in self.offering_room_preferences
            if preference.key() == key
            for room_code in preference.preferred_room_codes
        }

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


def _time_limit_for_stage(
    remaining_seconds: float,
    stage_index: int,
    stage_count: int,
    final_stage_reserve_seconds: float,
) -> float:
    """Reserve time for the final convenience stage when solving the
    penultimate teaching-minutes stage.

    At most half of the currently remaining budget is reserved so short runs
    still give the higher-priority teaching-minutes stage meaningful search
    time. Other stages receive the full remaining global budget.
    """
    if stage_index != stage_count - 2 or final_stage_reserve_seconds <= 0:
        return remaining_seconds
    reserved = min(final_stage_reserve_seconds, remaining_seconds / 2)
    return max(0.001, remaining_seconds - reserved)


def _continue_with_reserved_final_stage(
    status: cp_model.CpSolverStatus,
    known_bound_reached: bool,
    stage_index: int,
    stage_count: int,
    final_stage_reserve_seconds: float,
) -> bool:
    return (
        status == cp_model.FEASIBLE
        and not known_bound_reached
        and stage_index == stage_count - 2
        and final_stage_reserve_seconds > 0
    )


def _overall_status_name(all_stages_optimal: bool) -> str:
    """Report lexicographic optimality, not only the last stage's status."""
    return "OPTIMAL" if all_stages_optimal else "FEASIBLE"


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
    locked_assignments: list[LockedAssignment] | None = None,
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
            requested_room_matches=0,
            requested_room_assignments=0,
            preferred_type_matches=0,
            preferred_type_assignments=0,
            last_resort_assignments=0,
        )
    owner_rooms: dict[str, list[Room]] = {}
    for room in rooms:
        if room.owner_instructor:
            owner_rooms.setdefault(room.owner_instructor, []).append(room)
    historical_rooms_by_offering = {
        preference.key(): set(preference.preferred_room_codes)
        for preference in policy.offering_room_preferences
    }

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

    locked_assignments = locked_assignments or []
    room_by_code = {room.room_code: room for room in rooms}
    for number, lock in enumerate(locked_assignments):
        locked_room = room_by_code.get(lock.room_code)
        if locked_room and not room_available_for_instructor(
            locked_room, lock.day, lock.instructor,
        ):
            reserved_for = locked_room.reserved_instructor_by_day.get(lock.day)
            availability_reason = (
                f"reserved for {reserved_for} on {lock.day}"
                if reserved_for
                else f"unavailable on {lock.day}"
            )
            raise ValueError(
                f"locked assignment {lock.instructor}/{lock.course_code}/{lock.section}: "
                f"{lock.room_code} is {availability_reason}"
            )
        locked_start = to_minutes(lock.day, lock.start_time)
        locked_end = to_minutes(lock.day, lock.end_time)
        if locked_start % slot or locked_end % slot:
            raise ValueError(
                f"locked assignment {lock.instructor}/{lock.course_code}/{lock.section}: "
                f"{lock.start_time}-{lock.end_time} is not aligned to {slot}-minute slots"
            )
        start_bound, end_bound = locked_start // slot, locked_end // slot
        interval = model.NewIntervalVar(
            start_bound, end_bound - start_bound, end_bound, f"locked_{number}",
        )
        intervals_by_instructor.setdefault(lock.instructor, []).append(interval)
        intervals_by_section.setdefault(lock.section, []).append(interval)
        if lock.room_code in intervals_by_room:
            intervals_by_room[lock.room_code].append(interval)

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
        maximum_slots = end_bound - start_bound
        # The configured owner minimum limits how far a longer block may be
        # trimmed; it must not invalidate a source meeting that was already
        # shorter than that minimum (for example, a legitimate one-hour owner
        # lecture). In that case the full original block is the minimum.
        minimum_slots = min(minimum_minutes // slot, maximum_slots)

        is_active = model.NewBoolVar(f"active_{index}")
        active[index] = is_active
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
        candidates = _candidate_rooms_for_meeting(
            section, profile, rooms, owned, meeting.day, meeting.instructor,
        )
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

    critical_coverage = sum(
        covered for offering, covered in covered_vars.items()
        if get_course_profile(course_profiles, offering[1]).coverage_priority == "CRITICAL"
    )
    critical_count = sum(
        get_course_profile(course_profiles, offering[1]).coverage_priority == "CRITICAL"
        for offering in covered_vars
    )
    high_coverage = sum(
        covered for offering, covered in covered_vars.items()
        if get_course_profile(course_profiles, offering[1]).coverage_priority == "HIGH"
    )
    high_count = sum(
        get_course_profile(course_profiles, offering[1]).coverage_priority == "HIGH"
        for offering in covered_vars
    )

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

    requested_match_terms: dict[str, list[cp_model.IntVar]] = {}
    requested_match_meetings: set[int] = set()
    active_preference_instructors = sorted({
        meetings[index].instructor for index in physical_indices
        if policy.preference_for(meetings[index].instructor).preferred_room_codes
    }, key=str.casefold)
    for index in physical_indices:
        meeting = meetings[index]
        preferred_rooms = set(policy.preference_for(meeting.instructor).preferred_room_codes)
        for preferred_room in preferred_rooms:
            if (index, preferred_room) in room_vars:
                requested_match_meetings.add(index)
                requested_match_terms.setdefault(meeting.instructor, []).append(
                    room_vars[(index, preferred_room)]
                )

    requested_covered_vars = {}
    for number, instructor in enumerate(active_preference_instructors):
        covered = model.NewBoolVar(f"requested_room_covered_{number}")
        requested_covered_vars[instructor] = covered
        matches = requested_match_terms.get(instructor, [])
        if matches:
            model.Add(sum(matches) >= covered)
            model.Add(sum(matches) <= len(matches) * covered)
        else:
            model.Add(covered == 0)

    requested_coverage_expr = sum(requested_covered_vars.values())
    requested_assignment_expr = sum(
        choice for choices in requested_match_terms.values() for choice in choices
    )

    preferred_type_match_terms: dict[tuple[str, str, str], list[cp_model.IntVar]] = {}
    preferred_type_match_meetings: set[int] = set()
    active_type_preference_offerings = sorted({
        (meetings[index].instructor, meetings[index].course_code, meetings[index].section)
        for index in physical_indices
        if policy.preference_for(meetings[index].instructor).preferred_room_types
    }, key=lambda item: tuple(value.casefold() for value in item))
    for index in physical_indices:
        meeting = meetings[index]
        preferred_types = set(
            policy.preference_for(meeting.instructor).preferred_room_types
        )
        offering = (meeting.instructor, meeting.course_code, meeting.section)
        for room in candidates_by_meeting[index]:
            if room.room_type in preferred_types:
                preferred_type_match_meetings.add(index)
                preferred_type_match_terms.setdefault(offering, []).append(
                    room_vars[(index, room.room_code)]
                )
    preferred_type_covered_vars = {}
    for number, offering in enumerate(active_type_preference_offerings):
        covered = model.NewBoolVar(f"preferred_type_covered_{number}")
        preferred_type_covered_vars[offering] = covered
        matches = preferred_type_match_terms.get(offering, [])
        if matches:
            model.Add(sum(matches) >= covered)
            model.Add(sum(matches) <= len(matches) * covered)
        else:
            model.Add(covered == 0)
    preferred_type_coverage_expr = sum(preferred_type_covered_vars.values())
    preferred_type_assignment_expr = sum(
        choice for choices in preferred_type_match_terms.values() for choice in choices
    )

    room_preference_terms = []
    maximum_room_score_by_meeting: dict[int, int] = {}
    for index in physical_indices:
        meeting = meetings[index]
        section = get_section(sections, meeting.section)
        profile = get_course_profile(course_profiles, meeting.course_code)
        instructor_preference = policy.preference_for(meeting.instructor)
        historical_rooms = historical_rooms_by_offering.get(
            (meeting.instructor, meeting.course_code, meeting.section), set(),
        )
        candidate_scores = []
        for room in candidates_by_meeting[index]:
            score = _resource_bonus(profile, room) + _first_year_bonus(meeting, profile, room)
            if room.room_type in instructor_preference.preferred_room_types:
                score += 100
            if room.location_zone and room.location_zone in instructor_preference.preferred_zones:
                score += 40
            if room.room_code in historical_rooms:
                # Preserve verified utilization placement when it does not
                # conflict with higher priorities, ownership, gaps, or travel.
                score += 40
            score -= _room_desirability_penalty(room)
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
    stages = []
    if critical_count:
        stages.append((
            "critical offering coverage", critical_coverage, critical_count, False,
        ))
    if high_count:
        stages.append(("major/high offering coverage", high_coverage, high_count, False))
    stages.extend([
        ("weekly offering coverage", coverage_expr, len(covered_vars), False),
        (
            "owner offering coverage", owner_coverage_expr,
            len(owner_offerings), not owner_offerings,
        ),
        (
            "owner teaching minutes", owner_minutes_expr,
            owner_maximum_minutes, owner_maximum_minutes == 0,
        ),
    ])
    if active_preference_instructors:
        stages.extend([
            (
                "instructor preferred-room coverage",
                requested_coverage_expr,
                len(active_preference_instructors),
                False,
            ),
            (
                "instructor preferred-room assignments",
                requested_assignment_expr,
                len(requested_match_meetings),
                not requested_match_terms,
            ),
        ])
    if active_type_preference_offerings:
        stages.extend([
            (
                "preferred-room-type offering coverage",
                preferred_type_coverage_expr,
                len(active_type_preference_offerings),
                False,
            ),
            (
                "preferred-room-type assignments",
                preferred_type_assignment_expr,
                len(preferred_type_match_meetings),
                not preferred_type_match_terms,
            ),
        ])
    stages.append((
        "total teaching minutes", total_minutes_expr, total_maximum_minutes, False,
    ))
    stages.append((
        "convenience and room preferences",
        convenience_expr,
        sum(maximum_room_score_by_meeting.values()),
        False,
    ))
    hint_variables = [
        *active.values(),
        *start_vars.values(),
        *duration_vars.values(),
        *retained_duration_vars.values(),
        *shift_vars.values(),
        *end_vars.values(),
        *room_vars.values(),
        *covered_vars.values(),
        *requested_covered_vars.values(),
        *preferred_type_covered_vars.values(),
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
        stage_time_limit = _time_limit_for_stage(
            remaining,
            stage_index,
            len(stages),
            policy.final_stage_reserve_seconds,
        )
        solver.parameters.max_time_in_seconds = stage_time_limit
        solver.parameters.num_search_workers = policy.num_search_workers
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
        can_continue_with_reserved_final_stage = _continue_with_reserved_final_stage(
            status,
            known_bound_reached,
            stage_index,
            len(stages),
            policy.final_stage_reserve_seconds,
        )
        if progress_callback:
            progress_callback(
                stage_index + 1, len(stages), stage_name,
                "optimal (known bound)" if known_bound_reached
                else "optimal" if status == cp_model.OPTIMAL
                else "feasible (continuing with reserved final-stage time)"
                if can_continue_with_reserved_final_stage
                else solver.StatusName(status).lower(),
            )
        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            all_stages_optimal = False
            break
        # Preserve every valid incumbent, including the best solution from a
        # time-limited final stage. Previously a FEASIBLE stage fell through to
        # the preceding stage's snapshot, discarding the convenience work that
        # had just consumed the remaining time budget.
        final_solution_values = (
            bound_stopper.solution_values
            if bound_stopper.solution_values is not None
            else {
                variable.index: solver.value(variable)
                for variable in hint_variables
            }
        )
        final_objective_value = optimum
        if status != cp_model.OPTIMAL and not known_bound_reached:
            all_stages_optimal = False
            if not can_continue_with_reserved_final_stage:
                break
        _replace_solution_hints(
            model, solver, hint_variables, final_solution_values,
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

    # A later stage may prove its own objective optimal after an earlier stage
    # was frozen at a merely feasible incumbent. The overall lexicographic run
    # is still FEASIBLE in that case; the final solver status alone would
    # incorrectly label the complete schedule OPTIMAL.
    status_name = _overall_status_name(all_stages_optimal)
    requested_room_assignments = sum(
        assignment.room_code is not None
        and bool(policy.preference_for(
            meetings[assignment.meeting_index].instructor
        ).preferred_room_codes)
        for assignment in assignments
    )
    requested_room_matches = sum(
        assignment.room_code in policy.preference_for(
            meetings[assignment.meeting_index].instructor
        ).preferred_room_codes
        for assignment in assignments
        if assignment.room_code is not None
    )
    rooms_by_code = {room.room_code: room for room in rooms}
    preferred_type_assignments = sum(
        assignment.room_code is not None
        and bool(policy.preference_for(
            meetings[assignment.meeting_index].instructor
        ).preferred_room_types)
        for assignment in assignments
    )
    preferred_type_matches = sum(
        assignment.room_code is not None
        and rooms_by_code[assignment.room_code].room_type in policy.preference_for(
            meetings[assignment.meeting_index].instructor
        ).preferred_room_types
        for assignment in assignments
    )
    last_resort_assignments = sum(
        assignment.room_code is not None
        and rooms_by_code[assignment.room_code].use_priority == "LAST_RESORT"
        for assignment in assignments
    )
    historical_room_assignments = sum(
        assignment.room_code is not None
        and bool(
            historical_rooms_by_offering.get((
                meetings[assignment.meeting_index].instructor,
                meetings[assignment.meeting_index].course_code,
                meetings[assignment.meeting_index].section,
            ), set())
            & {
                room.room_code
                for room in candidates_by_meeting.get(assignment.meeting_index, [])
            }
        )
        for assignment in assignments
    )
    historical_room_matches = sum(
        assignment.room_code in historical_rooms_by_offering.get((
            meetings[assignment.meeting_index].instructor,
            meetings[assignment.meeting_index].course_code,
            meetings[assignment.meeting_index].section,
        ), set())
        for assignment in assignments
        if assignment.room_code is not None
    )
    coverage_by_priority = {}
    for priority in ("CRITICAL", "HIGH", "NORMAL"):
        priority_offerings = {
            offering for offering in offering_indices
            if get_course_profile(course_profiles, offering[1]).coverage_priority == priority
        }
        coverage_by_priority[priority] = {
            "covered": len(priority_offerings & covered_offerings),
            "total": len(priority_offerings),
        }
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
        requested_room_matches=requested_room_matches,
        requested_room_assignments=requested_room_assignments,
        preferred_type_matches=preferred_type_matches,
        preferred_type_assignments=preferred_type_assignments,
        last_resort_assignments=last_resort_assignments,
        historical_room_matches=historical_room_matches,
        historical_room_assignments=historical_room_assignments,
        coverage_by_priority=coverage_by_priority,
    )
