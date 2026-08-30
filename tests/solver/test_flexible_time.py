from ortools.sat.python import cp_model
import pytest

from prototype.models import CourseProfile, LockedAssignment, Meeting, Room
from prototype.solver.flexible_time import (
    FlexibleTimePolicy,
    _continue_with_reserved_final_stage,
    _overall_status_name,
    _replace_solution_hints,
    _time_limit_for_stage,
    solve_flexible_time_allocation,
)


def test_penultimate_stage_reserves_configured_time_for_final_stage():
    assert _time_limit_for_stage(1250, 9, 11, 600) == 650
    assert _time_limit_for_stage(800, 9, 11, 600) == 400
    assert _time_limit_for_stage(1250, 8, 11, 600) == 1250
    assert _time_limit_for_stage(600, 10, 11, 600) == 600


def test_flexible_policy_validates_worker_and_reserve_settings():
    policy = FlexibleTimePolicy(
        num_search_workers=12, final_stage_reserve_seconds=300,
    )
    assert policy.num_search_workers == 12
    assert policy.final_stage_reserve_seconds == 300
    with pytest.raises(ValueError):
        FlexibleTimePolicy(num_search_workers=0)
    with pytest.raises(ValueError):
        FlexibleTimePolicy(final_stage_reserve_seconds=-1)


def test_only_time_limited_penultimate_stage_can_continue_into_reserved_final_stage():
    assert _continue_with_reserved_final_stage(
        cp_model.FEASIBLE, False, 9, 11, 600,
    )
    assert not _continue_with_reserved_final_stage(
        cp_model.FEASIBLE, False, 8, 11, 600,
    )
    assert not _continue_with_reserved_final_stage(
        cp_model.OPTIMAL, False, 9, 11, 600,
    )
    assert not _continue_with_reserved_final_stage(
        cp_model.FEASIBLE, False, 9, 11, 0,
    )


def test_overall_status_remains_feasible_when_an_earlier_stage_was_not_optimal():
    assert _overall_status_name(True) == "OPTIMAL"
    assert _overall_status_name(False) == "FEASIBLE"


def _meeting(instructor, course, section, start, end, day="MONDAY"):
    return Meeting(
        instructor=instructor, course_code=course, section=section, year_level=1,
        day=day, start_time=start, end_time=end, modality="F2F",
    )


def _minutes(value):
    hours, minutes = map(int, value.split(":"))
    return hours * 60 + minutes


def test_flexible_mode_shares_owned_room_without_dropping_owner_below_two_hours():
    meetings = [
        _meeting("Owner", "OWNER101", "OWNER SECTION", "07:00", "12:00"),
        _meeting("Visitor", "VISITOR101", "VISITOR SECTION", "09:00", "12:00"),
    ]
    rooms = [Room(
        room_code="R1", building="COT", capacity=40, room_type="CLASSROOM",
        owner_instructor="Owner",
    )]
    result = solve_flexible_time_allocation(
        meetings, rooms, {}, {}, FlexibleTimePolicy(flexible_time=True), 30,
    )
    assert result.covered_offerings == 2
    assert all(assignment.room_code == "R1" for assignment in result.assignments)
    scheduled = result.scheduled_meetings
    owner, visitor = scheduled
    assert _minutes(owner.end_time) - _minutes(owner.start_time) >= 120
    assert _minutes(visitor.end_time) - _minutes(visitor.start_time) >= 60
    assert _minutes(owner.end_time) <= _minutes(visitor.start_time)


def test_owner_meeting_originally_shorter_than_owner_minimum_remains_schedulable():
    meetings = [
        _meeting("Owner", "OWNER101", "OWNER SECTION", "07:00", "08:00"),
    ]
    rooms = [Room(
        room_code="R1", building="COT", capacity=40, room_type="CLASSROOM",
        owner_instructor="Owner",
    )]

    result = solve_flexible_time_allocation(
        meetings, rooms, {}, {}, FlexibleTimePolicy(
            flexible_time=True,
            owner_minimum_meeting_minutes=120,
        ), 30,
    )

    assert result.covered_offerings == 1
    assert result.assignments[0].room_code == "R1"
    assert result.scheduled_meetings[0].start_time == "07:00"
    assert result.scheduled_meetings[0].end_time == "08:00"


