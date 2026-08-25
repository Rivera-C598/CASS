# tests/importers/test_faculty_importer.py
from pathlib import Path

import pytest

from prototype.importers.faculty_importer import parse_faculty_workbook

DATA_DIR = Path(__file__).parent.parent.parent / "CASS-context-xlsx-data"
DAY_WORKBOOK = DATA_DIR / "COT DAY FACULTY SCHEDULE.xlsx"
NIGHT_WORKBOOK = DATA_DIR / "COT NIGHT FACULTY SCHEDULE.xlsx"
pytestmark = pytest.mark.skipif(
    not DAY_WORKBOOK.exists() or not NIGHT_WORKBOOK.exists(),
    reason="private real-workbook fixtures are not present",
)


def test_day_workbook_parses_without_error():
    records = parse_faculty_workbook(str(DATA_DIR / "COT DAY FACULTY SCHEDULE.xlsx"))
    assert len(records) > 0


def test_day_workbook_contains_known_record():
    records = parse_faculty_workbook(str(DATA_DIR / "COT DAY FACULTY SCHEDULE.xlsx"))
    matches = [
        r for r in records
        if r["instructor"] == "Alfoja, Kevin"
        and r["day"] == "MONDAY"
        and r["start_time"] == "07:00"
    ]
    assert len(matches) == 1
    assert matches[0]["course_code"] == "PATHFit 2"
    assert matches[0]["section"] == "BIT COMP - 2C 26"
    assert matches[0]["room_field"] == "Kadasig Gym 4"
    assert matches[0]["source_workbook"] == "COT DAY FACULTY SCHEDULE.xlsx"
    assert matches[0]["source_sheet"] == "Alfoja, Kevin"
    assert matches[0]["source_cell"]


def test_night_workbook_parses_without_error():
    records = parse_faculty_workbook(str(DATA_DIR / "COT NIGHT FACULTY SCHEDULE.xlsx"))
    assert len(records) > 0


def test_night_workbook_contains_known_irregular_block():
    records = parse_faculty_workbook(str(DATA_DIR / "COT NIGHT FACULTY SCHEDULE.xlsx"))
    matches = [
        r for r in records
        if r["instructor"] == "Alfoja, Kevin"
        and r["day"] == "SATURDAY"
        and r["start_time"] == "17:30"
    ]
    assert len(matches) == 1
    assert matches[0]["section"] == "BIT COMP - 1C N 26"
    assert matches[0]["room_field"] == "Kadasig Gym 1"


def test_known_record_is_not_suspect():
    records = parse_faculty_workbook(str(DATA_DIR / "COT DAY FACULTY SCHEDULE.xlsx"))
    matches = [
        r for r in records
        if r["instructor"] == "Alfoja, Kevin" and r["day"] == "MONDAY" and r["start_time"] == "07:00"
    ]
    assert matches[0]["suspect"] is False


def test_record_carries_suspect_flag_from_scanner(tmp_path):
    # Unit-level proof that the importer copies block.suspect through, using a
    # synthetic workbook reproducing the real variable-block-height misalignment
    # (see block_scanner.py's suspect logic, Task 3/5) rather than relying on
    # locating a suspect real record by hand.
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws["D15"] = "Test Instructor"
    ws["C21"] = "Monday"
    # implausible hour (25:00 is unparseable as a real class time -- use an
    # out-of-range but regex-valid hour instead, e.g. "01:00", to trip the
    # suspect heuristic's hour-range check)
    ws["C22"] = "-SOMECOURSE"
    ws["C23"] = "BSIT 1A - 26"
    ws["C24"] = "RM 29"
    ws["C25"] = "01:00 - 04:00"
    path = tmp_path / "suspect_test.xlsx"
    wb.save(path)

    records = parse_faculty_workbook(str(path))
    assert len(records) == 1
    assert records[0]["suspect"] is True


def test_suspect_block_with_missing_course_field_is_not_dropped(tmp_path):
    # A suspect block whose course cell (r-3) is blank must still produce a
    # record -- the "flag anomalies, never silently discard" principle means
    # a suspect block has to reach build_meetings' rejected list, not vanish
    # because course_field happened to be None (see block_scanner.py docstring).
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws["D15"] = "Test Instructor"
    ws["C21"] = "Monday"
    # C22 (course cell) intentionally left blank -> course_field will be None
    ws["C23"] = "BSIT 1A - 26"
    ws["C24"] = "RM 29"
    # implausible hour (start_hour < 5) trips the suspect heuristic
    ws["C25"] = "01:00 - 04:00"
    path = tmp_path / "suspect_missing_course_test.xlsx"
    wb.save(path)

    records = parse_faculty_workbook(str(path))
    assert len(records) == 1
    assert records[0]["suspect"] is True
    assert records[0]["course_code"] == ""
