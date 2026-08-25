import argparse
import os
import sys

from pydantic import ValidationError

from prototype.importers.faculty_importer import parse_faculty_workbook
from prototype.normalizers.build_meetings import build_meetings
from prototype.inputs.rooms import load_rooms
from prototype.inputs.sections import load_sections
from prototype.inputs.course_profiles import load_course_profiles
from prototype.inputs.filter_config import load_filter_config, apply_filter
from prototype.inputs.corrections import apply_raw_corrections, load_corrections
from prototype.validators.conflicts import detect_conflicts, detect_unknown_rooms
from prototype.solver.room_allocator import solve_room_allocation
from prototype.solver.shortfall import compute_comlab_shortfall
from prototype.exporters.xlsx_writer import write_schedule_workbook


def run(
    faculty_xlsx_paths,
    rooms_path,
    sections_path,
    course_profiles_path,
    filter_path,
    output_path,
    time_limit_seconds=120,
    corrections_path=None,
    validate_source_rooms=False,
):
    if time_limit_seconds <= 0:
        raise ValueError("time_limit_seconds must be greater than zero")

    raw_records = []
    for path in faculty_xlsx_paths:
        raw_records.extend(parse_faculty_workbook(path))

    correction_audit = []
    if corrections_path:
        raw_records, correction_audit = apply_raw_corrections(
            raw_records, load_corrections(corrections_path),
        )

    meetings, rejected = build_meetings(raw_records)
    imported_instructors = {meeting.instructor for meeting in meetings}

    rooms = load_rooms(rooms_path)
    sections = load_sections(sections_path)
    course_profiles = load_course_profiles(course_profiles_path)

    if filter_path:
        filter_config = load_filter_config(filter_path)
        meetings = apply_filter(meetings, filter_config)

    known_room_codes = {r.room_code for r in rooms}
    report = detect_conflicts(meetings, include_room_conflicts=validate_source_rooms)
    for room in rooms:
        if room.owner_instructor and room.owner_instructor not in imported_instructors:
            report.add(
                "WARNING", "ROOM_OWNER_NOT_IN_SOURCE",
                f"{room.room_code} owner {room.owner_instructor!r} does not exactly match "
                "an instructor in the imported workbooks. Ownership remains configured, "
                "but it is inactive for this run.",
            )
    if validate_source_rooms:
        report.findings.extend(detect_unknown_rooms(meetings, known_room_codes).findings)
    if correction_audit:
        report.add(
            "INFO", "SOURCE_CORRECTIONS_APPLIED",
            f"Applied {len(correction_audit)} approved record correction(s) before normalization.",
        )
    for raw in rejected:
        report.add("WARNING", "REJECTED_RECORD", f"Could not normalize record: {raw}")

    solver_result = solve_room_allocation(
        meetings, rooms, sections, course_profiles,
        time_limit_seconds=time_limit_seconds,
    )
    assignments = solver_result.assignments

    if solver_result.time_limit_reached:
        report.add(
            "WARNING", "SOLVER_TIME_LIMIT",
            "Solver returned a feasible solution but did not prove optimality before "
            f"the {time_limit_seconds:g}s time limit. Room choices may improve on a rerun "
            "or with a larger --time-limit-seconds value.",
        )
    elif not solver_result.is_optimal:
        report.add(
            "ERROR", "SOLVER_NOT_OPTIMAL",
            f"Solver ended with status {solver_result.status}; assignments are not an optimal solution.",
        )

    unsatisfied_lines = [
        f"{meetings[a.meeting_index].instructor} {meetings[a.meeting_index].course_code} "
        f"{meetings[a.meeting_index].section}: UNSATISFIED -- " + "; ".join(a.reasons)
        for a in assignments if a.room_code is None and a.reasons
    ]

    shortfall = compute_comlab_shortfall(meetings, rooms, course_profiles)
    assigned_count = sum(1 for a in assignments if a.room_code)
    unsatisfied_count = sum(
        1 for a in assignments
        if a.room_code is None and meetings[a.meeting_index].modality in {"F2F", "HYBRID"}
    )
    summary_lines = [
        f"Meetings processed: {len(meetings)}",
        f"Assigned: {assigned_count}",
        f"Unsatisfied: {unsatisfied_count}",
        f"Solver status: {solver_result.status}",
        f"Optimal: {'YES' if solver_result.is_optimal else 'NO'}",
        f"Solver runtime: {solver_result.wall_time_seconds:.3f} sec",
        f"Objective value: {solver_result.objective_value if solver_result.objective_value is not None else 'N/A'}",
        f"Best objective bound: {solver_result.best_objective_bound if solver_result.best_objective_bound is not None else 'N/A'}",
        f"COMLAB demand: {shortfall['demand_minutes']} min",
        f"COMLAB available: {shortfall['available_minutes']} min",
        f"COMLAB shortfall: {shortfall['shortfall_minutes']} min",
    ]

    conflicts_lines = [f"[{f.severity}] {f.category}: {f.message}" for f in report.findings] + unsatisfied_lines
    pre_export_count = len(conflicts_lines)

    output_dir = os.path.dirname(output_path)
    if output_dir:
        os.makedirs(output_dir, exist_ok=True)

    # write_schedule_workbook extends conflicts_lines in place with any
    # export-time finding it had to raise (an out-of-grid meeting time, or a
    # defensive overlap catch) -- fold those into `report` too, not just the
    # exported sheet, so report.has_errors / report.findings stay complete for
    # a caller inspecting the returned report rather than re-opening the xlsx
    # (found in code review: previously these two views could silently diverge).
    write_schedule_workbook(output_path, meetings, assignments, conflicts_lines, summary_lines)
    for line in conflicts_lines[pre_export_count:]:
        report.add("WARNING", "EXPORT_SKIPPED_ENTRY", line)

    return meetings, report, solver_result


def main():
    parser = argparse.ArgumentParser(
        description="CASS MVP: import real faculty schedules and allocate rooms.")
    parser.add_argument("--faculty-xlsx", nargs="+", required=True)
    parser.add_argument("--rooms", required=True)
    parser.add_argument("--sections", required=True)
    parser.add_argument("--course-profiles", required=True)
    parser.add_argument("--filter", default=None)
    parser.add_argument("--corrections", default=None)
    parser.add_argument(
        "--validate-source-rooms", action="store_true",
        help="Validate original faculty-sheet rooms. Off by default because those rooms are non-authoritative.",
    )
    parser.add_argument("--output", default="output/CASS_FINAL_SCHEDULE.xlsx")
    parser.add_argument(
        "--time-limit-seconds", type=float, default=120,
        help="CP-SAT search budget in seconds (default: 120).",
    )
    args = parser.parse_args()

    try:
        _, report, _ = run(
            args.faculty_xlsx, args.rooms, args.sections, args.course_profiles, args.filter, args.output,
            time_limit_seconds=args.time_limit_seconds,
            corrections_path=args.corrections,
            validate_source_rooms=args.validate_source_rooms,
        )
    except (ValueError, ValidationError, FileNotFoundError) as e:
        # Hand-authored input files (rooms.json/sections.json/course_profiles.json/
        # filter config) raise deliberately-worded errors for operator mistakes
        # (duplicate keys, wrong-typed values, malformed entries) -- surface the
        # message cleanly instead of a raw traceback (found in code review).
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    if report.has_errors:
        print("Validation errors found -- see CONFLICTS sheet.", file=sys.stderr)
    print(f"Wrote {args.output}")


if __name__ == "__main__":
    main()
