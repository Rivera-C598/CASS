from prototype.models import Meeting, Room, CourseProfile
from prototype.solver.room_allocator import Assignment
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


def test_preferred_and_not_needed_courses_excluded_from_demand():
    meetings = [
        _meeting("PREFCOURSE", "07:00", "09:00"),   # PREFERRED, not counted
        _meeting("PLAINCOURSE", "09:00", "11:00"),  # NOT_NEEDED, not counted
    ]
    rooms = [Room(room_code="COMLAB 1", building="COT", capacity=40, room_type="COMPUTER_LAB")]
    profiles = {"PREFCOURSE": CourseProfile(course_code="PREFCOURSE", comlab_requirement="PREFERRED")}
    result = compute_comlab_shortfall(meetings, rooms, profiles)
    assert result["demand_minutes"] == 0


def test_non_f2f_meetings_excluded_from_demand():
    meeting = Meeting(instructor="A", course_code="PROG101", section="BSIT 1A", year_level=1,
                       day="FRIDAY", start_time="09:00", end_time="12:00", modality="ONLINE", room=None)
    rooms = [Room(room_code="COMLAB 1", building="COT", capacity=40, room_type="COMPUTER_LAB")]
    profiles = {"PROG101": CourseProfile(course_code="PROG101", comlab_requirement="REQUIRED")}
    result = compute_comlab_shortfall([meeting], rooms, profiles)
    assert result["demand_minutes"] == 0


def test_multiple_comlab_rooms_combine_capacity():
    rooms = [
        Room(room_code="COMLAB 1", building="COT", capacity=40, room_type="COMPUTER_LAB"),
        Room(room_code="COMLAB 2", building="COT", capacity=40, room_type="COMPUTER_LAB"),
        Room(room_code="RM 29", building="COT", capacity=45, room_type="CLASSROOM"),  # not a COMLAB
    ]
    result = compute_comlab_shortfall([], rooms, {})
    assert result["available_minutes"] == 2 * 12 * 60 * 6


def test_required_and_strongly_preferred_demand_both_counted():
    meetings = [
        _meeting("REQCOURSE", "07:00", "09:00"),          # REQUIRED, 120 min
        _meeting("STRONGCOURSE", "09:00", "10:30"),        # STRONGLY_PREFERRED, 90 min
    ]
    profiles = {
        "REQCOURSE": CourseProfile(course_code="REQCOURSE", comlab_requirement="REQUIRED"),
        "STRONGCOURSE": CourseProfile(course_code="STRONGCOURSE", comlab_requirement="STRONGLY_PREFERRED"),
    }
    result = compute_comlab_shortfall(meetings, [], profiles)
    assert result["demand_minutes"] == 120 + 90


def test_post_allocation_metrics_subtract_all_comlab_occupancy():
    meetings = [
        _meeting("PLAIN", "07:00", "10:00"),
        _meeting("PROG101", "10:00", "12:00"),
    ]
    rooms = [Room(
        room_code="COMLAB 1", building="COT", capacity=40,
        room_type="COMPUTER_LAB", owner_instructor="A",
    )]
    profiles = {
        "PROG101": CourseProfile(course_code="PROG101", comlab_requirement="REQUIRED"),
    }
    assignments = [
        Assignment(meeting_index=0, room_code="COMLAB 1"),
        Assignment(meeting_index=1, room_code=None),
    ]

    result = compute_comlab_shortfall(meetings, rooms, profiles, assignments)
    assert result["booked_minutes"] == 180
    assert result["residual_available_minutes"] == 12 * 60 * 6 - 180
    assert result["unserved_demand_minutes"] == 120


def test_comlab_assignment_serves_demand_and_hybrid_counts():
    meeting = Meeting(
        instructor="A", course_code="PROG101", section="BSIT 1A", year_level=1,
        day="MONDAY", start_time="09:00", end_time="11:00", modality="HYBRID", room=None,
    )
    rooms = [Room(
        room_code="COMLAB 1", building="COT", capacity=40, room_type="COMPUTER_LAB",
    )]
    profiles = {
        "PROG101": CourseProfile(course_code="PROG101", comlab_requirement="REQUIRED"),
    }
    assignments = [Assignment(meeting_index=0, room_code="COMLAB 1")]

    result = compute_comlab_shortfall([meeting], rooms, profiles, assignments)
    assert result["demand_minutes"] == 120
    assert result["booked_minutes"] == 120
    assert result["unserved_demand_minutes"] == 0
    assert result["residual_shortfall_minutes"] == 0


def test_flexible_dropped_repetition_is_not_counted_as_unserved_demand():
    meetings = [
        _meeting("PROG101", "07:00", "10:00"),
        _meeting("PROG101", "07:00", "10:00"),
    ]
    rooms = [Room(
        room_code="COMLAB 1", building="COT", capacity=40, room_type="COMPUTER_LAB",
    )]
    profiles = {
        "PROG101": CourseProfile(course_code="PROG101", comlab_requirement="REQUIRED"),
    }
    assignments = [
        Assignment(meeting_index=0, room_code="COMLAB 1"),
        Assignment(meeting_index=1, room_code=None, dropped_repeat=True),
    ]
    result = compute_comlab_shortfall(meetings, rooms, profiles, assignments)
    assert result["demand_minutes"] == 180
    assert result["unserved_demand_minutes"] == 0
