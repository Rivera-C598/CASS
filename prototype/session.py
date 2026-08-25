"""Create and run reproducible CASS scheduling sessions."""

import argparse
from datetime import datetime
import json
from pathlib import Path
import re
import shutil
import sys
from typing import Any

from pydantic import ValidationError

from prototype.cli import run as run_allocator
from prototype.importers.faculty_importer import parse_faculty_workbook
from prototype.inputs.corrections import apply_raw_corrections, load_corrections
from prototype.inputs.course_profiles import load_course_profiles
from prototype.inputs.rooms import load_rooms
from prototype.inputs.sections import load_sections
from prototype.normalizers.build_meetings import build_meeting
from prototype.validators.conflicts import detect_conflicts


DEFAULT_ROOMS = "sample-data/operational/rooms.json"
DEFAULT_SECTIONS = "sample-data/operational/sections.json"
DEFAULT_COURSE_PROFILES = "sample-data/operational/course_profiles.json"
SELECTION_KEYS = {"instructors", "sections", "rooms"}
DEFAULT_SCHEDULING_POLICY = {
    "flexible_time": False,
    "slot_minutes": 30,
    "minimum_meeting_minutes": 60,
    "owner_minimum_meeting_minutes": 120,
    "minimum_weekly_meetings_per_offering": 1,
}


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _timestamp(now: datetime | None = None) -> str:
    return (now or datetime.now().astimezone()).strftime("%Y-%m-%d_%H-%M-%S")


def _iso_now(now: datetime | None = None) -> str:
    return (now or datetime.now().astimezone()).isoformat(timespec="seconds")


def _slug(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9]+", "-", value.strip()).strip("-").lower()
    return cleaned or "schedule"


def _unique_directory(parent: Path, stem: str) -> Path:
    candidate = parent / stem
    suffix = 2
    while candidate.exists():
        candidate = parent / f"{stem}-{suffix}"
        suffix += 1
    return candidate


def _relative(session_dir: Path, path: Path) -> str:
    return path.relative_to(session_dir).as_posix()


def _select_applicable_corrections(
    raw_records: list[dict], corrections: list[dict], source_names: set[str]
) -> tuple[list[dict], list[dict]]:
    """Keep corrections relevant to this session while preserving stale-source checks.

    A correction tied to a supplied workbook remains active even when it matches
    zero records, allowing apply_raw_corrections to raise its deliberate count
    error. Generic corrections absent from a partial (for example day-only)
    dataset are recorded as inactive rather than making the session impossible.
    """
    active = []
    inactive = []
    for index, correction in enumerate(corrections):
        match = correction["match"]
        observed = sum(
            all(record.get(key) == value for key, value in match.items())
            for record in raw_records
        )
        named_source = match.get("source_workbook")
        if observed or (named_source and named_source in source_names):
            active.append(correction)
        else:
            inactive.append({
                "correction_index": index,
                "match": match,
                "reason": "No matching record in this session's supplied workbooks.",
            })
    return active, inactive


def _extract_session_context(
    faculty_paths: list[Path], corrections: list[dict]
) -> tuple[list[dict], list[dict], list[dict], dict]:
    raw_records = []
    for path in faculty_paths:
        raw_records.extend(parse_faculty_workbook(str(path)))

    source_names = {path.name for path in faculty_paths}
    active_corrections, inactive_corrections = _select_applicable_corrections(
        raw_records, corrections, source_names
    )
    corrected, correction_audit = apply_raw_corrections(raw_records, active_corrections)

    meetings = []
    rejected = []
    canonical_models = []
    for raw in corrected:
        meeting = build_meeting(raw)
        if meeting is None:
            rejected.append(raw)
            continue
        canonical_models.append(meeting)
        meetings.append({
            **meeting.model_dump(),
            "source": {
                "workbook": raw.get("source_workbook"),
                "sheet": raw.get("source_sheet"),
                "cell": raw.get("source_cell"),
            },
            "original_room_field": raw.get("room_field"),
        })

    validation = detect_conflicts(canonical_models, include_room_conflicts=False)
    context = {
        "instructors": sorted({meeting.instructor for meeting in canonical_models}, key=str.casefold),
        "sections": sorted({meeting.section for meeting in canonical_models}, key=str.casefold),
        "courses": sorted({meeting.course_code for meeting in canonical_models}, key=str.casefold),
        "validation_findings": [finding.model_dump() for finding in validation.findings],
        "active_corrections": active_corrections,
        "inactive_corrections": inactive_corrections,
        "correction_audit": correction_audit,
    }
    return meetings, rejected, corrected, context


