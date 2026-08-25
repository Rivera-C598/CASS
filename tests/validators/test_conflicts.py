from prototype.models import Meeting
from prototype.validators.conflicts import detect_conflicts, detect_unknown_rooms


def _meeting(**overrides):
    base = dict(instructor="A", course_code="PC318", section="BSIT 3A", year_level=3,
                day="MONDAY", start_time="09:00", end_time="12:00", modality="F2F", room="RM 29")
    base.update(overrides)
    return Meeting(**base)


def test_no_conflicts_for_disjoint_meetings():
    meetings = [_meeting(), _meeting(instructor="B", section="BSIT 4A", room="RM 30",
                                      start_time="13:00", end_time="16:00")]
    report = detect_conflicts(meetings)
    assert report.findings == []


def test_instructor_double_booking_detected():
    meetings = [_meeting(), _meeting(section="BSIT 4A", room="RM 30")]
    report = detect_conflicts(meetings)
    assert any(f.category == "INSTRUCTOR_CONFLICT" for f in report.findings)


def test_room_double_booking_detected():
    meetings = [_meeting(), _meeting(instructor="B", section="BSIT 4A")]
    report = detect_conflicts(meetings)
    assert any(f.category == "ROOM_CONFLICT" for f in report.findings)


def test_room_conflicts_can_be_ignored_when_source_rooms_are_non_authoritative():
    meetings = [_meeting(instructor="A"), _meeting(instructor="B", section="BSIT 1B")]
    report = detect_conflicts(meetings, include_room_conflicts=False)
    assert not any(f.category == "ROOM_CONFLICT" for f in report.findings)


def test_section_double_booking_detected():
    meetings = [_meeting(), _meeting(instructor="B", room="RM 30")]
    report = detect_conflicts(meetings)
    assert any(f.category == "SECTION_CONFLICT" for f in report.findings)


def test_duplicate_meeting_detected():
    meetings = [_meeting(), _meeting()]
    report = detect_conflicts(meetings)
    assert any(f.category == "DUPLICATE_MEETING" for f in report.findings)


def test_non_overlapping_same_room_different_time_is_fine():
    meetings = [_meeting(), _meeting(instructor="B", section="BSIT 4A",
                                      start_time="13:00", end_time="16:00")]
    report = detect_conflicts(meetings)
    assert report.findings == []


def test_unknown_room_flagged():
    meetings = [_meeting(room="GHOST ROOM")]
    report = detect_unknown_rooms(meetings, known_room_codes={"RM 29", "RM 30"})
    assert any(f.category == "UNKNOWN_ROOM" for f in report.findings)
