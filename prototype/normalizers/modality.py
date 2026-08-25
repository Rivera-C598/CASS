import re

ALM_PATTERN = re.compile(r"alternative learning modality", re.IGNORECASE)


def infer_modality(room_field: str | None) -> tuple[str, str | None]:
    """Real room-utilization workbooks embed modality inline in the room-field text
    (e.g. "Alternative Learning Modality CME 5" instead of a room code) rather than
    using a dedicated modality column. This decodes that convention.
    A missing room field is treated as F2F/no-room -- the validator flags it as a
    missing-field finding rather than this function guessing a modality."""
    if not room_field or not room_field.strip():
        return "F2F", None
    if ALM_PATTERN.search(room_field):
        return "ALM", None
    return "F2F", room_field.strip()
