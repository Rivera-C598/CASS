from prototype.models import Room, Section, CourseProfile


def meets_min_resources(room: Room, min_resources: dict[str, int]) -> bool:
    for resource_name, min_quantity in min_resources.items():
        have = room.resources.get(resource_name, 0)
        if isinstance(have, bool):
            if not have:
                return False
        elif have < min_quantity:
            return False
    return True


def candidate_rooms(section: Section, profile: CourseProfile, rooms: list[Room]) -> list[Room]:
    """Hard-constraint filtering (design doc §7, H004/H008): a room is only a
    candidate if it fits the section's headcount and satisfies any REQUIRED
    resource level. STRONGLY_PREFERRED/PREFERRED are NOT filtered here -- they
    only affect the solver's objective weighting, since the activity can still
    proceed without them (design doc §10)."""
    candidates = []
    for room in rooms:
        if room.capacity < section.headcount:
            continue
        if profile.comlab_requirement == "REQUIRED" and room.room_type != "COMPUTER_LAB":
            continue
        if profile.specialized_requirement == "REQUIRED" and room.room_type != "SPECIALIZED_LAB":
            continue
        if not meets_min_resources(room, profile.min_resources):
            continue
        candidates.append(room)
    return candidates
