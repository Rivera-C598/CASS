import json
from prototype.models import Meeting
from prototype.inputs.filter_config import load_filter_config, apply_filter


def _meeting(instructor, section):
    return Meeting(instructor=instructor, course_code="PC318", section=section, year_level=3,
                   day="MONDAY", start_time="09:00", end_time="12:00", modality="F2F", room="RM 29")


def test_filter_by_instructor(tmp_path):
    path = tmp_path / "filter.json"
    path.write_text(json.dumps({"instructors": ["Alfoja, Kevin"]}))
    config = load_filter_config(str(path))
    meetings = [_meeting("Alfoja, Kevin", "BSIT 3A"), _meeting("Someone Else", "BSIT 3A")]
    result = apply_filter(meetings, config)
    assert len(result) == 1
    assert result[0].instructor == "Alfoja, Kevin"


def test_filter_by_section(tmp_path):
    path = tmp_path / "filter.json"
    path.write_text(json.dumps({"sections": ["BSIT 1A"]}))
    config = load_filter_config(str(path))
    meetings = [_meeting("A", "BSIT 1A"), _meeting("A", "BSIT 4A")]
    result = apply_filter(meetings, config)
    assert len(result) == 1
    assert result[0].section == "BSIT 1A"


def test_no_filter_keys_returns_everything(tmp_path):
    path = tmp_path / "filter.json"
    path.write_text(json.dumps({}))
    config = load_filter_config(str(path))
    meetings = [_meeting("A", "BSIT 1A"), _meeting("B", "BSIT 4A")]
    result = apply_filter(meetings, config)
    assert len(result) == 2
