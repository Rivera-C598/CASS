from typing import TYPE_CHECKING

from prototype.models import Meeting, Room, CourseProfile
from prototype.time_utils import duration_minutes
from prototype.inputs.course_profiles import get_course_profile

if TYPE_CHECKING:
    from prototype.solver.room_allocator import Assignment

# Naive weekly-capacity assumption: each COMLAB is usable 12 hours/day, 6 days/week.
# This is a coarse placeholder heuristic for the SUMMARY sheet (design doc §9,
# parent doc §41 style) -- an operator with real operating-hours data can refine
# it later; it is not meant as a precise capacity model.
ASSUMED_HOURS_PER_DAY = 12
ASSUMED_DAYS_PER_WEEK = 6


def compute_comlab_shortfall(
    meetings: list[Meeting],
    rooms: list[Room],
    course_profiles: dict[str, CourseProfile],
    assignments: list["Assignment"] | None = None,
) -> dict:
    """Return theoretical and post-allocation COMLAB capacity indicators.

    Passing assignments subtracts every scheduled COMLAB occupant, including an
    owner teaching a non-COMLAB course, and counts REQUIRED/STRONGLY_PREFERRED
    meetings outside a COMLAB as unserved demand. This makes ownership visible
    in the operational figure without pretending an owned room is unavailable
    for the entire week.

    Known limitations of this coarse SUMMARY-sheet signal:

    1. Counts STRONGLY_PREFERRED demand at the same weight as REQUIRED, but the
       actual solver (room_allocator.py) only hard-enforces REQUIRED -- a
       STRONGLY_PREFERRED course that can't get a COMLAB is happily assigned a
       general classroom instead, with no real solver failure. "Unserved demand"
       therefore includes unmet preferences as well as hard requirements.
    2. Compares WEEKLY totals only -- demand concentrated on one specific day
       can exceed that day's real capacity even while shortfall_minutes reads 0,
       because this function has no notion of which day a meeting falls on
       (unlike the solver, which reasons per time-slot via NoOverlap). A "0"
       here is not proof every day is fine. Residual capacity is also an
       aggregate subtraction from the assumed weekly total, not a slot-level
       feasibility calculation.
    """
    comlab_codes = {room.room_code for room in rooms if room.room_type == "COMPUTER_LAB"}
    assignment_by_index = {
        assignment.meeting_index: assignment
        for assignment in assignments or []
    }

    demand_minutes = 0
    unserved_demand_minutes = 0
    for index, meeting in enumerate(meetings):
        if meeting.modality not in {"F2F", "HYBRID"}:
            continue
        assignment = assignment_by_index.get(index)
        if assignment is not None and assignment.dropped_repeat:
            continue
        profile = get_course_profile(course_profiles, meeting.course_code)
        if profile.comlab_requirement in ("REQUIRED", "STRONGLY_PREFERRED"):
            meeting_minutes = duration_minutes(meeting.start_time, meeting.end_time)
            demand_minutes += meeting_minutes
            if assignment is None or assignment.room_code not in comlab_codes:
                unserved_demand_minutes += meeting_minutes

    available_minutes = (
        len(comlab_codes) * ASSUMED_HOURS_PER_DAY * 60 * ASSUMED_DAYS_PER_WEEK
    )
    booked_minutes = 0
    for index, assignment in assignment_by_index.items():
        if assignment.room_code not in comlab_codes or not 0 <= index < len(meetings):
            continue
        meeting = meetings[index]
        if meeting.modality in {"F2F", "HYBRID"}:
            booked_minutes += duration_minutes(meeting.start_time, meeting.end_time)

    residual_available_minutes = max(0, available_minutes - booked_minutes)
    shortfall = max(0, demand_minutes - available_minutes)
    residual_shortfall_minutes = max(
        0, unserved_demand_minutes - residual_available_minutes,
    )
    return {
        "demand_minutes": demand_minutes,
        "available_minutes": available_minutes,
        "shortfall_minutes": shortfall,
        "booked_minutes": booked_minutes,
        "residual_available_minutes": residual_available_minutes,
        "unserved_demand_minutes": unserved_demand_minutes,
        "residual_shortfall_minutes": residual_shortfall_minutes,
    }
