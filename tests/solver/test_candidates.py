from prototype.models import Room, Section, CourseProfile
from prototype.solver.candidates import candidate_rooms, meets_min_resources


def _rooms():
    return [
        Room(room_code="RM 29", building="COT", capacity=45, room_type="CLASSROOM"),
        Room(room_code="COMLAB 1", building="COT", capacity=40, room_type="COMPUTER_LAB",
             resources={"computers": 40}),
        Room(room_code="MECH LAB", building="COT", capacity=30, room_type="SPECIALIZED_LAB"),
    ]


def test_capacity_excludes_too_small_room():
    section = Section(section_code="BIG", headcount=50)
    profile = CourseProfile(course_code="X")
    candidates = candidate_rooms(section, profile, _rooms())
    assert candidates == []


def test_required_comlab_restricts_to_computer_lab_only():
    section = Section(section_code="BSIT 1A", headcount=35)
    profile = CourseProfile(course_code="PC318", comlab_requirement="REQUIRED")
    candidates = candidate_rooms(section, profile, _rooms())
    assert [r.room_code for r in candidates] == ["COMLAB 1"]


def test_required_specialized_restricts_to_specialized_lab_only():
    section = Section(section_code="BIT 4A", headcount=25)
    profile = CourseProfile(course_code="MECHATRONICS", specialized_requirement="REQUIRED")
    candidates = candidate_rooms(section, profile, _rooms())
    assert [r.room_code for r in candidates] == ["MECH LAB"]


def test_not_needed_allows_any_room_type_that_fits_capacity():
    section = Section(section_code="BSIT 2A", headcount=20)
    profile = CourseProfile(course_code="THEORY101")
    candidates = candidate_rooms(section, profile, _rooms())
    assert {r.room_code for r in candidates} == {"RM 29", "COMLAB 1", "MECH LAB"}


def test_min_resources_excludes_insufficient_room():
    section = Section(section_code="BSIT 1A", headcount=35)
    profile = CourseProfile(course_code="PC318", comlab_requirement="REQUIRED",
                             min_resources={"computers": 35})
    rooms = _rooms()
    rooms[1].resources["computers"] = 20
    candidates = candidate_rooms(section, profile, rooms)
    assert candidates == []


def test_meets_min_resources_bool_flag():
    room = _rooms()[1]
    room.resources["internet"] = False
    assert meets_min_resources(room, {"internet": 1}) is False


def test_meets_min_resources_key_entirely_absent_fails():
    # Most real rooms won't enumerate every possible resource key -- a required
    # resource that's simply missing from room.resources (not present-as-False)
    # must still fail the check, not be silently treated as satisfied.
    room = _rooms()[0]  # RM 29, resources={} (a CLASSROOM lists none)
    assert meets_min_resources(room, {"projector": 1}) is False