def create_session(
    faculty_xlsx_paths: list[str | Path],
    sessions_dir: str | Path = "sessions",
    name: str | None = None,
    rooms_path: str | Path = DEFAULT_ROOMS,
    sections_path: str | Path = DEFAULT_SECTIONS,
    course_profiles_path: str | Path = DEFAULT_COURSE_PROFILES,
    corrections_path: str | Path | None = None,
    now: datetime | None = None,
) -> Path:
    if not faculty_xlsx_paths:
        raise ValueError("At least one --faculty-xlsx workbook is required")

    source_paths = [Path(path).resolve() for path in faculty_xlsx_paths]
    missing_sources = [str(path) for path in source_paths if not path.is_file()]
    if missing_sources:
        raise FileNotFoundError(f"Faculty workbook(s) not found: {missing_sources}")
    source_names = [path.name for path in source_paths]
    if len(source_names) != len(set(source_names)):
        raise ValueError("Faculty workbooks must have unique filenames within a session")

    rooms = load_rooms(str(rooms_path))
    sections = load_sections(str(sections_path))
    profiles = load_course_profiles(str(course_profiles_path))
    corrections = load_corrections(str(corrections_path)) if corrections_path else []

    sessions_root = Path(sessions_dir)
    session_stem = _timestamp(now)
    if name:
        session_stem += f"_{_slug(name)}"
    session_dir = _unique_directory(sessions_root, session_stem)
    input_dir = session_dir / "input"
    extracted_dir = session_dir / "extracted"
    config_dir = session_dir / "config"
    reports_dir = session_dir / "reports"
    output_dir = session_dir / "output"
    for directory in (input_dir, extracted_dir, config_dir, reports_dir, output_dir):
        directory.mkdir(parents=True, exist_ok=False)

    copied_faculty_paths = []
    for source in source_paths:
        destination = input_dir / source.name
        shutil.copy2(source, destination)
        copied_faculty_paths.append(destination)

    meetings, rejected, _, context = _extract_session_context(copied_faculty_paths, corrections)

    _write_json(extracted_dir / "meetings.json", meetings)
    _write_json(extracted_dir / "instructors.list.json", context["instructors"])
    _write_json(extracted_dir / "sections.list.json", context["sections"])
    _write_json(extracted_dir / "courses.list.json", context["courses"])
    _write_json(extracted_dir / "rejected_records.json", rejected)
    _write_json(extracted_dir / "corrections.applied.json", context["correction_audit"])
    _write_json(extracted_dir / "corrections.inactive.json", context["inactive_corrections"])

    _write_json(config_dir / "rooms.catalog.json", [room.model_dump() for room in rooms])
    _write_json(config_dir / "sections.catalog.json", [section.model_dump() for section in sections.values()])
    _write_json(
        config_dir / "course_profiles.catalog.json",
        [profile.model_dump() for profile in profiles.values()],
    )
    _write_json(config_dir / "corrections.json", context["active_corrections"])
    _write_json(config_dir / "selection.json", {"instructors": [], "sections": [], "rooms": []})
    _write_json(config_dir / "scheduling_policy.json", DEFAULT_SCHEDULING_POLICY)

    missing_sections = sorted(set(context["sections"]) - set(sections), key=str.casefold)
    missing_profiles = sorted(set(context["courses"]) - set(profiles), key=str.casefold)
    extraction_report = {
        "raw_records": len(meetings) + len(rejected),
        "canonical_meetings": len(meetings),
        "rejected_records": len(rejected),
        "instructors": len(context["instructors"]),
        "sections": len(context["sections"]),
        "courses": len(context["courses"]),
        "available_rooms": len(rooms),
        "missing_section_catalog_entries": missing_sections,
        "missing_course_profile_entries": missing_profiles,
        "validation_findings": context["validation_findings"],
        "notes": [
            "Empty selection lists mean all instructors, all sections, and all catalog rooms.",
            "Missing section entries use the allocator's safe default headcount of 40.",
            "Missing course profiles use no special room requirement.",
        ],
    }
    _write_json(reports_dir / "extraction_report.json", extraction_report)

    manifest = {
        "session_id": session_dir.name,
        "status": "CREATED",
        "created_at": _iso_now(now),
        "faculty_workbooks": [_relative(session_dir, path) for path in copied_faculty_paths],
        "selection": "config/selection.json",
        "scheduling_policy": "config/scheduling_policy.json",
        "catalogs": {
            "rooms": "config/rooms.catalog.json",
            "sections": "config/sections.catalog.json",
            "course_profiles": "config/course_profiles.catalog.json",
            "corrections": "config/corrections.json",
        },
        "extracted": {
            "meetings": "extracted/meetings.json",
            "instructors": "extracted/instructors.list.json",
            "sections": "extracted/sections.list.json",
            "courses": "extracted/courses.list.json",
        },
        "extraction_report": "reports/extraction_report.json",
        "runs": [],
    }
    _write_json(session_dir / "session.json", manifest)
    return session_dir


