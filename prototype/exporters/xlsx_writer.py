import colorsys
import hashlib
import re

import xlsxwriter
from prototype.models import Meeting
from prototype.solver.room_allocator import Assignment

DAYS = ["MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY"]
DEFAULT_GRID_START_MINUTES = 7 * 60  # Normal university schedule start: 07:00.
# A real source record (Bataluna, Vincent Jay, Saturday 06:00-09:00) starts
# earlier. Only sheets containing an early meeting widen back to 06:00, so the
# ordinary printed schedule stays compact without hiding valid source data.
EARLIEST_GRID_START_MINUTES = 6 * 60
GRID_END_MINUTES = 22 * 60      # 22:00
SLOT_MINUTES = 15
LUNCH_START_MINUTES = 12 * 60
LUNCH_END_MINUTES = 13 * 60
FOLIO_PAPER_SIZE = 14  # Excel xlPaperFolio: 8.5 x 13 inches.
TIME_COLUMN_WIDTH = 6
DAY_COLUMN_WIDTH = 15


def _configure_print_sheet(worksheet, fit_height: int = 0) -> None:
    """Use the university-friendly portrait 8.5 x 13 print baseline."""
    worksheet.set_portrait()
    worksheet.set_paper(FOLIO_PAPER_SIZE)
    worksheet.fit_to_pages(1, fit_height)
    worksheet.center_horizontally()
    worksheet.set_margins(left=0.2, right=0.2, top=0.25, bottom=0.25)


def _relative_luminance(hex_color: str) -> float:
    """Return WCAG relative luminance for an RGB hex color."""
    channels = [int(hex_color[index:index + 2], 16) / 255 for index in (1, 3, 5)]
    linear = [
        value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4
        for value in channels
    ]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def _contrasting_font_color(hex_color: str) -> str:
    """Choose whichever of black or white has the stronger WCAG contrast."""
    luminance = _relative_luminance(hex_color)
    white_contrast = 1.05 / (luminance + 0.05)
    black_contrast = (luminance + 0.05) / 0.05
    return "#FFFFFF" if white_contrast >= black_contrast else "#000000"


def _hue_distance(left: float, right: float) -> float:
    difference = abs(left - right) % 360
    return min(difference, 360 - difference)


def _instructor_color_map(instructors: list[str]) -> dict[str, str]:
    """Build a deterministic, collision-aware color map for the active roster."""
    names = sorted(set(instructors), key=str.casefold)
    if not names:
        return {}
    # Wider spacing for small selected sessions; gracefully tighten it when a
    # whole-university roster has more instructors than hue alone can separate.
    minimum_hue_gap = max(4.0, min(20.0, 300.0 / len(names)))
    used_hues: list[float] = []
    colors: dict[str, str] = {}
    for name in names:
        digest = hashlib.sha256(name.strip().casefold().encode("utf-8")).digest()
        hue = int.from_bytes(digest[:2], "big") / 65535 * 360
        for _ in range(90):
            if all(_hue_distance(hue, used) >= minimum_hue_gap for used in used_hues):
                break
            hue = (hue + 137.507764) % 360
        used_hues.append(hue)
        # Keep instructor identity visible without turning the timetable into a
        # wall of saturated color. Excel solid fills have no dependable opacity
        # control, so generate genuinely light pastel RGB values instead.
        saturation = 0.45 + digest[2] / 255 * 0.15
        lightness = 0.80 + digest[3] / 255 * 0.06
        red, green, blue = colorsys.hls_to_rgb(hue / 360, lightness, saturation)
        colors[name] = f"#{round(red * 255):02X}{round(green * 255):02X}{round(blue * 255):02X}"
    return colors


def _minutes_for_time(hhmm: str) -> int:
    hours, minutes = map(int, hhmm.split(":"))
    return hours * 60 + minutes


def _row_for_time(hhmm: str, grid_start_minutes: int) -> int:
    return (_minutes_for_time(hhmm) - grid_start_minutes) // SLOT_MINUTES


INVALID_SHEET_CHARS = re.compile(r"[\[\]:*?/\\]")


def _unique_sheet_name(desired: str, used_names: set[str]) -> str:
    """Return a valid, case-insensitively unique Excel worksheet name."""
    cleaned = INVALID_SHEET_CHARS.sub("-", desired).strip("'").strip() or "SHEET"
    candidate = cleaned[:31]
    counter = 2
    while candidate.casefold() in used_names:
        suffix = f"~{counter}"
        candidate = f"{cleaned[:31 - len(suffix)]}{suffix}"
        counter += 1
    used_names.add(candidate.casefold())
    return candidate


