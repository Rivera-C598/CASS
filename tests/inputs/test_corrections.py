import json

import pytest

from prototype.inputs.corrections import apply_raw_corrections, load_corrections


def test_load_and_apply_count_checked_corrections(tmp_path):
    path = tmp_path / "corrections.json"
    path.write_text(json.dumps([{
        "match": {"source_cell": "G33"},
        "set": {"start_time": "08:00", "end_time": "10:00"},
        "expected_matches": 1,
        "note": "confirmed by scheduler",
    }]))
    corrections = load_corrections(str(path))
    original = [{"source_cell": "G33", "start_time": "09:00", "end_time": "09:00"}]
    corrected, audit = apply_raw_corrections(original, corrections)
    assert corrected[0]["start_time"] == "08:00"
    assert corrected[0]["end_time"] == "10:00"
    assert original[0]["start_time"] == "09:00"
    assert audit[0]["before"] == {"start_time": "09:00", "end_time": "09:00"}


def test_apply_correction_fails_when_expected_count_does_not_match():
    with pytest.raises(ValueError, match="expected 1 match"):
        apply_raw_corrections([], [{"match": {"source_cell": "G33"}, "set": {"end_time": "10:00"}}])


def test_load_and_apply_count_checked_drop_correction(tmp_path):
    path = tmp_path / "corrections.json"
    path.write_text(json.dumps([{
        "match": {"source_cell": "G33"},
        "drop": True,
        "expected_matches": 1,
        "note": "confirmed duplicate",
    }]))
    corrections = load_corrections(str(path))
    original = [
        {"source_cell": "G29", "course_code": "AST 315"},
        {"source_cell": "G33", "course_code": "AST 315"},
    ]

    corrected, audit = apply_raw_corrections(original, corrections)

    assert corrected == [{"source_cell": "G29", "course_code": "AST 315"}]
    assert original[1]["source_cell"] == "G33"
    assert audit[0]["after"] == {"dropped": True}
    assert audit[0]["before"]["course_code"] == "AST 315"


@pytest.mark.parametrize("correction", [
    {"match": {"source_cell": "G33"}, "drop": True, "set": {"end_time": "10:00"}},
    {"match": {"source_cell": "G33"}, "drop": False},
])
def test_load_correction_requires_exactly_one_action(tmp_path, correction):
    path = tmp_path / "corrections.json"
    path.write_text(json.dumps([correction]))

    with pytest.raises(ValueError, match="exactly one action"):
        load_corrections(str(path))
