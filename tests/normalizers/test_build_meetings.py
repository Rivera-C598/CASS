from prototype.normalizers.build_meetings import build_meeting, build_meetings


def _raw(**overrides):
    base = {
        "instructor": "Alfoja, Kevin",
        "course_code": "PATHFit 2",
        "section": "BIT COMP - 2C 26",
        "room_field": "Kadasig Gym 4",
        "day": "MONDAY",
        "start_time": "07:00",
        "end_time": "09:00",
    }
    base.update(overrides)
    return base


def test_build_meeting_happy_path():
    m = build_meeting(_raw())
    assert m.instructor == "Alfoja, Kevin"
    assert m.year_level == 2
    assert m.modality == "F2F"
    assert m.room == "Kadasig Gym 4"


def test_build_meeting_applies_friday_guard():
    m = build_meeting(_raw(day="FRIDAY"))
    assert m.modality == "ONLINE"
    assert m.room is None


def test_build_meeting_infers_alm_modality():
    m = build_meeting(_raw(room_field="Alternative Learning Modality CME 5"))
    assert m.modality == "ALM"
    assert m.room is None


def test_build_meeting_returns_none_for_missing_section():
    assert build_meeting(_raw(section="")) is None


def test_build_meeting_returns_none_for_unparseable_section():
    assert build_meeting(_raw(section="NO YEAR HERE")) is None


def test_build_meeting_normalizes_letterless_section_to_a():
    meeting = build_meeting(_raw(section="BSEE 1 N - 26"))
    assert meeting.section == "BSEE 1A N - 26"
    assert meeting.year_level == 1


def test_build_meetings_splits_good_and_rejected():
    raw_records = [_raw(), _raw(section="NO YEAR HERE")]
    meetings, rejected = build_meetings(raw_records)
    assert len(meetings) == 1
    assert len(rejected) == 1
    assert rejected[0]["section"] == "NO YEAR HERE"


def test_build_meeting_rejects_suspect_records_even_if_otherwise_valid():
    assert build_meeting(_raw(suspect=True)) is None


def test_build_meetings_routes_suspect_records_to_rejected():
    raw_records = [_raw(), _raw(suspect=True)]
    meetings, rejected = build_meetings(raw_records)
    assert len(meetings) == 1
    assert len(rejected) == 1
    assert rejected[0]["suspect"] is True


def test_build_meeting_returns_none_for_malformed_time():
    assert build_meeting(_raw(start_time="09:99")) is None


def test_build_meeting_returns_none_for_missing_required_field():
    raw = _raw()
    del raw["instructor"]
    assert build_meeting(raw) is None
