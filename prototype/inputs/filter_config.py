import json
from prototype.models import Meeting, OfferingSelector

_VALID_KEYS = {"instructors", "sections", "offerings"}


def load_filter_config(path: str) -> dict:
    """Expected shape: {"instructors": [...], "sections": [...]} -- either or
    both keys may be omitted/empty, meaning 'no restriction on that axis'.
    This is how an operator picks a small instructor/room roster to work with
    (design doc §6): any size, any composition, freely chosen per run.

    Raises ValueError on an unrecognized top-level key or a non-list value for
    "instructors"/"sections" -- this file is hand-authored (same class of input
    as rooms.json/sections.json, design doc §6), and a typo'd key (e.g.
    "instructor" instead of "instructors") would otherwise silently no-op the
    filter and pass every meeting through instead of narrowing anything."""
    with open(path, "r", encoding="utf-8") as f:
        config = json.load(f)
    unknown_keys = set(config) - _VALID_KEYS
    if unknown_keys:
        raise ValueError(f"{path}: unrecognized filter key(s) {sorted(unknown_keys)!r}, expected {sorted(_VALID_KEYS)!r}")
    for key in _VALID_KEYS:
        if key in config and not isinstance(config[key], list):
            raise ValueError(f"{path}: {key!r} must be a list, got {type(config[key]).__name__}")
    config["offerings"] = [
        OfferingSelector.model_validate(item).model_dump()
        for item in config.get("offerings", [])
    ]
    return config


def apply_filter(meetings: list[Meeting], filter_config: dict) -> list[Meeting]:
    """Both axes combine as AND (narrowing), not OR -- an operator filtering by
    both instructor and section gets meetings matching both, matching design
    doc §6's "narrow the dataset down to a subset" intent."""
    instructors = filter_config.get("instructors")
    sections = filter_config.get("sections")
    offerings = {
        OfferingSelector.model_validate(item).key()
        for item in filter_config.get("offerings", [])
    }
    result = meetings
    if instructors:
        result = [m for m in result if m.instructor in instructors]
    if sections:
        result = [m for m in result if m.section in sections]
    if offerings:
        result = [
            m for m in result
            if (m.instructor, m.course_code, m.section) in offerings
        ]
    return result