def test_flexible_mode_prioritizes_one_weekly_block_per_offering():
    meetings = [
        _meeting("A", "A101", "A SECTION 1", "07:00", "10:00"),
        _meeting("A", "A102", "A SECTION 2", "10:00", "12:00"),
        _meeting("B", "B101", "B SECTION", "07:00", "10:00"),
        _meeting("C", "C101", "C SECTION", "10:00", "12:00"),
    ]
    rooms = [Room(room_code="R1", building="COT", capacity=40, room_type="CLASSROOM")]
    progress_events = []
    result = solve_flexible_time_allocation(
        meetings, rooms, {}, {}, FlexibleTimePolicy(flexible_time=True), 30,
        progress_callback=lambda *event: progress_events.append(event),
    )
    assert result.covered_offerings == 4
    assert result.uncovered_offerings == 0
    assert sum(assignment.room_code is not None for assignment in result.assignments) == 4
    assert progress_events[0] == (1, 5, "weekly offering coverage", "optimizing")
    assert (5, 5, "convenience and room preferences", "optimizing") in progress_events
    assert progress_events[-1][-1].startswith("optimal")


def test_flexible_mode_advances_when_theoretical_stage_maximum_is_reached():
    meetings = [
        _meeting("A", "A101", "A SECTION", "07:00", "10:00"),
    ]
    rooms = [Room(room_code="R1", building="COT", capacity=40, room_type="CLASSROOM")]
    progress_events = []

    result = solve_flexible_time_allocation(
        meetings, rooms, {}, {}, FlexibleTimePolicy(flexible_time=True), 5,
        progress_callback=lambda *event: progress_events.append(event),
    )

    assert result.is_optimal
    assert result.status == "OPTIMAL"
    assert result.covered_offerings == 1
    assert {
        stage for stage, _, _, state in progress_events
        if state == "optimal (known bound)"
    } == {1, 2, 3, 4, 5}


def test_flexible_mode_reuses_unique_variable_values_as_next_stage_hints():
    model = cp_model.CpModel()
    left = model.new_bool_var("left")
    right = model.new_bool_var("right")
    model.add(left + right == 1)
    model.maximize(left)
    solver = cp_model.CpSolver()
    assert solver.solve(model) == cp_model.OPTIMAL

    _replace_solution_hints(model, solver, [left, right, left])

    assert list(model.proto.solution_hint.vars) == [left.index, right.index]
    assert list(model.proto.solution_hint.values) == [1, 0]


def test_flexible_mode_marks_unneeded_repetition_as_dropped_not_uncovered():
    meetings = [
        _meeting("A", "A101", "A SECTION", "07:00", "10:00"),
        _meeting("A", "A101", "A SECTION", "07:00", "10:00", day="TUESDAY"),
        _meeting("B", "B101", "B SECTION", "07:00", "10:00"),
    ]
    rooms = [Room(room_code="R1", building="COT", capacity=40, room_type="CLASSROOM")]
    result = solve_flexible_time_allocation(
        meetings, rooms, {}, {}, FlexibleTimePolicy(flexible_time=True), 30,
    )
    assert result.covered_offerings == 2
    assert result.uncovered_offerings == 0
    dropped = [assignment for assignment in result.assignments if assignment.dropped_repeat]
    assert len(dropped) == 1
    assert "coverage was satisfied" in dropped[0].reasons[0]


