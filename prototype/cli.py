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
from prototype.validators.conflicts import detect_conflicts, detect_unknown_rooms
from prototype.solver.room_allocator import solve_room_allocation
from prototype.solver.shortfall import compute_comlab_shortfall
from prototype.exporters.xlsx_writer import write_schedule_workbook


def run(faculty_xlsx_paths, rooms_path, sections_path, course_profiles_path, filter_path, output_path):
    raw_records = []
    for path in faculty_xlsx_paths:
        raw_records.extend(parse_faculty_workbook(path))

    meetings, rejected = build_meetings(raw_records)

    rooms = load_rooms(rooms_path)
    sections = load_sections(sections_path)
    course_profiles = load_course_profiles(course_profiles_path)

    if filter_path:
        filter_config = load_filter_config(filter_path)
        meetings = apply_filter(meetings, filter_config)

    known_room_codes = {r.room_code for r in rooms}
    report = detect_conflicts(meetings)
    report.findings.extend(detect_unknown_rooms(meetings, known_room_codes).findings)
    for raw in rejected:
        report.add("WARNING", "REJECTED_RECORD", f"Could not normalize record: {raw}")

    assignments = solve_room_allocation(meetings, rooms, sections, course_profiles)

    unsatisfied_lines = [
        f"{meetings[a.meeting_index].instructor} {meetings[a.meeting_index].course_code} "
        f"{meetings[a.meeting_index].section}: UNSATISFIED -- " + "; ".join(a.reasons)
        for a in assignments if a.room_code is None and a.reasons
    ]

    shortfall = compute_comlab_shortfall(meetings, rooms, course_profiles)
    assigned_count = sum(1 for a in assignments if a.room_code)
    unsatisfied_count = sum(
        1 for a in assignments
        if a.room_code is None and meetings[a.meeting_index].modality == "F2F"
    )
    summary_lines = [
        f"Meetings processed: {len(meetings)}",
        f"Assigned: {assigned_count}",
        f"Unsatisfied: {unsatisfied_count}",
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

    return meetings, report, assignments


def main():
    parser = argparse.ArgumentParser(
        description="CASS MVP: import real faculty schedules and allocate rooms.")
    parser.add_argument("--faculty-xlsx", nargs="+", required=True)
    parser.add_argument("--rooms", required=True)
    parser.add_argument("--sections", required=True)
    parser.add_argument("--course-profiles", required=True)
    parser.add_argument("--filter", default=None)
    parser.add_argument("--output", default="output/CASS_FINAL_SCHEDULE.xlsx")
    args = parser.parse_args()

    try:
        _, report, _ = run(
            args.faculty_xlsx, args.rooms, args.sections, args.course_profiles, args.filter, args.output,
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