def _load_selection(path: Path) -> dict[str, list[str]]:
    selection = _read_json(path)
    if not isinstance(selection, dict):
        raise ValueError(f"{path}: selection must be a JSON object")
    unknown_keys = set(selection) - SELECTION_KEYS
    if unknown_keys:
        raise ValueError(f"{path}: unknown selection key(s): {sorted(unknown_keys)}")
    resolved = {}
    for key in sorted(SELECTION_KEYS):
        values = selection.get(key, [])
        if not isinstance(values, list) or any(not isinstance(value, str) or not value.strip() for value in values):
            raise ValueError(f"{path}: {key!r} must be a list of non-empty strings")
        if len(values) != len(set(values)):
            raise ValueError(f"{path}: {key!r} contains duplicate values")
        resolved[key] = values
    return resolved


def _reject_unknown_selections(
    selection_path: Path,
    selection: dict[str, list[str]],
    instructor_names: list[str],
    section_codes: list[str],
    room_codes: list[str],
) -> None:
    known_by_key = {
        "instructors": set(instructor_names),
        "sections": set(section_codes),
        "rooms": set(room_codes),
    }
    for key, known in known_by_key.items():
        unknown = sorted(set(selection[key]) - known, key=str.casefold)
        if unknown:
            source_hint = {
                "instructors": "extracted/instructors.list.json",
                "sections": "extracted/sections.list.json",
                "rooms": "config/rooms.catalog.json",
            }[key]
            raise ValueError(
                f"{selection_path}: unknown {key}: {unknown}. Copy exact values from {source_hint}."
            )


