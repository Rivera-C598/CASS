from prototype.models import Meeting, Room, CourseProfile
from prototype.solver.shortfall import compute_comlab_shortfall


def _meeting(course, start, end):
    return Meeting(instructor="A", course_code=course, section="BSIT 1A", year_level=1,
                   day="MONDAY", start_time=start, end_time=end, modality="F2F", room=None)


def test_shortfall_reported_when_demand_exceeds_capacity():
    meetings = [_meeting("PROG101", "07:00", "22:00")]  # 900 minutes, one day
    rooms = [Room(room_code="COMLAB 1", building="COT", capacity=40, room_type="COMPUTER_LAB")]
    profiles = {"PROG101": CourseProfile(course_code="PROG101", comlab_requirement="REQUIRED")}
    result = compute_comlab_shortfall(meetings, rooms, profiles)
    assert result["demand_minutes"] == 900
    assert result["available_minutes"] == 12 * 60 * 6  # one COMLAB, 12h/day, 6 days/week
    assert result["shortfall_minutes"] == 0  # 900 < 4320, no shortfall in this case


def test_no_comlab_rooms_means_full_demand_is_shortfall():
    meetings = [_meeting("PROG101", "07:00", "10:00")]  # 180 minutes
    rooms = []  # no COMLABs in roster at all
    profiles = {"PROG101": CourseProfile(course_code="PROG101", comlab_requirement="REQUIRED")}
    result = compute_comlab_shortfall(meetings, rooms, profiles)
    assert result["available_minutes"] == 0
    assert result["shortfall_minutes"] == 180
