import json

from prototype.models import LockedAssignment


def load_locked_assignments(path: str) -> list[LockedAssignment]:
    with open(path, "r", encoding="utf-8") as file:
        raw = json.load(file)
    if not isinstance(raw, list):
        raise ValueError(f"{path}: locked assignments must be a JSON list")
    locks = [LockedAssignment.model_validate(item) for item in raw]
    identities = [
        (
            lock.instructor, lock.course_code, lock.section,
            lock.day, lock.start_time, lock.end_time, lock.room_code,
        )
        for lock in locks
    ]
    if len(identities) != len(set(identities)):
        raise ValueError(f"{path}: duplicate locked assignment")
    occupied: dict[tuple[str, str, str], list[LockedAssignment]] = {}
    for lock in locks:
        for dimension, value in (
            ("instructor", lock.instructor),
            ("section", lock.section),
            ("room", lock.room_code),
        ):
            occupied.setdefault((dimension, value, lock.day), []).append(lock)
    for (dimension, value, day), group in occupied.items():
        group.sort(key=lambda lock: lock.start_time)
        for left, right in zip(group, group[1:]):
            if left.end_time > right.start_time:
                raise ValueError(
                    f"{path}: overlapping locked assignments for {dimension} "
                    f"{value!r} on {day}: {left.start_time}-{left.end_time} and "
                    f"{right.start_time}-{right.end_time}"
                )
    return locks
