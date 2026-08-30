import json

import pytest

from prototype.inputs.locked_assignments import load_locked_assignments


def _lock(**updates):
    value = {
        "instructor": "Instructor A",
        "course_code": "LAB101",
        "section": "BSIT 1A",
        "day": "MONDAY",
        "start_time": "09:00",
        "end_time": "11:00",
        "room_code": "COMLAB 1",
        "year_level": 1,
    }
    value.update(updates)
    return value


def test_load_locked_assignments_accepts_non_overlapping_schedule(tmp_path):
    path = tmp_path / "locked.json"
    path.write_text(json.dumps([
        _lock(),
        _lock(course_code="LAB102", start_time="11:00", end_time="12:00"),
    ]), encoding="utf-8")
    assert len(load_locked_assignments(str(path))) == 2


def test_load_locked_assignments_rejects_instructor_overlap(tmp_path):
    path = tmp_path / "locked.json"
    path.write_text(json.dumps([
        _lock(),
        _lock(
            course_code="LECTURE101", section="BSIT 2A", room_code="RM 1",
            start_time="10:00", end_time="12:00",
        ),
    ]), encoding="utf-8")
    with pytest.raises(ValueError, match="overlapping locked assignments for instructor"):
        load_locked_assignments(str(path))
