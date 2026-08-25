import json
from datetime import datetime, timezone

import openpyxl

from prototype.demo import create_demo_workspace
from prototype.session import create_session, run_session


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
