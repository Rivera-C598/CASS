from prototype.models import Meeting


def apply_friday_guard(meeting: Meeting) -> Meeting:
    """A currently-active real university policy: Friday classes are online-only,
    no physical room needed (design doc §8b). This is a single hardcoded guard,
    not the general Policy Engine (doc Phase 5) -- no toggle, no reversibility,
    no scope/date-range targeting. It exists because the policy is real and active
    today. Applied after modality inference, before validation/solving, so the
    solver never attempts to allocate a room for a Friday meeting."""
    if meeting.day == "FRIDAY":
        return meeting.model_copy(update={"modality": "ONLINE", "room": None})
    return meeting
