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
