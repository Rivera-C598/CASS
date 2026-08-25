import json
from prototype.models import Meeting


def load_filter_config(path: str) -> dict:
    """Expected shape: {"instructors": [...], "sections": [...]} -- either or
    both keys may be omitted/empty, meaning 'no restriction on that axis'.
    This is how an operator picks a small instructor/room roster to work with
    (design doc §6): any size, any composition, freely chosen per run."""
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def apply_filter(meetings: list[Meeting], filter_config: dict) -> list[Meeting]:
    instructors = filter_config.get("instructors")
    sections = filter_config.get("sections")
    result = meetings
    if instructors:
        result = [m for m in result if m.instructor in instructors]
    if sections:
        result = [m for m in result if m.section in sections]
    return result
