# tests/importers/test_room_utilization_importer.py
from pathlib import Path

import pytest

from prototype.importers.room_utilization_importer import parse_room_utilization_workbook

DATA_DIR = Path(__file__).parent.parent.parent / "CASS-context-xlsx-data"
WORKBOOK = str(DATA_DIR / "DAY and NIGHT CLASS ROOM UTILIZATION.xlsx")
pytestmark = pytest.mark.skipif(
    not Path(WORKBOOK).exists(),
    reason="private real-workbook fixture is not present",
)


def test_parses_without_error():
    records = parse_room_utilization_workbook(WORKBOOK)
    assert len(records) > 0


def test_known_monday_record_in_rm29():
    records = parse_room_utilization_workbook(WORKBOOK)
    matches = [
        r for r in records
        if r["room_code"] == "RM 29" and r["day"] == "MONDAY" and r["start_time"] == "09:00"
    ]
    assert len(matches) == 1
    assert matches[0]["course_code"] == "CompTech 213"
    assert matches[0]["section"] == "BIT COMP - 2A 26"
    assert matches[0]["source_workbook"] == "DAY and NIGHT CLASS ROOM UTILIZATION.xlsx"
    assert matches[0]["source_sheet"] == "RM 29"
    assert matches[0]["source_cell"]


def test_friday_shows_alm_modality_text_in_rm29():
    records = parse_room_utilization_workbook(WORKBOOK)
    matches = [
        r for r in records
        if r["room_code"] == "RM 29" and r["day"] == "FRIDAY" and r["start_time"] == "09:00"
    ]
    assert len(matches) == 1
    assert "Alternative Learning Modality" in matches[0]["modality_field"]


def test_some_real_blocks_are_flagged_suspect():
    # This file has real variable-block-height misalignment (confirmed during
    # Task 3/5 review: ~2.5% of its blocks, from classes with no room row). This
    # test proves the importer actually surfaces that signal from real production
    # data, not just from a synthetic fixture.
    records = parse_room_utilization_workbook(WORKBOOK)
    suspect_count = sum(1 for r in records if r["suspect"])
    assert suspect_count > 0


def test_known_good_record_is_not_suspect():
    records = parse_room_utilization_workbook(WORKBOOK)
    matches = [
        r for r in records
        if r["room_code"] == "RM 29" and r["day"] == "MONDAY" and r["start_time"] == "09:00"
    ]
    assert matches[0]["suspect"] is False


def test_suspect_block_with_missing_course_field_is_not_dropped(tmp_path):
    # Same regression this project already found and fixed once in Task 8's
    # faculty importer: a suspect block whose course cell is blank must still
    # produce a record (with the suspect flag intact), not vanish silently.
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws["C21"] = "Monday"
    # C22 (course cell) intentionally left blank -> course_field will be None
    ws["C23"] = "BSIT 1A - 26"
    ws["C24"] = "RM 29"
    # implausible hour (start_hour < 5) trips the suspect heuristic
    ws["C25"] = "01:00 - 04:00"
    path = tmp_path / "room_util_suspect_missing_course_test.xlsx"
    wb.save(path)

    records = parse_room_utilization_workbook(str(path))
    assert len(records) == 1
    assert records[0]["suspect"] is True
    assert records[0]["course_code"] == ""
