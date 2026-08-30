from prototype.models import CourseProfile, Day, Room, Section


def room_available_for_instructor(
    room: Room, day: Day | None, instructor: str | None,
) -> bool:
    if day is None:
        return True
    reserved_for = room.reserved_instructor_by_day.get(day)
    if reserved_for is not None and reserved_for != instructor:
        return False
    if day in room.unavailable_days:
        return reserved_for is not None and reserved_for == instructor
    return True


def meets_min_resources(room: Room, min_resources: dict[str, int]) -> bool:
    for resource_name, min_quantity in min_resources.items():
        have = room.resources.get(resource_name, 0)
        if isinstance(have, bool):
            if not have:
                return False
        elif have < min_quantity:
            return False
    return True


def has_specialized_resource(room: Room, profile: CourseProfile) -> bool:
    if profile.specialized_resource is None:
        return True
    return bool(room.resources.get(profile.specialized_resource, False))


def candidate_rooms(
    section: Section,
    profile: CourseProfile,
    rooms: list[Room],
    day: Day | None = None,
    instructor: str | None = None,
) -> list[Room]:
    """Hard-constraint filtering (design doc §7, H004/H008): a room is only a
    candidate if it fits the section's headcount and satisfies any REQUIRED
    resource level. STRONGLY_PREFERRED/PREFERRED are NOT filtered here -- they
    only affect the solver's objective weighting, since the activity can still
    proceed without them (design doc §10)."""
    candidates = []
    for room in rooms:
        if not room_available_for_instructor(room, day, instructor):
            continue
        if room.capacity < section.headcount:
            continue
        if (
            room.allowed_course_codes
            and profile.course_code.casefold()
            not in {course_code.casefold() for course_code in room.allowed_course_codes}
        ):
            continue
        if profile.allowed_room_types and room.room_type not in profile.allowed_room_types:
            continue
        if profile.comlab_requirement == "REQUIRED" and room.room_type != "COMPUTER_LAB":
            continue
        if profile.specialized_requirement == "REQUIRED":
            if room.room_type != "SPECIALIZED_LAB" or not has_specialized_resource(room, profile):
                continue
        if not meets_min_resources(room, profile.min_resources):
            continue
        candidates.append(room)
    return candidates
