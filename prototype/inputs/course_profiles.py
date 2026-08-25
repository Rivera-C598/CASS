import json
from prototype.models import CourseProfile


def load_course_profiles(path: str) -> dict[str, CourseProfile]:
    with open(path, "r", encoding="utf-8") as f:
        raw = json.load(f)
    return {entry["course_code"]: CourseProfile(**entry) for entry in raw}


def get_course_profile(profiles: dict[str, CourseProfile], course_code: str) -> CourseProfile:
    """Missing course -> safe default: general classroom only, no special
    requirement, no priority boost (design doc §5)."""
    return profiles.get(course_code, CourseProfile(course_code=course_code))
