from prototype.models import Meeting, Room, Section, CourseProfile
from prototype.solver.room_allocator import solve_room_allocation


def _meeting(instructor, section, day="MONDAY", start="09:00", end="12:00", course="PC318", modality="F2F"):
    return Meeting(instructor=instructor, course_code=course, section=section, year_level=1,
                   day=day, start_time=start, end_time=end, modality=modality, room=None)


def test_sufficient_rooms_all_assigned():
    meetings = [
        _meeting("A", "BSIT 1A", start="09:00", end="12:00"),
        _meeting("B", "BSIT 1B", start="13:00", end="16:00"),
    ]
    rooms = [Room(room_code="RM 29", building="COT", capacity=45, room_type="CLASSROOM")]
    sections = {}
    profiles = {}
    assignments = solve_room_allocation(meetings, rooms, sections, profiles)
    assert all(a.room_code is not None for a in assignments)


def test_fixed_solver_avoids_last_resort_room_when_normal_room_is_available():
    meetings = [_meeting("A", "BSIT 1A")]
    rooms = [
        Room(room_code="NEAR", building="COT", capacity=45, room_type="CLASSROOM"),
        Room(
            room_code="FAR", building="COT", capacity=45, room_type="CLASSROOM",
            use_priority="LAST_RESORT", travel_penalty=100,
        ),
    ]
    result = solve_room_allocation(meetings, rooms, {}, {})
    assert result.assignments[0].room_code == "NEAR"


def test_fixed_solver_never_uses_room_on_unavailable_day():
    meetings = [_meeting("A", "BSIT 1A", day="SATURDAY")]
    rooms = [
        Room(
            room_code="RM 41", building="COT", capacity=45,
            room_type="CLASSROOM", unavailable_days=["SATURDAY"],
        ),
        Room(room_code="RM 40", building="COT", capacity=45, room_type="CLASSROOM"),
    ]

    result = solve_room_allocation(meetings, rooms, {}, {})

    assert result.assignments[0].room_code == "RM 40"


def test_fixed_solver_honors_day_specific_room_reservation():
    meetings = [
        _meeting("Mata, John Loie", "BIT ELEC - 1A N 26", day="SATURDAY"),
        _meeting("Other", "BSIT 1A", day="SATURDAY"),
    ]
    rooms = [
        Room(
            room_code="RM 41", building="COT", capacity=45,
            room_type="CLASSROOM", unavailable_days=["SATURDAY"],
            reserved_instructor_by_day={"SATURDAY": "Mata, John Loie"},
        ),
        Room(room_code="RM 40", building="COT", capacity=45, room_type="CLASSROOM"),
    ]

    result = solve_room_allocation(meetings, rooms, {}, {})

    assigned = {
        meetings[item.meeting_index].instructor: item.room_code
        for item in result.assignments
    }
    assert assigned == {"Mata, John Loie": "RM 41", "Other": "RM 40"}


def test_allowed_room_types_hard_excludes_comlab_for_gec():
    meetings = [_meeting("A", "BSIT 1A", course="PATHFit 1")]
    rooms = [
        Room(room_code="LECTURE", building="COT", capacity=45, room_type="CLASSROOM"),
        Room(room_code="COMLAB", building="COT", capacity=45, room_type="COMPUTER_LAB"),
    ]
    profiles = {
        "PATHFit 1": CourseProfile(
            course_code="PATHFit 1", allowed_room_types=["CLASSROOM"],
        ),
    }

    result = solve_room_allocation(meetings, rooms, {}, profiles)

    assert result.assignments[0].room_code == "LECTURE"


def test_pathfit_prefers_named_gym_resource_and_never_uses_comlab():
    meetings = [_meeting("PE Instructor", "BSIT 1A", course="PATHFit 1")]
    rooms = [
        Room(
            room_code="KADASIG GYM 1", building="KADASIG", capacity=45,
            room_type="SPECIALIZED_LAB", resources={"gym": True},
            allowed_course_codes=["PATHFit 1", "PATHFit 2", "PATHFit 3"],
        ),
        Room(
            room_code="MECH LAB", building="COT", capacity=45,
            room_type="SPECIALIZED_LAB", resources={"mechatronics": True},
        ),
        Room(room_code="LECTURE", building="COT", capacity=45, room_type="CLASSROOM"),
        Room(room_code="COMLAB", building="COT", capacity=45, room_type="COMPUTER_LAB"),
    ]
    profiles = {
        "PATHFit 1": CourseProfile(
            course_code="PATHFit 1", specialized_resource="gym",
            specialized_requirement="STRONGLY_PREFERRED",
            allowed_room_types=["CLASSROOM", "SPECIALIZED_LAB"],
        ),
    }

    result = solve_room_allocation(meetings, rooms, {}, profiles)

    assert result.assignments[0].room_code == "KADASIG GYM 1"


