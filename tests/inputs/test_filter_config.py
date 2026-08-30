import json
import pytest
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


def test_unrecognized_key_raises(tmp_path):
    # A typo'd key (e.g. "instructor" instead of "instructors") must not
    # silently no-op the filter and pass everything through.
    path = tmp_path / "filter.json"
    path.write_text(json.dumps({"instructor": ["Alfoja, Kevin"]}))
    with pytest.raises(ValueError, match="unrecognized filter key"):
        load_filter_config(str(path))


def test_non_list_value_raises(tmp_path):
    # A bare string instead of a list would otherwise silently degrade to
    # substring matching (`in` on a str) rather than list membership.
    path = tmp_path / "filter.json"
    path.write_text(json.dumps({"instructors": "Alfoja, Kevin"}))
    with pytest.raises(ValueError, match="must be a list"):
        load_filter_config(str(path))


def test_both_filters_combine_as_and(tmp_path):
    path = tmp_path / "filter.json"
    path.write_text(json.dumps({"instructors": ["A"], "sections": ["BSIT 1A"]}))
    config = load_filter_config(str(path))
    meetings = [
        _meeting("A", "BSIT 1A"),   # matches both
        _meeting("A", "BSIT 4A"),   # matches instructor only
        _meeting("B", "BSIT 1A"),   # matches section only
    ]
    result = apply_filter(meetings, config)
    assert len(result) == 1
    assert result[0].instructor == "A" and result[0].section == "BSIT 1A"


def test_filter_by_exact_offering_keeps_other_subjects_separate(tmp_path):
    path = tmp_path / "filter.json"
    path.write_text(json.dumps({
        "offerings": [{
            "instructor": "A", "course_code": "LAB101", "section": "BSIT 1A",
        }],
    }))
    config = load_filter_config(str(path))
    meetings = [
        Meeting(instructor="A", course_code="LAB101", section="BSIT 1A", year_level=1,
                day="MONDAY", start_time="09:00", end_time="10:00", modality="F2F"),
        Meeting(instructor="A", course_code="GEC101", section="BSIT 1A", year_level=1,
                day="TUESDAY", start_time="09:00", end_time="10:00", modality="F2F"),
    ]
    result = apply_filter(meetings, config)
    assert [meeting.course_code for meeting in result] == ["LAB101"]
