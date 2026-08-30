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


def test_required_named_specialized_resource_rejects_other_specialized_labs():
    section = Section(section_code="PE 1", headcount=25)
    profile = CourseProfile(
        course_code="PATHFit 1", specialized_resource="gym",
        specialized_requirement="REQUIRED",
    )
    rooms = _rooms() + [
        Room(
            room_code="KADASIG GYM 1", building="KADASIG", capacity=30,
            room_type="SPECIALIZED_LAB", resources={"gym": True},
        ),
    ]

    candidates = candidate_rooms(section, profile, rooms)

    assert [room.room_code for room in candidates] == ["KADASIG GYM 1"]


def test_not_needed_allows_any_room_type_that_fits_capacity():
    section = Section(section_code="BSIT 2A", headcount=20)
    profile = CourseProfile(course_code="THEORY101")
    candidates = candidate_rooms(section, profile, _rooms())
    assert {r.room_code for r in candidates} == {"RM 29", "COMLAB 1", "MECH LAB"}


def test_room_course_allowlist_keeps_ordinary_courses_out_of_shared_facility_zone():
    section = Section(section_code="BSIT 1A", headcount=20)
    gym = Room(
        room_code="KADASIG GYM 1", building="KADASIG", capacity=30,
        room_type="SPECIALIZED_LAB", resources={"gym": True},
        allowed_course_codes=["PATHFit 1", "PATHFit 2", "PATHFit 3"],
    )

    lecture_candidates = candidate_rooms(
        section, CourseProfile(course_code="GEC-MMW"), [gym],
    )
    pathfit_candidates = candidate_rooms(
        section,
        CourseProfile(
            course_code="PATHFit 1", specialized_requirement="REQUIRED",
            min_resources={"gym": 1},
        ),
        [gym],
    )

    assert lecture_candidates == []
    assert [room.room_code for room in pathfit_candidates] == ["KADASIG GYM 1"]


def test_room_unavailable_day_is_a_hard_candidate_constraint():
    section = Section(section_code="BSIT 1A", headcount=20)
    room = Room(
        room_code="RM 41", building="COT", capacity=30,
        room_type="CLASSROOM", unavailable_days=["SATURDAY"],
    )
    profile = CourseProfile(course_code="GEC-MMW")

    assert candidate_rooms(section, profile, [room], day="FRIDAY") == [room]
    assert candidate_rooms(section, profile, [room], day="SATURDAY") == []


def test_reserved_instructor_can_use_otherwise_unavailable_room_on_reserved_day():
    section = Section(section_code="BIT ELEC - 1A N 26", headcount=20)
    room = Room(
        room_code="RM 41", building="COT", capacity=30,
        room_type="CLASSROOM", unavailable_days=["SATURDAY"],
        reserved_instructor_by_day={"SATURDAY": "Mata, John Loie"},
    )
    profile = CourseProfile(course_code="ElcTech 111")

    assert candidate_rooms(
        section, profile, [room], day="SATURDAY", instructor="Mata, John Loie",
    ) == [room]
    assert candidate_rooms(
        section, profile, [room], day="SATURDAY", instructor="Other Instructor",
    ) == []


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
