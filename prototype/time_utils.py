DAY_OFFSET = {
    "MONDAY": 0, "TUESDAY": 1, "WEDNESDAY": 2, "THURSDAY": 3,
    "FRIDAY": 4, "SATURDAY": 5, "SUNDAY": 6,
}


def to_minutes(day: str, hhmm: str) -> int:
    """Absolute minute offset from Monday 00:00, for use as a CP-SAT interval coordinate."""
    hours, minutes = map(int, hhmm.split(":"))
    return DAY_OFFSET[day] * 1440 + hours * 60 + minutes


def duration_minutes(start_time: str, end_time: str) -> int:
    sh, sm = map(int, start_time.split(":"))
    eh, em = map(int, end_time.split(":"))
    return (eh * 60 + em) - (sh * 60 + sm)
