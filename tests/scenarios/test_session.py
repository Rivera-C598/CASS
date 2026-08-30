import json
from datetime import datetime, timezone

import openpyxl

from prototype.demo import create_demo_workspace
from prototype.session import (
    _derive_historical_room_preferences,
    create_session,
    run_session,
)


def _create_session_from_demo(tmp_path):
    demo_dir = tmp_path / "demo"
    create_demo_workspace(demo_dir)
    inputs = demo_dir / "inputs"
    return create_session(
        [inputs / "DEMO_FACULTY_SCHEDULE.xlsx"],
        sessions_dir=tmp_path / "sessions",
        name="selected instructors",
        rooms_path=inputs / "rooms.json",
        sections_path=inputs / "sections.json",
        course_profiles_path=inputs / "course_profiles.json",
        now=datetime(2026, 8, 25, 14, 30, tzinfo=timezone.utc),
    )


def test_historical_preferences_require_exact_trustworthy_slot_match():
    meetings = [{
        "instructor": "Instructor Alpha",
        "course_code": "PROG 101",
        "section": "BSIT 1A",
        "day": "MONDAY",
        "start_time": "07:00",
        "end_time": "10:00",
        "modality": "F2F",
    }]
    utilization = [
        {
            "room_code": "R1", "course_code": "PROG101", "section": "BSIT-1A",
            "day": "MONDAY", "start_time": "07:00", "end_time": "10:00",
            "suspect": False,
        },
        {
            "room_code": "R2", "course_code": "PROG101", "section": "BSIT-1A",
            "day": "MONDAY", "start_time": "07:00", "end_time": "10:00",
            "suspect": True,
        },
    ]

    preferences, summary = _derive_historical_room_preferences(
        meetings, utilization, {"R1", "R2"},
    )

    assert preferences == [{
        "instructor": "Instructor Alpha",
        "course_code": "PROG 101",
        "section": "BSIT 1A",
        "preferred_room_codes": ["R1"],
    }]
    assert summary["matched_rows"] == 1