def test_room_conflict_one_unsatisfied():
    meetings = [
        _meeting("A", "BSIT 1A"),
        _meeting("B", "BSIT 1B"),  # same day/time, only one room available
    ]
    rooms = [Room(room_code="RM 29", building="COT", capacity=45, room_type="CLASSROOM")]
    assignments = solve_room_allocation(meetings, rooms, {}, {})
    assigned = [a for a in assignments if a.room_code is not None]
    unassigned = [a for a in assignments if a.room_code is None]
    assert len(assigned) == 1
    assert len(unassigned) == 1
    assert unassigned[0].reasons  # explanation present, not a silent failure


def test_first_year_priority_wins_comlab():
    meetings = [
        _meeting("A", "BSIT 1A", course="PROG101"),  # first-year, year_level set below
        _meeting("B", "BSIT 4A", course="THEORY401"),
    ]
    meetings[0] = meetings[0].model_copy(update={"year_level": 1})
    meetings[1] = meetings[1].model_copy(update={"year_level": 4})
    rooms = [
        Room(room_code="COMLAB 1", building="COT", capacity=45, room_type="COMPUTER_LAB"),
        Room(room_code="RM 29", building="COT", capacity=45, room_type="CLASSROOM"),
    ]
    sections = {"BSIT 1A": Section(section_code="BSIT 1A", headcount=35),
                "BSIT 4A": Section(section_code="BSIT 4A", headcount=35)}
    profiles = {"PROG101": CourseProfile(course_code="PROG101", comlab_requirement="STRONGLY_PREFERRED"),
                "THEORY401": CourseProfile(course_code="THEORY401", comlab_requirement="STRONGLY_PREFERRED")}
    assignments = solve_room_allocation(meetings, rooms, sections, profiles)
    by_index = {a.meeting_index: a for a in assignments}
    assert by_index[0].room_code == "COMLAB 1"
    assert by_index[1].room_code == "RM 29"


def test_required_specialized_resource_overrides_first_year():
    meetings = [
        _meeting("A", "BSIT 4A", course="MECHATRONICS"),   # REQUIRED specialized lab
        _meeting("B", "BSIT 1A", course="PROG101"),         # first-year, no hard requirement
    ]
    meetings[0] = meetings[0].model_copy(update={"year_level": 4})
    meetings[1] = meetings[1].model_copy(update={"year_level": 1})
    rooms = [
        Room(room_code="MECH LAB", building="COT", capacity=30, room_type="SPECIALIZED_LAB"),
        Room(room_code="RM 29", building="COT", capacity=45, room_type="CLASSROOM"),
    ]
    sections = {"BSIT 4A": Section(section_code="BSIT 4A", headcount=25),
                "BSIT 1A": Section(section_code="BSIT 1A", headcount=35)}
    profiles = {
        "MECHATRONICS": CourseProfile(course_code="MECHATRONICS", specialized_requirement="REQUIRED"),
        "PROG101": CourseProfile(course_code="PROG101", comlab_requirement="STRONGLY_PREFERRED"),
    }
    assignments = solve_room_allocation(meetings, rooms, sections, profiles)
    by_index = {a.meeting_index: a for a in assignments}
    assert by_index[0].room_code == "MECH LAB"
    assert by_index[1].room_code == "RM 29"


def test_capacity_violation_rejected():
    meetings = [_meeting("A", "HUGE SECTION")]
    rooms = [Room(room_code="RM 29", building="COT", capacity=20, room_type="CLASSROOM")]
    sections = {"HUGE SECTION": Section(section_code="HUGE SECTION", headcount=50)}
    assignments = solve_room_allocation(meetings, rooms, sections, {})
    assert assignments[0].room_code is None
    assert any("capacity" in reason for reason in assignments[0].reasons)


def test_online_meeting_never_gets_a_room():
    meetings = [_meeting("A", "BSIT 1A", modality="ONLINE")]
    rooms = [Room(room_code="RM 29", building="COT", capacity=45, room_type="CLASSROOM")]
    assignments = solve_room_allocation(meetings, rooms, {}, {})
    assert assignments[0].room_code is None
    assert assignments[0].reasons == []


