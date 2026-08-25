import json
from prototype.models import CourseProfile


def load_course_profiles(path: str) -> dict[str, CourseProfile]:
    with open(path, "r", encoding="utf-8") as f:
        raw = json.load(f)
    profiles: dict[str, CourseProfile] = {}
    for entry in raw:
        code = entry["course_code"]
        if code in profiles:
            # course_profiles.json is hand-authored (design doc §6) -- silent
            # last-write-wins here would corrupt resource-requirement data feeding
            # the solver with no trace for the operator to debug.
            raise ValueError(f"{path}: duplicate course_code {code!r}")
        profiles[code] = CourseProfile(**entry)
    return profiles


def get_course_profile(profiles: dict[str, CourseProfile], course_code: str) -> CourseProfile:
    """Missing course -> safe default: general classroom only, no special
    requirement, no priority boost (design doc §5)."""
    return profiles.get(course_code, CourseProfile(course_code=course_code))
