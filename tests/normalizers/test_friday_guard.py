from prototype.models import Meeting
from prototype.normalizers.friday_guard import apply_friday_guard


def test_friday_meeting_becomes_online_with_no_room():
    m = Meeting(instructor="A", course_code="AP6", section="BSIT 3A", year_level=3,
                day="FRIDAY", start_time="13:00", end_time="16:00", modality="F2F", room="COMLAB 1")
    result = apply_friday_guard(m)
    assert result.modality == "ONLINE"
    assert result.room is None


def test_non_friday_meeting_is_unchanged():
    m = Meeting(instructor="A", course_code="AP6", section="BSIT 3A", year_level=3,
                day="MONDAY", start_time="13:00", end_time="16:00", modality="F2F", room="COMLAB 1")
    result = apply_friday_guard(m)
    assert result.modality == "F2F"
    assert result.room == "COMLAB 1"