def test_capacity_slack_never_outweighs_strongly_preferred_match():
    # Regression: an unclamped capacity-tightness term could make a large,
    # oversized COMLAB lose to a snug general classroom for a course that
    # STRONGLY_PREFERS a comlab -- silently inverting design doc §7's documented
    # tier order (capacity-appropriateness is the LOWEST-priority tier, S007).
    meetings = [_meeting("A", "BSIT 1A", course="PROG101")]
    rooms = [
        Room(room_code="COMLAB 1", building="COT", capacity=200, room_type="COMPUTER_LAB"),
        Room(room_code="RM 29", building="COT", capacity=21, room_type="CLASSROOM"),
    ]
    sections = {"BSIT 1A": Section(section_code="BSIT 1A", headcount=20)}
    profiles = {"PROG101": CourseProfile(course_code="PROG101", comlab_requirement="STRONGLY_PREFERRED")}
    assignments = solve_room_allocation(meetings, rooms, sections, profiles)
    assert assignments[0].room_code == "COMLAB 1"


def test_partial_time_overlap_is_still_a_conflict():
    # NoOverlap must catch partial overlaps, not just exact-match time windows.
    meetings = [
        _meeting("A", "BSIT 1A", start="09:00", end="11:00"),
        _meeting("B", "BSIT 1B", start="10:00", end="12:00"),  # overlaps 10:00-11:00
    ]
    rooms = [Room(room_code="RM 29", building="COT", capacity=45, room_type="CLASSROOM")]
    assignments = solve_room_allocation(meetings, rooms, {}, {})
    assigned = [a for a in assignments if a.room_code is not None]
    unassigned = [a for a in assignments if a.room_code is None]
    assert len(assigned) == 1
    assert len(unassigned) == 1


def test_three_meetings_two_rooms_one_unassigned():
    meetings = [
        _meeting("A", "BSIT 1A"),
        _meeting("B", "BSIT 1B"),
        _meeting("C", "BSIT 1C"),
    ]
    rooms = [
        Room(room_code="RM 29", building="COT", capacity=45, room_type="CLASSROOM"),
        Room(room_code="RM 30", building="COT", capacity=45, room_type="CLASSROOM"),
    ]
    assignments = solve_room_allocation(meetings, rooms, {}, {})
    assigned = [a for a in assignments if a.room_code is not None]
    unassigned = [a for a in assignments if a.room_code is None]
    assert len(assigned) == 2
    assert len(unassigned) == 1
    assert unassigned[0].reasons


def test_empty_room_roster_gives_diagnosable_reason():
    meetings = [_meeting("A", "BSIT 1A")]
    assignments = solve_room_allocation(meetings, [], {}, {})
    assert assignments[0].room_code is None
    assert assignments[0].reasons == ["no rooms configured"]


def test_time_limit_is_configurable():
    # Real-scale review found the original hardcoded 30s was nowhere near enough
    # (real 800-meeting/90-room data produced 0-772 assigned across repeated runs
    # depending on where the clock ran out). Confirm the budget is a real,
    # overridable parameter, not silently ignored.
    meetings = [_meeting("A", "BSIT 1A")]
    rooms = [Room(room_code="RM 29", building="COT", capacity=45, room_type="CLASSROOM")]
    assignments = solve_room_allocation(meetings, rooms, {}, {}, time_limit_seconds=5)
    assert assignments[0].room_code == "RM 29"


def test_time_limited_result_carries_honest_caveat(monkeypatch):
    # When CP-SAT hits the time limit before proving optimality (status
    # FEASIBLE, not OPTIMAL), explain_unsatisfied's "occupied by a higher-
    # priority assignment" reason can be flatly wrong -- the room may simply
    # not have been explored. This must be flagged honestly, not silently
    # presented as a confidently-explained room shortage. Forcing FEASIBLE
    # deterministically here (rather than relying on real timing) since the
    # underlying real-scale non-determinism this guards against is exactly
    # what makes it unreliable to reproduce naturally in a fast unit test.
    from ortools.sat.python import cp_model as _cp_model

    original_solve = _cp_model.CpSolver.Solve

    def _fake_solve(self, model):
        original_solve(self, model)
        return _cp_model.FEASIBLE

    monkeypatch.setattr(_cp_model.CpSolver, "Solve", _fake_solve)

    meetings = [
        _meeting("A", "BSIT 1A"),
        _meeting("B", "BSIT 1B"),  # contends for the only room
    ]
    rooms = [Room(room_code="RM 29", building="COT", capacity=45, room_type="CLASSROOM")]
    assignments = solve_room_allocation(meetings, rooms, {}, {})
    unassigned = [a for a in assignments if a.room_code is None]
    assert len(unassigned) == 1
    assert any("time limit" in r and "may be inaccurate" in r for r in unassigned[0].reasons)