def _schedule_title(sheet_name: str) -> str:
    """Human-readable title kept in the printed grid, independent of tab truncation."""
    for prefix, label in (
        ("ROOM - ", "ROOM SCHEDULE"),
        ("INSTR - ", "INSTRUCTOR SCHEDULE"),
        ("SEC - ", "SECTION SCHEDULE"),
    ):
        if sheet_name.startswith(prefix):
            return f"{label} — {sheet_name.removeprefix(prefix)}"
    return sheet_name


def _write_grid_sheet(
    workbook,
    sheet_name: str,
    entries: list[tuple[Meeting, str, bool]],
    instructor_formats: dict[str, object],
    used_sheet_names: set[str] | None = None,
) -> list[str]:
    """entries: (meeting, label_text, is_unassigned) values for the time grid.

    Returns a list of human-readable descriptions of any entry that could not be
    placed -- either because its time falls outside the grid window, or because
    it would overlap a cell range already claimed by another entry on this same
    sheet (e.g. two meetings sharing an instructor/section/room at an overlapping
    time -- a data problem the validator should already have flagged, but the
    exporter must never crash or silently drop rather than trust that upstream
    gate ran). Never raises for either condition; both are reported instead."""
    if used_sheet_names is None:
        used_sheet_names = {ws.name.casefold() for ws in workbook.worksheets()}
    actual_sheet_name = _unique_sheet_name(sheet_name, used_sheet_names)
    worksheet = workbook.add_worksheet(actual_sheet_name)
    has_early_meeting = any(
        _minutes_for_time(meeting.start_time) < DEFAULT_GRID_START_MINUTES
        for meeting, _, _ in entries
    )
    grid_start_minutes = (
        EARLIEST_GRID_START_MINUTES if has_early_meeting
        else DEFAULT_GRID_START_MINUTES
    )
    title_fmt = workbook.add_format({
        "bold": True, "align": "left", "valign": "vcenter",
        "font_size": 15, "font_color": "#FFFFFF", "bg_color": "#17365D",
        "border": 1,
    })
    header_fmt = workbook.add_format({
        "bold": True, "align": "center", "valign": "vcenter",
        "font_color": "#FFFFFF", "bg_color": "#1F4E78", "border": 1,
    })
    unassigned_fmt = workbook.add_format({
        "text_wrap": True, "align": "center", "valign": "vcenter",
        "bg_color": "#FCE8E6", "font_color": "#9C0006",
        "border": 1, "border_color": "#C00000",
    })
    time_fmt = workbook.add_format({"bold": True, "bg_color": "#D9EAF7", "border": 1})
    grid_fmt = workbook.add_format({
        "bg_color": "#FFFFFF", "border": 1, "border_color": "#C7D2DC",
    })
    lunch_fmt = workbook.add_format({
        "bg_color": "#FFF2CC", "border": 1, "border_color": "#D6B656",
    })
    lunch_time_fmt = workbook.add_format({
        "bold": True, "bg_color": "#F4B183", "border": 1,
        "border_color": "#D6B656",
    })

    worksheet.hide_gridlines(2)
    worksheet.freeze_panes(2, 1)
    # A timetable is intended as one printable handout: one portrait Folio
    # page (8.5 x 13), including its full 07:00-22:00 grid and all seven days.
    _configure_print_sheet(worksheet, fit_height=1)
    worksheet.repeat_rows(0, 1)
    worksheet.set_row(0, 30)
    worksheet.set_row(1, 24)

    worksheet.merge_range(0, 0, 0, len(DAYS), _schedule_title(sheet_name), title_fmt)
    worksheet.write(1, 0, "TIME", header_fmt)
    for col, day in enumerate(DAYS, start=1):
        worksheet.write(1, col, day.title(), header_fmt)

    total_rows = (GRID_END_MINUTES - grid_start_minutes) // SLOT_MINUTES
    for r in range(total_rows):
        minutes = grid_start_minutes + r * SLOT_MINUTES
        is_lunch = LUNCH_START_MINUTES <= minutes < LUNCH_END_MINUTES
        worksheet.write(
            r + 2, 0, f"{minutes // 60:02d}:{minutes % 60:02d}",
            lunch_time_fmt if is_lunch else time_fmt,
        )
        # Explicitly format the entire usable timetable rather than relying on
        # Excel gridlines (which this workbook intentionally hides). This keeps
        # every 15-minute row traceable across the week, including blank cells.
        for col in range(1, len(DAYS) + 1):
            worksheet.write_blank(r + 2, col, None, lunch_fmt if is_lunch else grid_fmt)

    skipped: list[str] = []
    occupied: set[tuple[int, int]] = set()  # (row, col) cells already claimed on this sheet

    for meeting, label, is_unassigned in entries:
        col = DAYS.index(meeting.day) + 1
        start_row = _row_for_time(meeting.start_time, grid_start_minutes) + 2
        end_row = _row_for_time(meeting.end_time, grid_start_minutes) + 2

        if start_row < 2 or end_row > total_rows + 2 or end_row <= start_row:
            skipped.append(
                f"{actual_sheet_name}: could not place {meeting.instructor}/{meeting.course_code}/"
                f"{meeting.section} {meeting.day} {meeting.start_time}-{meeting.end_time} "
                f"(outside {grid_start_minutes // 60:02d}:00-{GRID_END_MINUTES // 60:02d}:00 grid window)"
            )
            continue

        claimed_cells = {(r, col) for r in range(start_row, end_row)}
        if claimed_cells & occupied:
            skipped.append(
                f"{actual_sheet_name}: could not place {meeting.instructor}/{meeting.course_code}/"
                f"{meeting.section} {meeting.day} {meeting.start_time}-{meeting.end_time} "
                f"(overlaps another entry already on this sheet)"
            )
            continue
        occupied |= claimed_cells

        entry_fmt = (
            unassigned_fmt if is_unassigned
            else instructor_formats[meeting.instructor]
        )
        if end_row - start_row <= 1:
            worksheet.write(start_row, col, label, entry_fmt)
        else:
            worksheet.merge_range(start_row, col, end_row - 1, col, label, entry_fmt)

    # User-tested widths that keep the seven-day grid legible while making
    # better use of a portrait Folio page in Excel's print preview.
    worksheet.set_column(0, 0, TIME_COLUMN_WIDTH)
    worksheet.set_column(1, 7, DAY_COLUMN_WIDTH)
    worksheet.print_area(0, 0, total_rows + 1, len(DAYS))
    return skipped


