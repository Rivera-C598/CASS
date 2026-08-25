from ortools.sat.python import cp_model

from prototype.models import Meeting, Room
from prototype.solver.flexible_time import (
    FlexibleTimePolicy,
    _replace_solution_hints,
    solve_flexible_time_allocation,
)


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
