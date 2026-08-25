from pydantic import ValidationError

from prototype.models import Meeting
from prototype.normalizers.modality import infer_modality
from prototype.normalizers.year_level import normalize_section_code, parse_year_level
from prototype.normalizers.friday_guard import apply_friday_guard


def build_meeting(raw: dict) -> Meeting | None:
    """Convert one raw importer record into a canonical Meeting.
    Returns None when the record can't be normalized (missing section, a
    section code that doesn't match the expected year-level pattern, or a
    block the scanner flagged as suspect) -- the caller routes rejects to the
    validation report instead of crashing."""
    if not raw.get("section"):
        return None
    if raw.get("suspect", False):
        # block_scanner (Task 3) sets RawBlock.suspect when variable block
        # height may have misaligned the course/section/room read -- a suspect
        # block can hand parse_year_level a course-code substring that
        # coincidentally looks like a valid section suffix (e.g. "-PC 315L"),
        # so this must be checked independently of whether year-level parsing
        # "succeeds".
        return None
    if not isinstance(raw["section"], str):
        return None
    normalized_section = normalize_section_code(raw["section"])
    year_level = parse_year_level(normalized_section)
    if year_level is None:
        return None
    modality, room = infer_modality(raw.get("room_field"))
    try:
        meeting = Meeting(
            instructor=raw["instructor"],
            course_code=raw["course_code"],
            section=normalized_section,
            year_level=year_level,
            day=raw["day"],
            start_time=raw["start_time"],
            end_time=raw["end_time"],
            modality=modality,
            room=room,
        )
    except (KeyError, TypeError, ValueError, ValidationError):
        return None
    return apply_friday_guard(meeting)


def build_meetings(raw_records: list[dict]) -> tuple[list[Meeting], list[dict]]:
    """Returns (meetings, rejected_raw_records). Rejected records feed the
    CONFLICTS sheet as findings rather than aborting the import."""
    meetings: list[Meeting] = []
    rejected: list[dict] = []
    for raw in raw_records:
        meeting = build_meeting(raw)
        if meeting is None:
            rejected.append(raw)
        else:
            meetings.append(meeting)
    return meetings, rejected
