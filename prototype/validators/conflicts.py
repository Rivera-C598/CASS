from prototype.models import Meeting
from prototype.validators.report import ValidationReport
from prototype.time_utils import to_minutes


def _overlaps(a: Meeting, b: Meeting) -> bool:
    a_start, a_end = to_minutes(a.day, a.start_time), to_minutes(a.day, a.end_time)
    b_start, b_end = to_minutes(b.day, b.start_time), to_minutes(b.day, b.end_time)
    return a_start < b_end and b_start < a_end


def detect_conflicts(meetings: list[Meeting], include_room_conflicts: bool = True) -> ValidationReport:
    report = ValidationReport()
    seen = set()
    for meeting in meetings:
        key = (meeting.instructor, meeting.course_code, meeting.section, meeting.day,
               meeting.start_time, meeting.end_time)
        if key in seen:
            report.add("WARNING", "DUPLICATE_MEETING",
                        f"Duplicate meeting: {meeting.instructor} {meeting.course_code} "
                        f"{meeting.section} {meeting.day} {meeting.start_time}-{meeting.end_time}")
        seen.add(key)

    for i, a in enumerate(meetings):
        for b in meetings[i + 1:]:
            if a.day != b.day or not _overlaps(a, b):
                continue
            if a.instructor == b.instructor:
                report.add("ERROR", "INSTRUCTOR_CONFLICT",
                            f"{a.instructor} double-booked {a.day} "
                            f"{a.start_time}-{a.end_time} vs {b.start_time}-{b.end_time}")
            if a.section == b.section:
                report.add("ERROR", "SECTION_CONFLICT",
                            f"{a.section} double-booked {a.day} "
                            f"{a.start_time}-{a.end_time} vs {b.start_time}-{b.end_time}")
            if include_room_conflicts and a.room and a.room == b.room:
                report.add("ERROR", "ROOM_CONFLICT",
                            f"{a.room} double-booked {a.day} "
                            f"{a.start_time}-{a.end_time} vs {b.start_time}-{b.end_time}")
    return report


def detect_unknown_rooms(meetings: list[Meeting], known_room_codes: set[str]) -> ValidationReport:
    report = ValidationReport()
    for meeting in meetings:
        if meeting.room and meeting.room not in known_room_codes:
            report.add("WARNING", "UNKNOWN_ROOM",
                        f"Room '{meeting.room}' referenced by {meeting.instructor}/"
                        f"{meeting.section} not found in rooms.json")
    return report
