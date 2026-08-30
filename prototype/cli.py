import argparse
import json
import os
import sys
import threading
import time
from typing import TextIO

from pydantic import ValidationError

from prototype.importers.faculty_importer import parse_faculty_workbook
from prototype.normalizers.build_meetings import build_meetings
from prototype.inputs.rooms import load_rooms
from prototype.inputs.sections import load_sections
from prototype.inputs.course_profiles import get_course_profile, load_course_profiles
from prototype.inputs.filter_config import load_filter_config, apply_filter
from prototype.inputs.corrections import apply_raw_corrections, load_corrections
from prototype.inputs.locked_assignments import load_locked_assignments
from prototype.models import Meeting
from prototype.validators.conflicts import detect_conflicts, detect_unknown_rooms
from prototype.solver.room_allocator import Assignment, solve_room_allocation
from prototype.solver.shortfall import compute_comlab_shortfall
from prototype.solver.flexible_time import FlexibleTimePolicy, solve_flexible_time_allocation
from prototype.exporters.xlsx_writer import write_schedule_workbook


class _CliProgressReporter:
    """Show solver activity without pretending CP-SAT has measurable completion."""

    def __init__(self, time_limit_seconds: float, stream: TextIO = sys.stderr):
        self.time_limit_seconds = time_limit_seconds
        self.stream = stream
        self.started = 0.0
        self.stage_number = 1
        self.stage_total = 1
        self.stage_name = "room allocation"
        self.stage_state = "starting"
        self._last_width = 0
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        try:
            self._interactive = stream.isatty()
        except (AttributeError, OSError):
            self._interactive = False

    def start(self, stage_name: str, stage_total: int) -> None:
        with self._lock:
            self.started = time.monotonic()
            self.stage_name = stage_name
            self.stage_total = stage_total
        self._write_status()
        if self._interactive:
            self._thread = threading.Thread(target=self._heartbeat, daemon=True)
            self._thread.start()

    def update(self, stage_number: int, stage_total: int, stage_name: str, state: str) -> None:
        with self._lock:
            self.stage_number = stage_number
            self.stage_total = stage_total
            self.stage_name = stage_name
            self.stage_state = state
        self._write_status()

    def finish(self, status: str, is_optimal: bool) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)
        elapsed = time.monotonic() - self.started
        if self._interactive:
            self.stream.write("\r" + " " * self._last_width + "\r")
        outcome = "finished" if is_optimal else "stopped"
        self.stream.write(f"Solve {outcome}: {status} in {elapsed:.1f}s.\n")
        self.stream.flush()

    def _heartbeat(self) -> None:
        while not self._stop.wait(1):
            self._write_status()

    def _write_status(self) -> None:
        with self._lock:
            elapsed = max(0.0, time.monotonic() - self.started)
            budget_percent = min(100, int(elapsed / self.time_limit_seconds * 100))
            line = (
                f"Solving [{self.stage_number}/{self.stage_total}] {self.stage_name}"
                f" | {self.stage_state} | elapsed {elapsed:.0f}s/{self.time_limit_seconds:g}s"
                f" | time budget used {budget_percent}%"
            )
            if self._interactive:
                padding = " " * max(0, self._last_width - len(line))
                self.stream.write(f"\r{line}{padding}")
                self._last_width = len(line)
            else:
                self.stream.write(line + "\n")
            self.stream.flush()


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
    scheduling_policy_path=None,
    locked_assignments_path=None,
    show_progress=False,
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
    imported_offerings = {
        (meeting.instructor, meeting.course_code, meeting.section)
        for meeting in meetings
    }

    rooms = load_rooms(rooms_path)
    sections = load_sections(sections_path)
    course_profiles = load_course_profiles(course_profiles_path)

    if filter_path:
        filter_config = load_filter_config(filter_path)
        meetings = apply_filter(meetings, filter_config)

    locked_assignments = (
        load_locked_assignments(locked_assignments_path)
        if locked_assignments_path else []
    )
    locked_offerings = {lock.offering_key() for lock in locked_assignments}
    if locked_offerings:
        meetings = [
            meeting for meeting in meetings
            if meeting.modality not in {"F2F", "HYBRID"}
            or (meeting.instructor, meeting.course_code, meeting.section)
            not in locked_offerings
        ]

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
        for day, reserved_instructor in room.reserved_instructor_by_day.items():
            if reserved_instructor not in imported_instructors:
                report.add(
                    "WARNING", "ROOM_RESERVATION_NOT_IN_SOURCE",
                    f"{room.room_code} reservation for {reserved_instructor!r} on {day} "
                    "does not exactly match an instructor in the imported workbooks. "
                    "The room remains unavailable to other instructors that day.",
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

    policy = FlexibleTimePolicy()
    if scheduling_policy_path:
        with open(scheduling_policy_path, "r", encoding="utf-8") as policy_file:
            policy = FlexibleTimePolicy.model_validate(json.load(policy_file))
    configured_preference_instructors = (
        set(policy.instructor_room_preferences) | set(policy.instructor_preferences)
    )
    if (
        configured_preference_instructors
        or policy.offering_room_preferences
        or locked_assignments
    ) and not policy.flexible_time:
        raise ValueError(
            "room preferences and locked assignments require flexible_time=true "
            "in the scheduling policy"
        )
    unknown_preference_instructors = sorted(
        configured_preference_instructors - imported_instructors,
        key=str.casefold,
    )
    if unknown_preference_instructors:
        raise ValueError(
            "unknown instructor_room_preferences instructor(s): "
            f"{unknown_preference_instructors}; copy exact values from instructors.list.json"
        )
    unknown_historical_offerings = sorted({
        preference.key() for preference in policy.offering_room_preferences
        if preference.key() not in imported_offerings
    })
    if unknown_historical_offerings:
        raise ValueError(
            "unknown offering_room_preferences offering(s): "
            f"{unknown_historical_offerings}; regenerate them from the matching session inputs"
        )
    active_instructors = {meeting.instructor for meeting in meetings}
    preference_instructors = configured_preference_instructors & active_instructors
    preferred_room_codes = {
        room_code
        for instructor in preference_instructors
        for room_code in policy.preference_for(instructor).preferred_room_codes
    }
    unknown_preference_rooms = sorted(
        preferred_room_codes - known_room_codes,
        key=str.casefold,
    )
    if unknown_preference_rooms:
        raise ValueError(
            "unknown or unselected instructor_room_preferences room(s): "
            f"{unknown_preference_rooms}; copy exact values from the active rooms catalog"
        )
    owned_codes_by_instructor: dict[str, set[str]] = {}
    for room in rooms:
        if room.owner_instructor:
            owned_codes_by_instructor.setdefault(room.owner_instructor, set()).add(room.room_code)
    incompatible_owner_preferences = {
        instructor: sorted(
            set(policy.preference_for(instructor).preferred_room_codes)
            - owned_codes_by_instructor[instructor],
            key=str.casefold,
        )
        for instructor in preference_instructors
        if instructor in owned_codes_by_instructor
        and not set(policy.preference_for(instructor).preferred_room_codes).issubset(
            owned_codes_by_instructor[instructor]
        )
    }
    if incompatible_owner_preferences:
        raise ValueError(
            "instructor_room_preferences conflicts with the hard owned-room restriction: "
            f"{incompatible_owner_preferences}"
        )
    progress = _CliProgressReporter(time_limit_seconds) if show_progress else None
    if progress:
        flexible_stage_count = (
            5
            + int(any(
                get_course_profile(course_profiles, meeting.course_code).coverage_priority
                == "CRITICAL"
                for meeting in meetings if meeting.modality in {"F2F", "HYBRID"}
            ))
            + int(any(
                get_course_profile(course_profiles, meeting.course_code).coverage_priority
                == "HIGH"
                for meeting in meetings if meeting.modality in {"F2F", "HYBRID"}
            ))
            + (2 if preferred_room_codes else 0)
            + (2 if any(
                policy.preference_for(instructor).preferred_room_types
                for instructor in preference_instructors
            ) else 0)
        )
        progress.start(
            "priority offering coverage" if policy.flexible_time else "fixed room allocation",
            flexible_stage_count if policy.flexible_time else 1,
        )
    try:
        if policy.flexible_time:
            solver_result = solve_flexible_time_allocation(
                meetings, rooms, sections, course_profiles, policy,
                time_limit_seconds=time_limit_seconds,
                progress_callback=progress.update if progress else None,
                locked_assignments=locked_assignments,
            )
        else:
            if progress:
                progress.update(1, 1, "fixed room allocation", "optimizing")
            solver_result = solve_room_allocation(
                meetings, rooms, sections, course_profiles,
                time_limit_seconds=time_limit_seconds,
            )
    except Exception:
        if progress:
            progress.finish("ERROR", False)
        raise
    if progress:
        progress.finish(solver_result.status, solver_result.is_optimal)
    assignments = solver_result.assignments
    if solver_result.scheduled_meetings is not None:
        meetings = solver_result.scheduled_meetings

    # Continuation locks may refer to rooms intentionally excluded from the
    # active stage (for example, COMLABs locked during a lecture-room pass).
    # Keep shortfall metrics scoped to the rooms and decisions in this run;
    # appending those locks first would count their demand without their room
    # capacity and produce a misleading stage-two COMLAB shortfall.
    shortfall = compute_comlab_shortfall(
        meetings, rooms, course_profiles, assignments=assignments,
    )

    for lock in locked_assignments:
        meeting_index = len(meetings)
        meetings.append(Meeting(
            instructor=lock.instructor,
            course_code=lock.course_code,
            section=lock.section,
            year_level=lock.year_level,
            day=lock.day,
            start_time=lock.start_time,
            end_time=lock.end_time,
            modality="F2F",
        ))
        assignments.append(Assignment(
            meeting_index=meeting_index,
            room_code=lock.room_code,
            locked=True,
            original_start_time=lock.start_time,
            original_end_time=lock.end_time,
        ))
        solver_result.adjustments.append({
            "meeting_index": meeting_index,
            "instructor": lock.instructor,
            "course_code": lock.course_code,
            "section": lock.section,
            "day": lock.day,
            "original_start_time": lock.start_time,
            "original_end_time": lock.end_time,
            "scheduled_start_time": lock.start_time,
            "scheduled_end_time": lock.end_time,
            "room_code": lock.room_code,
            "outcome": "LOCKED",
            "retained_minutes": (
                int(lock.end_time[:2]) * 60 + int(lock.end_time[3:])
                - int(lock.start_time[:2]) * 60 - int(lock.start_time[3:])
            ),
            "removed_minutes": 0,
            "reason": "imported from an earlier finalized CASS run",
        })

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
        for a in assignments if a.room_code is None and a.reasons and not a.dropped_repeat
    ]

    assigned_count = sum(1 for a in assignments if a.room_code)
    unsatisfied_count = sum(
        1 for a in assignments
        if a.room_code is None and not a.dropped_repeat
        and meetings[a.meeting_index].modality in {"F2F", "HYBRID"}
    )
    dropped_repeat_count = sum(a.dropped_repeat for a in assignments)
    summary_lines = [
        f"Meetings processed: {len(meetings)}",
        f"Assigned: {assigned_count}",
        f"Unsatisfied: {unsatisfied_count}",
        f"Dropped covered repetitions: {dropped_repeat_count}",
        f"Locked assignments: {len(locked_assignments)}",
        "COMLAB metrics scope: active run (continuation locks excluded)",
        f"Solver status: {solver_result.status}",
        f"Optimal: {'YES' if solver_result.is_optimal else 'NO'}",
        f"Solver runtime: {solver_result.wall_time_seconds:.3f} sec",
        f"Objective value: {solver_result.objective_value if solver_result.objective_value is not None else 'N/A'}",
        f"Best objective bound: {solver_result.best_objective_bound if solver_result.best_objective_bound is not None else 'N/A'}",
        f"COMLAB demand: {shortfall['demand_minutes']} min",
        f"COMLAB theoretical capacity: {shortfall['available_minutes']} min",
        f"COMLAB theoretical shortfall: {shortfall['shortfall_minutes']} min",
        f"COMLAB scheduled occupancy: {shortfall['booked_minutes']} min",
        f"COMLAB residual capacity: {shortfall['residual_available_minutes']} min",
        f"COMLAB unserved demand: {shortfall['unserved_demand_minutes']} min",
        f"COMLAB residual shortfall: {shortfall['residual_shortfall_minutes']} min",
    ]
    if solver_result.historical_room_assignments is not None:
        summary_lines.extend([
            f"Historical room matches: {solver_result.historical_room_matches}",
            f"Historical room opportunities: {solver_result.historical_room_assignments}",
        ])
    if solver_result.physical_offerings is not None:
        summary_lines[3:3] = [
            f"Physical offerings: {solver_result.physical_offerings}",
            f"Offerings covered: {solver_result.covered_offerings}",
            f"Offerings uncovered: {solver_result.uncovered_offerings}",
        ]
    if solver_result.requested_room_assignments is not None:
        summary_lines[3:3] = [
            "Requested-room matches: "
            f"{solver_result.requested_room_matches}/{solver_result.requested_room_assignments}",
        ]
    if solver_result.preferred_type_assignments is not None:
        summary_lines[3:3] = [
            "Preferred-room-type matches: "
            f"{solver_result.preferred_type_matches}/"
            f"{solver_result.preferred_type_assignments}",
            f"Last-resort room assignments: {solver_result.last_resort_assignments}",
        ]
    for priority in ("CRITICAL", "HIGH", "NORMAL"):
        coverage = solver_result.coverage_by_priority.get(priority)
        if coverage and coverage["total"]:
            summary_lines[3:3] = [
                f"{priority.title()} offering coverage: "
                f"{coverage['covered']}/{coverage['total']}",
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
    write_schedule_workbook(
        output_path, meetings, assignments, conflicts_lines, summary_lines,
        adjustments=solver_result.adjustments,
    )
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
    parser.add_argument("--scheduling-policy", default=None)
    parser.add_argument("--locked-assignments", default=None)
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
            scheduling_policy_path=args.scheduling_policy,
            locked_assignments_path=args.locked_assignments,
            show_progress=True,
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