def run_session(
    session_path: str | Path,
    time_limit_seconds: float = 120,
    now: datetime | None = None,
    show_progress: bool = False,
) -> Path:
    session_dir = Path(session_path).resolve()
    manifest_path = session_dir / "session.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Not a CASS session (missing session.json): {session_dir}")
    manifest = _read_json(manifest_path)

    selection_path = session_dir / manifest["selection"]
    selection = _load_selection(selection_path)
    policy_path = session_dir / manifest.get("scheduling_policy", "config/scheduling_policy.json")
    if not policy_path.exists():
        _write_json(policy_path, DEFAULT_SCHEDULING_POLICY)
    instructors = _read_json(session_dir / manifest["extracted"]["instructors"])
    sections_in_source = _read_json(session_dir / manifest["extracted"]["sections"])
    room_catalog_path = session_dir / manifest["catalogs"]["rooms"]
    room_catalog = load_rooms(str(room_catalog_path))
    _reject_unknown_selections(
        selection_path,
        selection,
        instructors,
        sections_in_source,
        [room.room_code for room in room_catalog],
    )

    extracted_meetings = _read_json(session_dir / manifest["extracted"]["meetings"])
    selected_meetings = [
        meeting for meeting in extracted_meetings
        if (not selection["instructors"] or meeting["instructor"] in selection["instructors"])
        and (not selection["sections"] or meeting["section"] in selection["sections"])
    ]
    if not selected_meetings:
        raise ValueError(
            f"{selection_path}: instructor/section selection matches zero meetings; "
            "copy exact values from the extracted lists"
        )

    run_id = _timestamp(now)
    reports_dir = session_dir / "reports"
    output_dir = session_dir / "output"
    output_path = output_dir / f"CASS_SCHEDULE_{run_id}.xlsx"
    suffix = 2
    while output_path.exists():
        output_path = output_dir / f"CASS_SCHEDULE_{run_id}-{suffix}.xlsx"
        suffix += 1

    selected_room_codes = set(selection["rooms"])
    if selected_room_codes:
        physical_instructors = {
            meeting["instructor"]
            for meeting in selected_meetings
            if meeting["modality"] in {"F2F", "HYBRID"}
        }
        owned_codes_by_instructor: dict[str, set[str]] = {}
        for room in room_catalog:
            if room.owner_instructor:
                owned_codes_by_instructor.setdefault(room.owner_instructor, set()).add(room.room_code)
        excluded_owner_rooms = {
            instructor: sorted(room_codes, key=str.casefold)
            for instructor, room_codes in owned_codes_by_instructor.items()
            if instructor in physical_instructors and not (room_codes & selected_room_codes)
        }
        if excluded_owner_rooms:
            raise ValueError(
                f"{selection_path}: room selection excludes every owned room for selected "
                f"physical instructor(s): {excluded_owner_rooms}. Include at least one of "
                "each instructor's owned rooms or remove that instructor from the selection."
            )
    selected_rooms = [
        room for room in room_catalog
        if not selected_room_codes or room.room_code in selected_room_codes
    ]
    resolved_filter_path = reports_dir / f"{output_path.stem}.filter.json"
    resolved_rooms_path = reports_dir / f"{output_path.stem}.rooms.json"
    selection_snapshot_path = reports_dir / f"{output_path.stem}.selection.json"
    policy_snapshot_path = reports_dir / f"{output_path.stem}.policy.json"
    _write_json(resolved_filter_path, {
        "instructors": selection["instructors"],
        "sections": selection["sections"],
    })
    _write_json(resolved_rooms_path, [room.model_dump() for room in selected_rooms])
    _write_json(selection_snapshot_path, selection)
    _write_json(policy_snapshot_path, _read_json(policy_path))

    faculty_paths = [str(session_dir / path) for path in manifest["faculty_workbooks"]]
    meetings, report, solver_result = run_allocator(
        faculty_xlsx_paths=faculty_paths,
        rooms_path=str(resolved_rooms_path),
        sections_path=str(session_dir / manifest["catalogs"]["sections"]),
        course_profiles_path=str(session_dir / manifest["catalogs"]["course_profiles"]),
        filter_path=str(resolved_filter_path),
        corrections_path=str(session_dir / manifest["catalogs"]["corrections"]),
        output_path=str(output_path),
        time_limit_seconds=time_limit_seconds,
        validate_source_rooms=False,
        scheduling_policy_path=str(policy_snapshot_path),
        show_progress=show_progress,
    )

    physical_indices = {
        index for index, meeting in enumerate(meetings)
        if meeting.modality in {"F2F", "HYBRID"}
    }
    assigned = sum(
        assignment.meeting_index in physical_indices and assignment.room_code is not None
        for assignment in solver_result.assignments
    )
    dropped_repeats = sum(assignment.dropped_repeat for assignment in solver_result.assignments)
    unsatisfied = len(physical_indices) - assigned - dropped_repeats
    run_report = {
        "run_id": output_path.stem,
        "created_at": _iso_now(now),
        "output": _relative(session_dir, output_path),
        "selection_snapshot": _relative(session_dir, selection_snapshot_path),
        "scheduling_policy_snapshot": _relative(session_dir, policy_snapshot_path),
        "resolved_room_snapshot": _relative(session_dir, resolved_rooms_path),
        "meetings_processed": len(meetings),
        "physical_meetings": len(physical_indices),
        "assigned": assigned,
        "unsatisfied": unsatisfied,
        "dropped_covered_repetitions": dropped_repeats,
        "physical_offerings": solver_result.physical_offerings,
        "covered_offerings": solver_result.covered_offerings,
        "uncovered_offerings": solver_result.uncovered_offerings,
        "adjustments": solver_result.adjustments,
        "solver_status": solver_result.status,
        "optimal": solver_result.is_optimal,
        "solver_runtime_seconds": solver_result.wall_time_seconds,
        "validation_has_errors": report.has_errors,
        "validation_findings": [finding.model_dump() for finding in report.findings],
    }
    run_report_path = reports_dir / f"{output_path.stem}.report.json"
    _write_json(run_report_path, run_report)

    manifest.setdefault("runs", []).append(_relative(session_dir, run_report_path))
    manifest["status"] = "COMPLETED_WITH_ERRORS" if report.has_errors else "COMPLETED"
    manifest["latest_output"] = _relative(session_dir, output_path)
    _write_json(manifest_path, manifest)
    return output_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Create and run reproducible CASS sessions.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    create_parser = subparsers.add_parser("create", help="Create and extract a new session.")
    create_parser.add_argument("--faculty-xlsx", nargs="+", required=True)
    create_parser.add_argument("--sessions-dir", default="sessions")
    create_parser.add_argument("--name", default=None)
    create_parser.add_argument("--rooms", default=DEFAULT_ROOMS)
    create_parser.add_argument("--sections", default=DEFAULT_SECTIONS)
    create_parser.add_argument("--course-profiles", default=DEFAULT_COURSE_PROFILES)
    create_parser.add_argument("--corrections", default=None)

    run_parser = subparsers.add_parser("run", help="Run an existing session.")
    run_parser.add_argument("session")
    run_parser.add_argument("--time-limit-seconds", type=float, default=120)

    args = parser.parse_args()
    try:
        if args.command == "create":
            session_dir = create_session(
                args.faculty_xlsx,
                sessions_dir=args.sessions_dir,
                name=args.name,
                rooms_path=args.rooms,
                sections_path=args.sections,
                course_profiles_path=args.course_profiles,
                corrections_path=args.corrections,
            )
            print(f"Created CASS session: {session_dir}")
            print(f"Edit selections: {session_dir / 'config' / 'selection.json'}")
            print(f"Scheduling policy: {session_dir / 'config' / 'scheduling_policy.json'}")
            print(f"Instructor list: {session_dir / 'extracted' / 'instructors.list.json'}")
        else:
            output_path = run_session(
                args.session,
                time_limit_seconds=args.time_limit_seconds,
                show_progress=True,
            )
            print(f"Wrote session schedule: {output_path}")
    except (ValueError, ValidationError, FileNotFoundError, json.JSONDecodeError) as error:
        print(f"Error: {error}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
