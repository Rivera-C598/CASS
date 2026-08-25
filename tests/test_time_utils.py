from prototype.time_utils import to_minutes, duration_minutes


def test_to_minutes_monday_seven_am():
    assert to_minutes("MONDAY", "07:00") == 7 * 60


def test_to_minutes_tuesday_offset_by_a_day():
    assert to_minutes("TUESDAY", "07:00") == 1440 + 7 * 60


def test_duration_minutes():
    assert duration_minutes("09:00", "12:00") == 180
