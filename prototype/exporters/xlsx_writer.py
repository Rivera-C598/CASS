import xlsxwriter
from prototype.models import Meeting
from prototype.solver.room_allocator import Assignment

DAYS = ["MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY"]
GRID_START_MINUTES = 7 * 60    # 07:00
GRID_END_MINUTES = 22 * 60     # 22:00
SLOT_MINUTES = 15


def _row_for_time(hhmm: str) -> int:
    hours, minutes = map(int, hhmm.split(":"))
    total = hours * 60 + minutes
    return (total - GRID_START_MINUTES) // SLOT_MINUTES


def _write_grid_sheet(workbook, sheet_name: str, entries: list[tuple[Meeting, str]]) -> None:
    """entries: (meeting, label_text) pairs to place on this sheet's day/time grid."""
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

    for meeting, label in entries:
        col = DAYS.index(meeting.day) + 1
        start_row = _row_for_time(meeting.start_time) + 1
        end_row = _row_for_time(meeting.end_time) + 1
        if end_row - start_row <= 1:
            worksheet.write(start_row, col, label, cell_fmt)
        else:
            worksheet.merge_range(start_row, col, end_row - 1, col, label, cell_fmt)

    worksheet.set_column(0, 0, 10)
    worksheet.set_column(1, 7, 22)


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
    flag for a follow-up if it happens with real data."""
    workbook = xlsxwriter.Workbook(output_path)

    by_room: dict[str, list[tuple[Meeting, str]]] = {}
    by_instructor: dict[str, list[tuple[Meeting, str]]] = {}
    by_section: dict[str, list[tuple[Meeting, str]]] = {}

    for assignment in assignments:
        meeting = meetings[assignment.meeting_index]
        label = f"{meeting.course_code}\n{meeting.section}\n{meeting.instructor}"
        by_instructor.setdefault(meeting.instructor, []).append((meeting, label))
        by_section.setdefault(meeting.section, []).append((meeting, label))
        room_code = assignment.room_code or meeting.room
        if room_code:
            by_room.setdefault(room_code, []).append((meeting, label))

    for room_code, entries in by_room.items():
        _write_grid_sheet(workbook, f"ROOM - {room_code}", entries)
    for instructor, entries in by_instructor.items():
        _write_grid_sheet(workbook, f"INSTR - {instructor}", entries)
    for section, entries in by_section.items():
        _write_grid_sheet(workbook, f"SEC - {section}", entries)

    conflicts_sheet = workbook.add_worksheet("CONFLICTS")
    conflicts_sheet.write(0, 0, "Finding")
    for i, line in enumerate(conflicts_findings, start=1):
        conflicts_sheet.write(i, 0, line)

    summary_sheet = workbook.add_worksheet("SUMMARY")
    summary_sheet.write(0, 0, "Summary")
    for i, line in enumerate(summary_lines, start=1):
        summary_sheet.write(i, 0, line)

    workbook.close()
