import json
from pathlib import Path

import openpyxl

from prototype.demo import _add_faculty_sheet
from prototype.extract_review_data import (
    DAY_FILENAME,
    NIGHT_FILENAME,
    UTILIZATION_FILENAME,
    extract_review_package,
)


def _write_faculty(path: Path, instructor: str, course: str, section: str, room: str):
    workbook = openpyxl.Workbook()
    workbook.remove(workbook.active)
    _add_faculty_sheet(workbook, instructor, [
        {"course_code": course, "section": section, "day": "MONDAY",
         "start": "09:00", "end": "10:00", "room": room},
    ])
    workbook.save(path)


def _write_utilization(path: Path):
    workbook = openpyxl.Workbook()
    worksheet = workbook.active
    worksheet.title = "RM 29"
    worksheet["C21"] = "Monday"
    worksheet["C22"] = "-PROG101"
    worksheet["C23"] = "BSIT 1A - 26"
    worksheet["C24"] = "Instructor Alpha"
    worksheet["C25"] = "09:00 - 10:00"
    workbook.save(path)


def test_extract_review_package_preserves_unknown_capacity_and_provenance(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    _write_faculty(data_dir / DAY_FILENAME, "Instructor Alpha", "PROG101", "BSIT 1A - 26", "Rm. 29")
    _write_faculty(data_dir / NIGHT_FILENAME, "Instructor Beta", "THEORY401", "BSIT 4A - 26", "TBA COT 9")
    _write_utilization(data_dir / UTILIZATION_FILENAME)

    output_dir = tmp_path / "out"
    manifest = extract_review_package(data_dir, output_dir)
    assert manifest["counts"]["canonical_meetings"] == 2

    rooms = json.loads((output_dir / "rooms.review.json").read_text(encoding="utf-8"))
    rm29 = next(room for room in rooms if room["normalized_key"] == "RM29")
    assert rm29["room_code"] == "RM 29"
    assert rm29["capacity"] is None
    assert {alias["value"] for alias in rm29["aliases"]} == {"RM 29", "Rm. 29"}
    tba = next(room for room in rooms if room["normalized_key"] == "TBACOT9")
    assert tba["review_status"] == "EXCLUDE_PLACEHOLDER"

    meetings = json.loads((output_dir / "meetings.normalized.json").read_text(encoding="utf-8"))
    assert meetings[0]["source"]["workbook"] == DAY_FILENAME
    assert meetings[0]["source"]["sheet"] == "Instructor Alpha"
    assert meetings[0]["source"]["cell"]

    sections = json.loads((output_dir / "sections.review.json").read_text(encoding="utf-8"))
    assert sections[0]["headcount"] is None
    sections_draft = json.loads((output_dir / "sections.draft.json").read_text(encoding="utf-8"))
    assert sections_draft[0]["headcount"] is None
    rooms_draft = json.loads((output_dir / "rooms.draft.json").read_text(encoding="utf-8"))
    assert all(room["capacity"] is None for room in rooms_draft)
    assert (output_dir / "course_profiles.draft.json").exists()
    assert (output_dir / "review_questions.json").exists()
    instructors = json.loads((output_dir / "instructors.list.json").read_text(encoding="utf-8"))
    assert instructors == ["Instructor Alpha", "Instructor Beta"]
