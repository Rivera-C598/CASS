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
    """Known limitations of this heuristic (found in code review, not fixed --
    this stays a coarse SUMMARY-sheet sanity signal, not a solver constraint):

    1. Counts STRONGLY_PREFERRED demand at the same weight as REQUIRED, but the
       actual solver (room_allocator.py) only hard-enforces REQUIRED -- a
       STRONGLY_PREFERRED course that can't get a COMLAB is happily assigned a
       general classroom instead, with no real solver failure. This can overstate
       the case for needing more COMLABs. Cross-check against the solver's own
       per-meeting Unsatisfied count (also on the SUMMARY sheet) before treating
       a nonzero shortfall here as proof of a real capacity problem.
    2. Compares WEEKLY totals only -- demand concentrated on one specific day
       can exceed that day's real capacity even while shortfall_minutes reads 0,
       because this function has no notion of which day a meeting falls on
       (unlike the solver, which reasons per time-slot via NoOverlap). A "0"
       here is not proof every day is fine.
    """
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
