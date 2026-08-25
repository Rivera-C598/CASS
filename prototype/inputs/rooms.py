import json
from prototype.models import Room


def load_rooms(path: str) -> list[Room]:
    with open(path, "r", encoding="utf-8") as f:
        raw = json.load(f)
    return [Room(**entry) for entry in raw]
