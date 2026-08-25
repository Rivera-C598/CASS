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


def test_section_defaults_headcount():
    s = Section(section_code="BSIT 3A")
    assert s.headcount == 40


def test_course_profile_defaults_to_not_needed():
    p = CourseProfile(course_code="UNKNOWN101")
    assert p.comlab_requirement == "NOT_NEEDED"
    assert p.specialized_requirement == "NOT_NEEDED"
    assert p.min_resources == {}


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
