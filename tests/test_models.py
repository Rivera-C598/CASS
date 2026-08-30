import pytest
from pydantic import ValidationError

from prototype.models import Meeting, Room, Section, CourseProfile


def test_meeting_requires_valid_day():
    with pytest.raises(ValidationError):
        Meeting(
            instructor="A", course_code="PC318", section="BSIT 3A", year_level=3,
            day="FUNDAY", start_time="09:00", end_time="12:00", modality="F2F", room="COT 29",
        )


def test_meeting_online_has_no_room():
    m = Meeting(
        instructor="A", course_code="AP6", section="BSIT 3A", year_level=3,
        day="FRIDAY", start_time="13:00", end_time="16:00", modality="ONLINE", room=None,
    )
    assert m.room is None


def test_room_type_and_resources():
    r = Room(room_code="COMLAB 1", building="COT", capacity=40, room_type="COMPUTER_LAB",
              resources={"computers": 40, "internet": True})
    assert r.resources["computers"] == 40


def test_room_owner_defaults_to_none_and_strips_name():
    plain = Room(room_code="R1", building="COT", capacity=40, room_type="CLASSROOM")
    owned = Room(
        room_code="R2", building="COT", capacity=40, room_type="CLASSROOM",
        owner_instructor="  Instructor, One  ",
    )
    assert plain.owner_instructor is None
    assert owned.owner_instructor == "Instructor, One"


def test_room_owner_rejects_whitespace_only_name():
    with pytest.raises(ValidationError, match="owner_instructor must not be empty"):
        Room(
            room_code="R1", building="COT", capacity=40, room_type="CLASSROOM",
            owner_instructor="   ",
        )


def test_room_course_allowlist_strips_and_rejects_case_insensitive_duplicates():
    room = Room(
        room_code="KADASIG GYM 1", building="KADASIG", capacity=30,
        room_type="SPECIALIZED_LAB", allowed_course_codes=[" PATHFit 1 "],
    )
    assert room.allowed_course_codes == ["PATHFit 1"]

    with pytest.raises(ValidationError, match="cannot contain duplicates"):
        Room(
            room_code="KADASIG GYM 1", building="KADASIG", capacity=30,
            room_type="SPECIALIZED_LAB",
            allowed_course_codes=["PATHFit 1", "pathfit 1"],
        )


def test_room_rejects_duplicate_or_invalid_unavailable_days():
    with pytest.raises(ValidationError, match="cannot contain duplicates"):
        Room(
            room_code="RM 41", building="COT", capacity=30,
            room_type="CLASSROOM", unavailable_days=["SATURDAY", "SATURDAY"],
        )
    with pytest.raises(ValidationError):
        Room(
            room_code="RM 41", building="COT", capacity=30,
            room_type="CLASSROOM", unavailable_days=["FUNDAY"],
        )


def test_room_day_reservation_strips_and_rejects_empty_instructor():
    room = Room(
        room_code="RM 41", building="COT", capacity=30,
        room_type="CLASSROOM",
        reserved_instructor_by_day={"SATURDAY": "  Mata, John Loie  "},
    )
    assert room.reserved_instructor_by_day == {"SATURDAY": "Mata, John Loie"}

    with pytest.raises(ValidationError, match="reserved instructors must not be empty"):
        Room(
            room_code="RM 41", building="COT", capacity=30,
            room_type="CLASSROOM",
            reserved_instructor_by_day={"SATURDAY": "   "},
        )


def test_section_defaults_headcount():
    s = Section(section_code="BSIT 3A")
    assert s.headcount == 40


def test_course_profile_defaults_to_not_needed():
    p = CourseProfile(course_code="UNKNOWN101")
    assert p.comlab_requirement == "NOT_NEEDED"
    assert p.specialized_requirement == "NOT_NEEDED"
    assert p.min_resources == {}
    assert p.allowed_room_types is None
    assert p.coverage_priority == "NORMAL"


def test_course_profile_derives_priority_from_requirement_or_major_category():
    required = CourseProfile(course_code="LAB101", comlab_requirement="REQUIRED")
    major = CourseProfile(course_code="MAJOR101", subject_category="MAJOR")
    explicit = CourseProfile(
        course_code="OVERRIDE101", subject_category="MAJOR", coverage_priority="NORMAL",
    )
    assert required.coverage_priority == "CRITICAL"
    assert major.coverage_priority == "HIGH"
    assert explicit.coverage_priority == "NORMAL"


def test_course_profile_rejects_both_required_simultaneously():
    # A room can't be both COMPUTER_LAB and SPECIALIZED_LAB -- both fields
    # REQUIRED at once is structurally unsatisfiable (candidate_rooms would
    # always return [], silently indistinguishable from a real room shortage).
    with pytest.raises(ValidationError):
        CourseProfile(course_code="X", comlab_requirement="REQUIRED", specialized_requirement="REQUIRED")


def test_course_profile_allows_one_required_plus_min_resources():
    # The correct pattern for "REQUIRED specialized room that also needs N
    # computers" -- one REQUIRED field, plus min_resources for the quantity.
    p = CourseProfile(course_code="X", specialized_requirement="REQUIRED", min_resources={"computers": 10})
    assert p.specialized_requirement == "REQUIRED"
    assert p.min_resources["computers"] == 10


@pytest.mark.parametrize(
    ("field", "value"),
    [("start_time", "garbage"), ("end_time", "09:99")],
)
def test_meeting_rejects_malformed_times(field, value):
    data = dict(
        instructor="A", course_code="PC318", section="BSIT 3A", year_level=3,
        day="MONDAY", start_time="09:00", end_time="12:00", modality="F2F",
    )
    data[field] = value
    with pytest.raises(ValidationError):
        Meeting(**data)


def test_meeting_rejects_non_positive_duration():
    with pytest.raises(ValidationError, match="end_time must be later"):
        Meeting(
            instructor="A", course_code="PC318", section="BSIT 3A", year_level=3,
            day="MONDAY", start_time="12:00", end_time="09:00", modality="F2F",
        )


def test_meeting_rejects_room_for_online_modality():
    with pytest.raises(ValidationError, match="cannot carry a physical room"):
        Meeting(
            instructor="A", course_code="AP6", section="BSIT 3A", year_level=3,
            day="FRIDAY", start_time="13:00", end_time="16:00", modality="ONLINE", room="RM 29",
        )


def test_room_and_section_require_positive_capacity():
    with pytest.raises(ValidationError):
        Room(room_code="R", building="COT", capacity=0, room_type="CLASSROOM")
    with pytest.raises(ValidationError):
        Section(section_code="S", headcount=0)