def test_hybrid_meetings_consume_physical_rooms():
    meetings = [
        _meeting("A", "BSIT 1A", modality="HYBRID"),
        _meeting("B", "BSIT 1B", modality="HYBRID"),
    ]
    rooms = [Room(room_code="RM 29", building="COT", capacity=45, room_type="CLASSROOM")]
    result = solve_room_allocation(meetings, rooms, {}, {})
    assert sum(a.room_code is not None for a in result) == 1
    assert result.status == "OPTIMAL"
    assert result.is_optimal is True
    assert result.wall_time_seconds >= 0


def test_time_limited_all_assigned_still_exposes_non_optimal_status(monkeypatch):
    from ortools.sat.python import cp_model as _cp_model

    original_solve = _cp_model.CpSolver.Solve

    def _fake_solve(self, model):
        original_solve(self, model)
        return _cp_model.FEASIBLE

    monkeypatch.setattr(_cp_model.CpSolver, "Solve", _fake_solve)
    meetings = [_meeting("A", "BSIT 1A")]
    rooms = [Room(room_code="RM 29", building="COT", capacity=45, room_type="CLASSROOM")]
    result = solve_room_allocation(meetings, rooms, {}, {})
    assert result[0].room_code == "RM 29"
    assert result.status == "FEASIBLE"
    assert result.is_optimal is False
    assert result.time_limit_reached is True


def test_owner_is_restricted_to_owned_room():
    meetings = [_meeting("Owner", "BSIT 1A", course="PROG101")]
    rooms = [
        Room(
            room_code="OWNED LAB", building="COT", capacity=100,
            room_type="COMPUTER_LAB", owner_instructor="Owner",
        ),
        Room(room_code="TIGHT LAB", building="COT", capacity=40, room_type="COMPUTER_LAB"),
    ]
    profiles = {
        "PROG101": CourseProfile(course_code="PROG101", comlab_requirement="STRONGLY_PREFERRED")
    }
    result = solve_room_allocation(meetings, rooms, {}, profiles)
    assert result[0].room_code == "OWNED LAB"


def test_owner_meeting_outweighs_multiple_non_owner_assignments():
    meetings = [
        _meeting("Owner", "OWNER SECTION", start="09:00", end="12:00", course="THEORY"),
        _meeting("Rival A", "RIVAL A", start="09:00", end="10:30", course="PROG101"),
        _meeting("Rival B", "RIVAL B", start="10:30", end="12:00", course="PROG101"),
    ]
    rooms = [Room(
        room_code="OWNED LAB", building="COT", capacity=45,
        room_type="COMPUTER_LAB", owner_instructor="Owner",
    )]
    profiles = {
        "PROG101": CourseProfile(course_code="PROG101", comlab_requirement="STRONGLY_PREFERRED")
    }
    result = solve_room_allocation(meetings, rooms, {}, profiles)
    assert result[0].room_code == "OWNED LAB"
    assert result[1].room_code is None
    assert result[2].room_code is None


def test_owner_overrides_required_rival_when_no_fallback_exists():
    meetings = [
        _meeting("Owner", "OWNER SECTION", course="THEORY"),
        _meeting("Required Rival", "RIVAL SECTION", course="MECHATRONICS"),
    ]
    rooms = [Room(
        room_code="OWNED SPECIAL LAB", building="COT", capacity=45,
        room_type="SPECIALIZED_LAB", owner_instructor="Owner",
    )]
    profiles = {
        "MECHATRONICS": CourseProfile(
            course_code="MECHATRONICS", specialized_requirement="REQUIRED"
        )
    }
    result = solve_room_allocation(meetings, rooms, {}, profiles)
    assert result[0].room_code == "OWNED SPECIAL LAB"
    assert result[1].room_code is None


def test_owned_room_is_shareable_when_owner_has_no_overlapping_meeting():
    meetings = [_meeting("Visitor", "BSIT 1A")]
    rooms = [Room(
        room_code="OWNED ROOM", building="COT", capacity=45,
        room_type="CLASSROOM", owner_instructor="Owner",
    )]
    result = solve_room_allocation(meetings, rooms, {}, {})
    assert result[0].room_code == "OWNED ROOM"


def test_unsatisfied_reason_names_actual_owner_occupant():
    meetings = [
        _meeting("Owner", "OWNER SECTION"),
        _meeting("Visitor", "VISITOR SECTION"),
    ]
    rooms = [Room(
        room_code="OWNED ROOM", building="COT", capacity=45,
        room_type="CLASSROOM", owner_instructor="Owner",
    )]
    result = solve_room_allocation(meetings, rooms, {}, {})
    assert result[0].room_code == "OWNED ROOM"
    assert any("occupied by owner Owner" in reason for reason in result[1].reasons)