def test_session_create_extracts_context_and_run_uses_simple_room_codes(tmp_path):
    session_dir = _create_session_from_demo(tmp_path)
    assert session_dir.name == "2026-08-25_14-30-00_selected-instructors"

    instructors = json.loads(
        (session_dir / "extracted" / "instructors.list.json").read_text(encoding="utf-8")
    )
    assert instructors == ["Instructor Alpha", "Instructor Beta"]

    selection_path = session_dir / "config" / "selection.json"
    selection_path.write_text(json.dumps({
        "instructors": ["Instructor Alpha"],
        "sections": [],
        "rooms": ["COMLAB 1"],
    }), encoding="utf-8")

    output_path = run_session(
        session_dir,
        time_limit_seconds=30,
        now=datetime(2026, 8, 25, 14, 35, tzinfo=timezone.utc),
    )
    assert output_path.name == "CASS_SCHEDULE_2026-08-25_14-35-00.xlsx"
    workbook = openpyxl.load_workbook(output_path, data_only=True)
    summary = [cell.value for cell in workbook["SUMMARY"]["A"] if cell.value]
    assert "Meetings processed: 3" in summary
    assert "Assigned: 2" in summary
    assert "Unsatisfied: 0" in summary
    assert "ROOM - COMLAB 1" in workbook.sheetnames
    assert "INSTR - Instructor Beta" not in workbook.sheetnames

    manifest = json.loads((session_dir / "session.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "COMPLETED"
    assert manifest["latest_output"] == "output/CASS_SCHEDULE_2026-08-25_14-35-00.xlsx"
    assert len(manifest["runs"]) == 1


def test_session_run_rejects_unknown_instructor_instead_of_silent_empty_output(tmp_path):
    session_dir = _create_session_from_demo(tmp_path)
    (session_dir / "config" / "selection.json").write_text(json.dumps({
        "instructors": ["Instructor Typo"],
        "sections": [],
        "rooms": [],
    }), encoding="utf-8")

    try:
        run_session(session_dir, time_limit_seconds=5)
    except ValueError as error:
        assert "unknown instructors" in str(error)
        assert "instructors.list.json" in str(error)
    else:
        raise AssertionError("Unknown instructor should fail before allocation")


def test_session_rejects_selection_that_excludes_instructors_owned_room(tmp_path):
    session_dir = _create_session_from_demo(tmp_path)
    room_catalog_path = session_dir / "config" / "rooms.catalog.json"
    rooms = json.loads(room_catalog_path.read_text(encoding="utf-8"))
    for room in rooms:
        if room["room_code"] == "COMLAB 1":
            room["owner_instructor"] = "Instructor Alpha"
    room_catalog_path.write_text(json.dumps(rooms), encoding="utf-8")
    (session_dir / "config" / "selection.json").write_text(json.dumps({
        "instructors": ["Instructor Alpha"],
        "sections": [],
        "rooms": ["RM 101"],
    }), encoding="utf-8")

    try:
        run_session(session_dir, time_limit_seconds=5)
    except ValueError as error:
        assert "excludes every owned room" in str(error)
        assert "COMLAB 1" in str(error)
    else:
        raise AssertionError("Owned room exclusion should fail before allocation")


def test_session_flexible_policy_exports_coverage_and_adjustments(tmp_path):
    session_dir = _create_session_from_demo(tmp_path)
    policy_path = session_dir / "config" / "scheduling_policy.json"
    policy = json.loads(policy_path.read_text(encoding="utf-8"))
    policy["flexible_time"] = True
    policy_path.write_text(json.dumps(policy), encoding="utf-8")

    output_path = run_session(
        session_dir,
        time_limit_seconds=30,
        now=datetime(2026, 8, 25, 15, 0, tzinfo=timezone.utc),
    )
    workbook = openpyxl.load_workbook(output_path, data_only=True)
    summary = [cell.value for cell in workbook["SUMMARY"]["A"] if cell.value]
    assert "ADJUSTMENTS" in workbook.sheetnames
    assert any(str(value).startswith("Physical offerings:") for value in summary)
    report = json.loads(
        (session_dir / "reports" / f"{output_path.stem}.report.json").read_text(encoding="utf-8")
    )
    assert report["physical_offerings"] is not None
    assert isinstance(report["adjustments"], list)


def test_session_rejects_unknown_instructor_room_preference(tmp_path):
    session_dir = _create_session_from_demo(tmp_path)
    policy_path = session_dir / "config" / "scheduling_policy.json"
    policy = json.loads(policy_path.read_text(encoding="utf-8"))
    policy["flexible_time"] = True
    policy["instructor_room_preferences"] = {"Instructor Alpha": "TYPO ROOM"}
    policy_path.write_text(json.dumps(policy), encoding="utf-8")

    try:
        run_session(session_dir, time_limit_seconds=5)
    except ValueError as error:
        assert "unknown or unselected instructor_room_preferences room" in str(error)
        assert "TYPO ROOM" in str(error)
    else:
        raise AssertionError("Unknown preferred room should fail before allocation")


def test_two_stage_run_locks_first_schedule_and_keeps_other_offerings(tmp_path):
    session_dir = _create_session_from_demo(tmp_path)
    policy_path = session_dir / "config" / "scheduling_policy.json"
    policy = json.loads(policy_path.read_text(encoding="utf-8"))
    policy["flexible_time"] = True
    policy_path.write_text(json.dumps(policy), encoding="utf-8")

    selection_path = session_dir / "config" / "selection.json"
    selection_path.write_text(json.dumps({
        "instructors": ["Instructor Alpha"],
        "sections": [],
        "rooms": ["COMLAB 1"],
        "offerings": [{
            "instructor": "Instructor Alpha",
            "course_code": "PROG101",
            "section": "BSIT 1A - 26",
        }],
    }), encoding="utf-8")
    first_output = run_session(
        session_dir, time_limit_seconds=30,
        now=datetime(2026, 8, 25, 16, 0, tzinfo=timezone.utc),
    )
    first_report = session_dir / "reports" / f"{first_output.stem}.report.json"

    selection_path.write_text(json.dumps({
        "instructors": ["Instructor Alpha"],
        "sections": [],
        "rooms": ["RM 101"],
        "offerings": [],
    }), encoding="utf-8")
    second_output = run_session(
        session_dir, time_limit_seconds=30,
        now=datetime(2026, 8, 25, 16, 5, tzinfo=timezone.utc),
        locked_report_path=first_report,
    )

    workbook = openpyxl.load_workbook(second_output, data_only=True)
    assert "ROOM - COMLAB 1" in workbook.sheetnames
    assert "ROOM - RM 101" in workbook.sheetnames
    adjustment_outcomes = [
        cell.value for cell in workbook["ADJUSTMENTS"]["H"] if cell.value
    ]
    assert "LOCKED" in adjustment_outcomes
    report = json.loads(
        (session_dir / "reports" / f"{second_output.stem}.report.json").read_text(
            encoding="utf-8"
        )
    )
    assert report["locked_assignments"] == 1
    assert report["unsatisfied"] == 0