def write_schedule_workbook(
    output_path: str,
    meetings: list[Meeting],
    assignments: list[Assignment],
    conflicts_findings: list[str],
    summary_lines: list[str],
    adjustments: list[dict] | None = None,
) -> None:
    """`conflicts_findings` is extended in place with any entry `_write_grid_sheet`
    had to skip (out-of-grid time, or an overlap it caught defensively) -- these
    land on the CONFLICTS sheet rather than vanishing or crashing the export."""
    workbook = xlsxwriter.Workbook(output_path)
    used_sheet_names = {"conflicts", "summary", "instructor colors"}

    by_room: dict[str, list[tuple[Meeting, str, bool]]] = {}
    by_instructor: dict[str, list[tuple[Meeting, str, bool]]] = {}
    by_section: dict[str, list[tuple[Meeting, str, bool]]] = {}

    instructor_colors = _instructor_color_map([meeting.instructor for meeting in meetings])
    instructor_formats = {
        instructor: workbook.add_format({
            "text_wrap": True,
            "align": "center",
            "valign": "vcenter",
            "bg_color": fill_color,
            "font_color": _contrasting_font_color(fill_color),
            "border": 1,
        })
        for instructor, fill_color in instructor_colors.items()
    }

    for assignment in assignments:
        if assignment.dropped_repeat:
            continue
        meeting = meetings[assignment.meeting_index]
        is_unassigned_physical = (
            assignment.room_code is None and meeting.modality in {"F2F", "HYBRID"}
        )
        if assignment.room_code:
            location = f"{assignment.room_code} · {meeting.modality}"
        elif is_unassigned_physical:
            location = f"UNASSIGNED · {meeting.modality}"
        else:
            location = meeting.modality
        room_label = f"{meeting.course_code}\n{meeting.section}\n{meeting.instructor}"
        adjustment_label = (
            "\nLOCKED" if assignment.locked
            else "\nADJUSTED" if assignment.adjusted
            else ""
        )
        instructor_label = f"{meeting.course_code}\n{meeting.section}\n{location}{adjustment_label}"
        section_label = f"{meeting.course_code}\n{meeting.instructor}\n{location}{adjustment_label}"
        room_label += adjustment_label
        by_instructor.setdefault(meeting.instructor, []).append(
            (meeting, instructor_label, is_unassigned_physical)
        )
        by_section.setdefault(meeting.section, []).append(
            (meeting, section_label, is_unassigned_physical)
        )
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
            by_room.setdefault(assignment.room_code, []).append((meeting, room_label, False))

    for room_code, entries in by_room.items():
        conflicts_findings.extend(_write_grid_sheet(
            workbook, f"ROOM - {room_code}", entries, instructor_formats, used_sheet_names,
        ))
    for instructor, entries in by_instructor.items():
        conflicts_findings.extend(_write_grid_sheet(
            workbook, f"INSTR - {instructor}", entries, instructor_formats, used_sheet_names,
        ))
    for section, entries in by_section.items():
        conflicts_findings.extend(_write_grid_sheet(
            workbook, f"SEC - {section}", entries, instructor_formats, used_sheet_names,
        ))

    legend_sheet = workbook.add_worksheet("INSTRUCTOR COLORS")
    legend_title_fmt = workbook.add_format({
        "bold": True, "font_color": "#FFFFFF", "bg_color": "#17365D",
        "align": "left", "valign": "vcenter", "font_size": 15, "border": 1,
    })
    legend_header_fmt = workbook.add_format({
        "bold": True, "font_color": "#FFFFFF", "bg_color": "#1F4E78",
        "align": "center", "valign": "vcenter", "border": 1,
    })
    legend_body_fmt = workbook.add_format({"align": "center", "border": 1})
    legend_sheet.hide_gridlines(2)
    legend_sheet.freeze_panes(2, 0)
    legend_sheet.merge_range(0, 0, 0, 2, "INSTRUCTOR COLOR LEGEND", legend_title_fmt)
    for column, header in enumerate(("Instructor", "Fill color", "Text color")):
        legend_sheet.write(1, column, header, legend_header_fmt)
    for row, instructor in enumerate(sorted(instructor_colors, key=str.casefold), start=2):
        fill_color = instructor_colors[instructor]
        legend_sheet.write(row, 0, instructor, instructor_formats[instructor])
        legend_sheet.write(row, 1, fill_color, legend_body_fmt)
        legend_sheet.write(row, 2, _contrasting_font_color(fill_color), legend_body_fmt)
        legend_sheet.set_row(row, 22)
    legend_sheet.set_column(0, 0, 38)
    legend_sheet.set_column(1, 2, 16)
    legend_sheet.autofilter(1, 0, len(instructor_colors) + 1, 2)
    legend_sheet.repeat_rows(0, 1)
    _configure_print_sheet(legend_sheet)

    conflicts_sheet = workbook.add_worksheet("CONFLICTS")
    title_fmt = workbook.add_format({
        "bold": True, "font_color": "#FFFFFF", "bg_color": "#9C0006",
        "align": "left", "border": 1,
    })
    body_fmt = workbook.add_format({"text_wrap": True, "valign": "top"})
    conflicts_sheet.hide_gridlines(2)
    conflicts_sheet.freeze_panes(1, 0)
    conflicts_sheet.repeat_rows(0)
    _configure_print_sheet(conflicts_sheet)
    conflicts_sheet.write(0, 0, "Finding", title_fmt)
    for i, line in enumerate(conflicts_findings, start=1):
        conflicts_sheet.write(i, 0, line, body_fmt)
    conflicts_sheet.set_column(0, 0, 120)

    summary_sheet = workbook.add_worksheet("SUMMARY")
    summary_title_fmt = workbook.add_format({
        "bold": True, "font_color": "#FFFFFF", "bg_color": "#1F4E78",
        "align": "left", "border": 1,
    })
    summary_body_fmt = workbook.add_format({"font_size": 11})
    summary_sheet.hide_gridlines(2)
    _configure_print_sheet(summary_sheet, fit_height=1)
    summary_sheet.write(0, 0, "CASS Allocation Summary", summary_title_fmt)
    for i, line in enumerate(summary_lines, start=1):
        summary_sheet.write(i, 0, line, summary_body_fmt)
    summary_sheet.set_column(0, 0, 48)

    if adjustments:
        adjustment_sheet = workbook.add_worksheet("ADJUSTMENTS")
        headers = [
            "Instructor", "Course", "Section", "Day", "Original Time",
            "Scheduled Time", "Room", "Outcome", "Retained Minutes",
            "Removed Minutes", "Reason",
        ]
        for column, header in enumerate(headers):
            adjustment_sheet.write(0, column, header, summary_title_fmt)
        for row, item in enumerate(adjustments, start=1):
            scheduled_time = (
                f"{item['scheduled_start_time']}-{item['scheduled_end_time']}"
                if item.get("scheduled_start_time") else "—"
            )
            values = [
                item["instructor"], item["course_code"], item["section"], item["day"],
                f"{item['original_start_time']}-{item['original_end_time']}",
                scheduled_time, item.get("room_code") or "—", item["outcome"],
                item["retained_minutes"], item["removed_minutes"], item.get("reason", ""),
            ]
            for column, value in enumerate(values):
                cell_format = (
                    instructor_formats[item["instructor"]]
                    if column == 0 else summary_body_fmt
                )
                adjustment_sheet.write(row, column, value, cell_format)
        adjustment_sheet.freeze_panes(1, 0)
        adjustment_sheet.repeat_rows(0)
        _configure_print_sheet(adjustment_sheet)
        adjustment_sheet.autofilter(0, 0, len(adjustments), len(headers) - 1)
        adjustment_sheet.set_column(0, 3, 24)
        adjustment_sheet.set_column(4, 7, 20)
        adjustment_sheet.set_column(8, 9, 16)
        adjustment_sheet.set_column(10, 10, 70)

    workbook.close()