def test_flexible_mode_swaps_rooms_to_honor_instructor_request():
    meetings = [
        _meeting("Requester", "A101", "A SECTION", "07:00", "10:00"),
        _meeting("Other", "B101", "B SECTION", "07:00", "10:00"),
    ]
    rooms = [
        Room(room_code="R1", building="COT", capacity=40, room_type="CLASSROOM"),
        Room(room_code="R2", building="COT", capacity=40, room_type="CLASSROOM"),
    ]
    progress_events = []
    result = solve_flexible_time_allocation(
        meetings, rooms, {}, {}, FlexibleTimePolicy(
            flexible_time=True,
            instructor_room_preferences={"Requester": "R1"},
        ), 30,
        progress_callback=lambda *event: progress_events.append(event),
    )

    requester_assignment = next(
        assignment for assignment in result.assignments
        if meetings[assignment.meeting_index].instructor == "Requester"
    )
    assert requester_assignment.room_code == "R1"
    assert result.requested_room_matches == 1
    assert result.requested_room_assignments == 1
    assert (4, 7, "instructor preferred-room coverage", "optimizing") in progress_events
    assert (5, 7, "instructor preferred-room assignments", "optimizing") in progress_events


def test_flexible_policy_normalizes_instructor_room_preferences():
    policy = FlexibleTimePolicy(
        flexible_time=True,
        instructor_room_preferences={"  Instructor, One  ": "  COMLAB 204  "},
    )
    assert policy.instructor_room_preferences == {"Instructor, One": "COMLAB 204"}


def test_critical_course_coverage_beats_normal_course_during_shortage():
    meetings = [
        _meeting("Critical", "LAB101", "LAB SECTION", "07:00", "08:00"),
        _meeting("Normal", "GEC101", "GEC SECTION", "07:00", "08:00"),
    ]
    rooms = [Room(room_code="R1", building="COT", capacity=40, room_type="CLASSROOM")]
    profiles = {
        "LAB101": CourseProfile(course_code="LAB101", coverage_priority="CRITICAL"),
        "GEC101": CourseProfile(course_code="GEC101", coverage_priority="NORMAL"),
    }
    result = solve_flexible_time_allocation(
        meetings, rooms, {}, profiles, FlexibleTimePolicy(flexible_time=True), 30,
    )
    assigned_instructors = {
        meetings[item.meeting_index].instructor
        for item in result.assignments if item.room_code
    }
    assert assigned_instructors == {"Critical"}
    assert result.coverage_by_priority["CRITICAL"] == {"covered": 1, "total": 1}
    assert result.coverage_by_priority["NORMAL"] == {"covered": 0, "total": 1}


def test_instructor_can_prefer_any_comlab_for_a_lecture():
    meetings = [_meeting("A", "LECTURE101", "A SECTION", "07:00", "10:00")]
    rooms = [
        Room(room_code="LECTURE", building="COT", capacity=40, room_type="CLASSROOM"),
        Room(room_code="COMLAB", building="COT", capacity=40, room_type="COMPUTER_LAB"),
    ]
    progress_events = []
    result = solve_flexible_time_allocation(
        meetings, rooms, {}, {}, FlexibleTimePolicy(
            flexible_time=True,
            instructor_preferences={
                "A": {"preferred_room_types": ["COMPUTER_LAB"]},
            },
        ), 30,
        progress_callback=lambda *event: progress_events.append(event),
    )
    assert result.assignments[0].room_code == "COMLAB"
    assert result.preferred_type_matches == 1
    assert result.preferred_type_assignments == 1
    assert (4, 7, "preferred-room-type offering coverage", "optimizing") in progress_events
    assert (5, 7, "preferred-room-type assignments", "optimizing") in progress_events


def test_preferred_room_type_is_covered_once_per_offering_not_just_per_instructor():
    meetings = [
        _meeting("A", "A101", "A SECTION", "07:00", "08:00"),
        _meeting("A", "A102", "B SECTION", "08:00", "09:00"),
    ]
    rooms = [
        Room(room_code="LECTURE", building="COT", capacity=40, room_type="CLASSROOM"),
        Room(room_code="COMLAB", building="COT", capacity=40, room_type="COMPUTER_LAB"),
    ]
    result = solve_flexible_time_allocation(
        meetings, rooms, {}, {}, FlexibleTimePolicy(
            flexible_time=True,
            instructor_preferences={
                "A": {"preferred_room_types": ["COMPUTER_LAB"]},
            },
        ), 30,
    )

    assert [assignment.room_code for assignment in result.assignments] == [
        "COMLAB", "COMLAB",
    ]


