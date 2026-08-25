import json
import openpyxl
import pytest

from prototype.cli import run


def _build_test_workbook(path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Test Instructor"
    ws["D15"] = "Test Instructor"
    ws["B21"] = "TIME"
    for col, day in zip("CDEFGHI", ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]):
        ws[f"{col}21"] = day

    # Monday: needs a COMLAB, first-year section
    ws["C22"] = "-PROG101"
    ws["C23"] = "BSIT 1A - 26"
    ws["C24"] = "COMLAB 1"
    ws["C25"] = "09:00 - 12:00"

    # Tuesday: general classroom, fourth-year section
    ws["D22"] = "-THEORY401"
    ws["D23"] = "BSIT 4A - 26"
    ws["D24"] = "RM 29"
    ws["D25"] = "09:00 - 12:00"

    # Friday: should be forced ONLINE regardless of what the sheet says
    ws["G22"] = "-AP6"
    ws["G23"] = "BSIT 3A - 26"
    ws["G24"] = "RM 29"
    ws["G25"] = "13:00 - 16:00"

    wb.save(path)


def test_end_to_end_pipeline(tmp_path):
    workbook_path = tmp_path / "faculty.xlsx"
    _build_test_workbook(workbook_path)

    rooms_path = tmp_path / "rooms.json"
    rooms_path.write_text(json.dumps([
        {"room_code": "COMLAB 1", "building": "TEST", "capacity": 40,
         "room_type": "COMPUTER_LAB", "resources": {"computers": 40}},
        {"room_code": "RM 29", "building": "TEST", "capacity": 45, "room_type": "CLASSROOM"},
    ]))

    sections_path = tmp_path / "sections.json"
    sections_path.write_text(json.dumps([
        {"section_code": "BSIT 1A - 26", "headcount": 35},
        {"section_code": "BSIT 4A - 26", "headcount": 35},
        {"section_code": "BSIT 3A - 26", "headcount": 35},
    ]))

    course_profiles_path = tmp_path / "course_profiles.json"
    course_profiles_path.write_text(json.dumps([
        {"course_code": "PROG101", "comlab_requirement": "STRONGLY_PREFERRED"},
    ]))

    output_path = tmp_path / "CASS_FINAL_SCHEDULE.xlsx"

    meetings, report, assignments = run(
        faculty_xlsx_paths=[str(workbook_path)],
        rooms_path=str(rooms_path),
        sections_path=str(sections_path),
        course_profiles_path=str(course_profiles_path),
        filter_path=None,
        output_path=str(output_path),
    )

    assert output_path.exists()
    wb = openpyxl.load_workbook(str(output_path))
    assert "ROOM - COMLAB 1" in wb.sheetnames
    assert "ROOM - RM 29" in wb.sheetnames
    assert "SUMMARY" in wb.sheetnames
    summary_values = [cell.value for cell in wb["SUMMARY"]["A"] if cell.value]
    assert "Solver status: OPTIMAL" in summary_values
    assert "Optimal: YES" in summary_values
    assert "COMLAB theoretical capacity: 4320 min" in summary_values
    assert "COMLAB scheduled occupancy: 180 min" in summary_values
    assert "COMLAB unserved demand: 0 min" in summary_values

    # the Friday meeting must not appear on any ROOM sheet (forced ONLINE)
    friday_assignment = next(a for a in assignments if a.meeting_index == 2)
    assert friday_assignment.room_code is None

    # run() must return meetings too -- a caller other than main() needs it to
    # resolve an Assignment.meeting_index back to an instructor/course/section
    # without re-running the pipeline (found in code review).
    assert meetings[friday_assignment.meeting_index].course_code == "AP6"
    assert assignments.is_optimal is True


def test_run_rejects_non_positive_time_limit(tmp_path):
    with pytest.raises(ValueError, match="greater than zero"):
        run([], "rooms.json", "sections.json", "profiles.json", None,
            str(tmp_path / "out.xlsx"), time_limit_seconds=0)


def test_run_creates_missing_output_directory(tmp_path):
    workbook_path = tmp_path / "faculty.xlsx"
    _build_test_workbook(workbook_path)
    rooms_path = tmp_path / "rooms.json"
    rooms_path.write_text(json.dumps([]))
    sections_path = tmp_path / "sections.json"
    sections_path.write_text(json.dumps([]))
    course_profiles_path = tmp_path / "course_profiles.json"
    course_profiles_path.write_text(json.dumps([]))

    output_path = tmp_path / "nested" / "does" / "not" / "exist" / "out.xlsx"
    run(
        faculty_xlsx_paths=[str(workbook_path)],
        rooms_path=str(rooms_path),
        sections_path=str(sections_path),
        course_profiles_path=str(course_profiles_path),
        filter_path=None,
        output_path=str(output_path),
    )
    assert output_path.exists()


def test_run_raises_clear_error_for_malformed_rooms_json(tmp_path):
    workbook_path = tmp_path / "faculty.xlsx"
    _build_test_workbook(workbook_path)
    rooms_path = tmp_path / "rooms.json"
    # missing required "capacity" field
    rooms_path.write_text(json.dumps([{"room_code": "RM 29", "building": "TEST", "room_type": "CLASSROOM"}]))
    sections_path = tmp_path / "sections.json"
    sections_path.write_text(json.dumps([]))
    course_profiles_path = tmp_path / "course_profiles.json"
    course_profiles_path.write_text(json.dumps([]))

    with pytest.raises(Exception):  # pydantic ValidationError -- caught and re-raised cleanly by main(), not run()
        run(
            faculty_xlsx_paths=[str(workbook_path)],
            rooms_path=str(rooms_path),
            sections_path=str(sections_path),
            course_profiles_path=str(course_profiles_path),
            filter_path=None,
            output_path=str(tmp_path / "out.xlsx"),
        )


def test_main_reports_malformed_input_cleanly_not_as_traceback(tmp_path, monkeypatch, capsys):
    workbook_path = tmp_path / "faculty.xlsx"
    _build_test_workbook(workbook_path)
    rooms_path = tmp_path / "rooms.json"
    rooms_path.write_text(json.dumps([{"room_code": "RM 29", "building": "TEST", "room_type": "CLASSROOM"}]))
    sections_path = tmp_path / "sections.json"
    sections_path.write_text(json.dumps([]))
    course_profiles_path = tmp_path / "course_profiles.json"
    course_profiles_path.write_text(json.dumps([]))

    import sys as _sys
    from prototype.cli import main

    monkeypatch.setattr(_sys, "argv", [
        "cli.py",
        "--faculty-xlsx", str(workbook_path),
        "--rooms", str(rooms_path),
        "--sections", str(sections_path),
        "--course-profiles", str(course_profiles_path),
        "--output", str(tmp_path / "out.xlsx"),
    ])

    with pytest.raises(SystemExit) as exc_info:
        main()
    assert exc_info.value.code == 1
    captured = capsys.readouterr()
    assert "Error:" in captured.err
    assert "Traceback" not in captured.err
