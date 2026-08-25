import json
from prototype.models import Room


def load_rooms(path: str) -> list[Room]:
    with open(path, "r", encoding="utf-8") as f:
        raw = json.load(f)
    rooms = []
    seen_codes = set()
    for entry in raw:
        code = entry["room_code"]
        if code in seen_codes:
            # rooms.json is hand-authored (design doc §6) -- the same duplicate-key
            # risk load_sections/load_course_profiles already guard against. Left
            # unguarded here, a duplicate room_code would make room_allocator.py's
            # assign_vars[(meeting_index, room_code)] dict silently collide: the
            # second Room's variable would shadow the first's, and the read-back
            # loop could miss that the solver actually assigned the first (now
            # invisible) variable to 1 -- producing a false UNSATISFIED for a
            # meeting the solver genuinely placed (found in whole-system review).
            raise ValueError(f"{path}: duplicate room_code {code!r}")
        seen_codes.add(code)
        rooms.append(Room(**entry))
    return rooms
