from prototype.models import Meeting, Room, CourseProfile
from prototype.time_utils import duration_minutes
from prototype.inputs.course_profiles import get_course_profile

# Naive weekly-capacity assumption: each COMLAB is usable 12 hours/day, 6 days/week.
# This is a coarse placeholder heuristic for the SUMMARY sheet (design doc §9,
# parent doc §41 style) -- an operator with real operating-hours data can refine
# it later; it is not meant as a precise capacity model.
ASSUMED_HOURS_PER_DAY = 12
ASSUMED_DAYS_PER_WEEK = 6


def compute_comlab_shortfall(
    meetings: list[Meeting], rooms: list[Room], course_profiles: dict[str, CourseProfile],
) -> dict:
    demand_minutes = 0
    for meeting in meetings:
        if meeting.modality != "F2F":
            continue
        profile = get_course_profile(course_profiles, meeting.course_code)
        if profile.comlab_requirement in ("REQUIRED", "STRONGLY_PREFERRED"):
            demand_minutes += duration_minutes(meeting.start_time, meeting.end_time)

    comlab_count = sum(1 for r in rooms if r.room_type == "COMPUTER_LAB")
    available_minutes = comlab_count * ASSUMED_HOURS_PER_DAY * 60 * ASSUMED_DAYS_PER_WEEK
    shortfall = max(0, demand_minutes - available_minutes)
    return {
        "demand_minutes": demand_minutes,
        "available_minutes": available_minutes,
        "shortfall_minutes": shortfall,
    }
