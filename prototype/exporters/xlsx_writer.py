import xlsxwriter
from prototype.models import Meeting
from prototype.solver.room_allocator import Assignment

DAYS = ["MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY"]
# Widened from 07:00 after code review found a real record (COT DAY FACULTY
# SCHEDULE.xlsx, "Bataluna, Vincent Jay", Saturday 06:00-09:00) starting before
# the original 07:00 grid start -- that meeting silently vanished with zero
# trace, since xlsxwriter's write()/merge_range() return -1 on an out-of-bounds
# row rather than raising. Widened, not made unbounded: anything still outside
# this window is defensively skipped and reported (see _write_grid_sheet),
# never silently dropped.
GRID_START_MINUTES = 6 * 60     # 06:00
GRID_END_MINUTES = 22 * 60      # 22:00
SLOT_MINUTES = 15


def _row_for_time(hhmm: str) -> int:
    hours, minutes = map(int, hhmm.split(":"))
    total = hours * 60 + minutes
    return (total - GRID_START_MINUTES) // SLOT_MINUTES


def _write_grid_sheet(workbook, sheet_name: str, entries: list[tuple[Meeting, str]]) -> list[str]:
    """entries: (meeting, label_text) pairs to place on this sheet's day/time grid.

    Returns a list of human-readable descriptions of any entry that could not be
    placed -- either because its time falls outside the grid window, or because
    it would overlap a cell range already claimed by another entry on this same
    sheet (e.g. two meetings sharing an instructor/section/room at an overlapping
    time -- a data problem the validator should already have flagged, but the
    exporter must never crash or silently drop rather than trust that upstream
    gate ran). Never raises for either condition; both are reported instead."""
    worksheet = workbook.add_worksheet(sheet_name[:31])  # Excel's 31-char sheet-name limit
    header_fmt = workbook.add_format({"bold": True, "align": "center", "border": 1})
    cell_fmt = workbook.add_format({"text_wrap": True, "align": "center", "valign": "vcenter", "border": 1})
    time_fmt = workbook.add_format({"bold": True, "border": 1})

    worksheet.write(0, 0, "TIME", header_fmt)
    for col, day in enumerate(DAYS, start=1):
        worksheet.write(0, col, day.title(), header_fmt)

    total_rows = (GRID_END_MINUTES - GRID_START_MINUTES) // SLOT_MINUTES
    for r in range(total_rows):
        minutes = GRID_START_MINUTES + r * SLOT_MINUTES
        worksheet.write(r + 1, 0, f"{minutes // 60:02d}:{minutes % 60:02d}", time_fmt)

    skipped: list[str] = []
    occupied: set[tuple[int, int]] = set()  # (row, col) cells already claimed on this sheet

    for meeting, label in entries:
        col = DAYS.index(meeting.day) + 1
        start_row = _row_for_time(meeting.start_time) + 1
        end_row = _row_for_time(meeting.end_time) + 1

        if start_row < 1 or end_row > total_rows + 1 or end_row <= start_row:
            skipped.append(
                f"{sheet_name}: could not place {meeting.instructor}/{meeting.course_code}/"
                f"{meeting.section} {meeting.day} {meeting.start_time}-{meeting.end_time} "
                f"(outside {GRID_START_MINUTES // 60:02d}:00-{GRID_END_MINUTES // 60:02d}:00 grid window)"
            )
            continue

        claimed_cells = {(r, col) for r in range(start_row, end_row)}
        if claimed_cells & occupied:
            skipped.append(
                f"{sheet_name}: could not place {meeting.instructor}/{meeting.course_code}/"
                f"{meeting.section} {meeting.day} {meeting.start_time}-{meeting.end_time} "
                f"(overlaps another entry already on this sheet)"
            )
            continue
        occupied |= claimed_cells

        if end_row - start_row <= 1:
            worksheet.write(start_row, col, label, cell_fmt)
        else:
            worksheet.merge_range(start_row, col, end_row - 1, col, label, cell_fmt)

    worksheet.set_column(0, 0, 10)
    worksheet.set_column(1, 7, 22)
    return skipped


def write_schedule_workbook(
    output_path: str,
    meetings: list[Meeting],
    assignments: list[Assignment],
    conflicts_findings: list[str],
    summary_lines: list[str],
) -> None:
    """Known limitation: sheet names are truncated to Excel's 31-character limit
    with no de-duplication -- at real-university scale (long instructor names,
    many similarly-named rooms) this can collide. Not solved in this MVP slice;
    flag for a follow-up if it happens with real data.

    `conflicts_findings` is extended in place with any entry `_write_grid_sheet`
    had to skip (out-of-grid time, or an overlap it caught defensively) -- these
    land on the CONFLICTS sheet rather than vanishing or crashing the export."""
    workbook = xlsxwriter.Workbook(output_path)

    by_room: dict[str, list[tuple[Meeting, str]]] = {}
    by_instructor: dict[str, list[tuple[Meeting, str]]] = {}
    by_section: dict[str, list[tuple[Meeting, str]]] = {}

    for assignment in assignments:
        meeting = meetings[assignment.meeting_index]
        label = f"{meeting.course_code}\n{meeting.section}\n{meeting.instructor}"
        by_instructor.setdefault(meeting.instructor, []).append((meeting, label))
        by_section.setdefault(meeting.section, []).append((meeting, label))
        # Only a solver-CONFIRMED assignment goes on a ROOM sheet -- never fall back
        # to the meeting's raw pre-solve room field. That fallback (found in review)
        # let an unassigned meeting (the solver's escape valve firing, which
        # room_allocator.py's own design expects to happen under real scarcity)
        # land in the same room bucket as another meeting the solver DID confirm
        # for that room/time, crashing the whole export via an overlapping
        # merge_range with no output file produced at all. Room sheets can now only
        # ever contain solver-confirmed placements, which NoOverlap already
        # guarantees never overlap each other.
        if assignment.room_code:
            by_room.setdefault(assignment.room_code, []).append((meeting, label))

    for room_code, entries in by_room.items():
        conflicts_findings.extend(_write_grid_sheet(workbook, f"ROOM - {room_code}", entries))
    for instructor, entries in by_instructor.items():
        conflicts_findings.extend(_write_grid_sheet(workbook, f"INSTR - {instructor}", entries))
    for section, entries in by_section.items():
        conflicts_findings.extend(_write_grid_sheet(workbook, f"SEC - {section}", entries))

    conflicts_sheet = workbook.add_worksheet("CONFLICTS")
    conflicts_sheet.write(0, 0, "Finding")
    for i, line in enumerate(conflicts_findings, start=1):
        conflicts_sheet.write(i, 0, line)

    summary_sheet = workbook.add_worksheet("SUMMARY")
    summary_sheet.write(0, 0, "Summary")
    for i, line in enumerate(summary_lines, start=1):
        summary_sheet.write(i, 0, line)

    workbook.close()