def test_last_resort_room_is_avoided_when_normal_room_is_available():
    meetings = [_meeting("A", "LECTURE101", "A SECTION", "07:00", "10:00")]
    rooms = [
        Room(room_code="NEAR", building="COT", capacity=40, room_type="CLASSROOM"),
        Room(room_code="FAR", building="COT", capacity=40, room_type="CLASSROOM",
             use_priority="LAST_RESORT", travel_penalty=100),
    ]
    result = solve_flexible_time_allocation(
        meetings, rooms, {}, {}, FlexibleTimePolicy(flexible_time=True), 30,
    )
    assert result.assignments[0].room_code == "NEAR"
    assert result.last_resort_assignments == 0


def test_historical_utilization_softly_preserves_offering_room():
    meetings = [_meeting("A", "A101", "A SECTION", "07:00", "10:00")]
    rooms = [
        Room(room_code="R1", building="COT", capacity=40, room_type="CLASSROOM"),
        Room(room_code="R2", building="COT", capacity=40, room_type="CLASSROOM"),
    ]
    result = solve_flexible_time_allocation(
        meetings, rooms, {}, {}, FlexibleTimePolicy(
            flexible_time=True,
            offering_room_preferences=[{
                "instructor": "A",
                "course_code": "A101",
                "section": "A SECTION",
                "preferred_room_codes": ["R2"],
            }],
        ), 30,
    )

    assert result.assignments[0].room_code == "R2"
    assert result.historical_room_matches == 1
    assert result.historical_room_assignments == 1


def test_locked_assignment_blocks_instructor_even_when_locked_room_is_not_active():
    meetings = [_meeting("A", "LECTURE101", "A SECTION", "07:00", "10:00")]
    rooms = [Room(room_code="LECTURE", building="COT", capacity=40, room_type="CLASSROOM")]
    locks = [LockedAssignment(
        instructor="A", course_code="LAB101", section="LAB SECTION",
        day="MONDAY", start_time="07:00", end_time="09:00", room_code="COMLAB",
    )]
    result = solve_flexible_time_allocation(
        meetings, rooms, {}, {}, FlexibleTimePolicy(flexible_time=True), 30,
        locked_assignments=locks,
    )
    assert result.scheduled_meetings[0].start_time == "09:00"
    assert result.scheduled_meetings[0].end_time == "10:00"


def test_locked_assignment_cannot_use_room_on_unavailable_day():
    rooms = [Room(
        room_code="RM 41", building="COT", capacity=40,
        room_type="CLASSROOM", unavailable_days=["SATURDAY"],
    )]
    locks = [LockedAssignment(
        instructor="A", course_code="LECTURE101", section="A SECTION",
        day="SATURDAY", start_time="07:00", end_time="09:00", room_code="RM 41",
    )]

    with pytest.raises(ValueError, match="RM 41 is unavailable on SATURDAY"):
        solve_flexible_time_allocation(
            [_meeting("B", "B101", "B SECTION", "09:00", "10:00")],
            rooms, {}, {}, FlexibleTimePolicy(flexible_time=True), 30,
            locked_assignments=locks,
        )


def test_reserved_instructor_can_lock_otherwise_unavailable_room():
    rooms = [Room(
        room_code="RM 41", building="COT", capacity=40,
        room_type="CLASSROOM", unavailable_days=["SATURDAY"],
        reserved_instructor_by_day={"SATURDAY": "Mata, John Loie"},
    )]
    locks = [LockedAssignment(
        instructor="Mata, John Loie", course_code="ElcTech 111",
        section="BIT ELEC - 1A N 26", day="SATURDAY",
        start_time="07:00", end_time="09:00", room_code="RM 41",
    )]

    result = solve_flexible_time_allocation(
        [_meeting("B", "B101", "B SECTION", "09:00", "10:00")],
        rooms, {}, {}, FlexibleTimePolicy(flexible_time=True), 30,
        locked_assignments=locks,
    )

    assert result.status in {"OPTIMAL", "FEASIBLE"}
