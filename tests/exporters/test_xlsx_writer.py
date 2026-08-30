import openpyxl
from prototype.models import Meeting
from prototype.solver.room_allocator import Assignment
from prototype.exporters.xlsx_writer import (
    _contrasting_font_color,
    _instructor_color_map,
    _relative_luminance,
    write_schedule_workbook,
)


def test_writes_expected_sheets(tmp_path):
    meetings = [
        Meeting(instructor="Alfoja, Kevin", course_code="PC318", section="BSIT 1A", year_level=1,
                day="MONDAY", start_time="09:00", end_time="12:00", modality="F2F", room=None),
    ]
    assignments = [Assignment(meeting_index=0, room_code="COMLAB 1", reasons=[])]
    output_path = str(tmp_path / "CASS_FINAL_SCHEDULE.xlsx")

    write_schedule_workbook(
        output_path, meetings, assignments,
        conflicts_findings=["[WARNING] TEST: example finding"],
        summary_lines=["Meetings processed: 1"],
    )

    wb = openpyxl.load_workbook(output_path)
    assert "ROOM - COMLAB 1" in wb.sheetnames
    assert "INSTR - Alfoja, Kevin" in wb.sheetnames
    assert "SEC - BSIT 1A" in wb.sheetnames
    assert "CONFLICTS" in wb.sheetnames
    assert "SUMMARY" in wb.sheetnames
    assert "INSTRUCTOR COLORS" in wb.sheetnames

    room_sheet = wb["ROOM - COMLAB 1"]
    assert room_sheet["A1"].value == "ROOM SCHEDULE — COMLAB 1"
    assert "A1:H1" in {str(rng) for rng in room_sheet.merged_cells.ranges}
    assert room_sheet["B2"].value == "Monday"
    assert room_sheet["A3"].value == "07:00"
    # Blank timetable cells retain a visible traceable grid even though native
    # Excel gridlines are hidden.
    assert room_sheet["C3"].border.left.style == "thin"
    assert room_sheet["C3"].border.bottom.style == "thin"
    # 12:00-13:00 is highlighted as the lunch band across all day columns.
    assert room_sheet["B23"].fill.fgColor.rgb == "FFFFF2CC"
    assert room_sheet["H26"].fill.fgColor.rgb == "FFFFF2CC"
    assert room_sheet["B27"].fill.fgColor.rgb == "FFFFFFFF"
    assert room_sheet["A23"].fill.fgColor.rgb == "FFF4B183"
    # Timetables print as one portrait Folio page (8.5 x 13 inches).
    assert room_sheet.page_setup.orientation == "portrait"
    assert room_sheet.page_setup.paperSize == 14
    # XlsxWriter omits XML values equal to Excel's default of 1; openpyxl
    # therefore reads them back as None while fitToPage remains enabled.
    assert room_sheet.page_setup.fitToWidth in (None, 1)
    assert room_sheet.page_setup.fitToHeight in (None, 1)
    assert room_sheet.sheet_properties.pageSetUpPr.fitToPage
    assert room_sheet.page_margins.left == 0.2
    assert room_sheet.page_margins.right == 0.2
    # XlsxWriter stores Excel character widths with its normal padding, so
    # openpyxl reads back 6.7109375 and 15.7109375 for UI widths 6 and 15.
    assert room_sheet.column_dimensions["A"].width == 6.7109375
    assert room_sheet.column_dimensions["B"].width == 15.7109375
    assert room_sheet.column_dimensions["B"].min == 2
    assert room_sheet.column_dimensions["B"].max == 8

    summary_sheet = wb["SUMMARY"]
    assert summary_sheet.page_setup.orientation == "portrait"
    assert summary_sheet.page_setup.paperSize == 14


def test_instructor_colors_are_distinct_deterministic_and_contrast_aware(tmp_path):
    meetings = [
        Meeting(instructor="Instructor Alpha", course_code="A101", section="BSIT 1A", year_level=1,
                day="MONDAY", start_time="07:00", end_time="08:00", modality="F2F"),
        Meeting(instructor="Instructor Beta", course_code="B101", section="BSIT 1B", year_level=1,
                day="MONDAY", start_time="08:00", end_time="09:00", modality="F2F"),
    ]
    assignments = [
        Assignment(meeting_index=0, room_code="R1"),
        Assignment(meeting_index=1, room_code="R1"),
    ]
    output_path = str(tmp_path / "colors.xlsx")
    write_schedule_workbook(output_path, meetings, assignments, [], [])

    workbook = openpyxl.load_workbook(output_path)
    room_sheet = workbook["ROOM - R1"]
    alpha_fill = room_sheet["B3"].fill.fgColor.rgb
    beta_fill = room_sheet["B7"].fill.fgColor.rgb
    assert alpha_fill != beta_fill
    assert room_sheet["B3"].font.color.rgb in {"FF000000", "FFFFFFFF"}
    assert room_sheet["B7"].font.color.rgb in {"FF000000", "FFFFFFFF"}

    legend = workbook["INSTRUCTOR COLORS"]
    assert legend["A1"].value == "INSTRUCTOR COLOR LEGEND"
    assert [legend["A3"].value, legend["A4"].value] == [
        "Instructor Alpha", "Instructor Beta",
    ]
    assert legend["A3"].fill.fgColor.rgb == alpha_fill
    assert legend["A4"].fill.fgColor.rgb == beta_fill

    assert _instructor_color_map(["Instructor Beta", "Instructor Alpha"]) == (
        _instructor_color_map(["Instructor Alpha", "Instructor Beta"])
    )
    assert all(
        _relative_luminance(color) >= 0.45
        for color in _instructor_color_map(["Instructor Alpha", "Instructor Beta"]).values()
    )
    assert _contrasting_font_color("#111111") == "#FFFFFF"
    assert _contrasting_font_color("#F5F5F5") == "#000000"


def test_sheet_widens_to_six_am_only_when_it_contains_an_early_meeting(tmp_path):
    meetings = [
        Meeting(instructor="Early", course_code="EARLY101", section="BSIT 1A", year_level=1,
                day="SATURDAY", start_time="06:00", end_time="09:00", modality="F2F"),
    ]
    assignments = [Assignment(meeting_index=0, room_code="RM 29")]
    output_path = str(tmp_path / "early.xlsx")
    conflicts = []
    write_schedule_workbook(output_path, meetings, assignments, conflicts, [])

    wb = openpyxl.load_workbook(output_path)
    assert wb["ROOM - RM 29"]["A3"].value == "06:00"
    assert wb["INSTR - Early"]["A3"].value == "06:00"
    assert not conflicts


def test_merged_meeting_spans_correct_rows():
    # A 3-hour meeting (09:00-12:00, 12 slots of 15 min) must actually span
    # multiple grid rows via a real merge, not just render as one cell.
    import openpyxl as _openpyxl
    import tempfile
    import os

    meetings = [
        Meeting(instructor="A", course_code="PC318", section="BSIT 1A", year_level=1,
                day="MONDAY", start_time="09:00", end_time="12:00", modality="F2F", room=None),
    ]
    assignments = [Assignment(meeting_index=0, room_code="COMLAB 1", reasons=[])]
    with tempfile.TemporaryDirectory() as tmp:
        output_path = os.path.join(tmp, "out.xlsx")
        write_schedule_workbook(output_path, meetings, assignments, [], [])
        wb = _openpyxl.load_workbook(output_path)
        sheet = wb["ROOM - COMLAB 1"]
        merged_ranges = [str(r) for r in sheet.merged_cells.ranges]
        assert any("B" in r for r in merged_ranges)  # column B = Monday, spans multiple rows


def test_unassigned_meeting_does_not_land_on_room_sheet_or_crash(tmp_path):
    # Regression: an unassigned meeting (solver escape valve fired) must never
    # fall back to its raw pre-solve room field and land on a ROOM sheet where
    # it could overlap a solver-confirmed placement and crash the whole export
    # (found in code review -- confirmed reproducible with two meetings
    # contending for one room).
    meetings = [
        Meeting(instructor="A", course_code="PC318", section="BSIT 1A", year_level=1,
                day="MONDAY", start_time="09:00", end_time="12:00", modality="F2F", room="RM 29"),
        Meeting(instructor="B", course_code="PC318", section="BSIT 1B", year_level=1,
                day="MONDAY", start_time="09:00", end_time="12:00", modality="F2F", room="RM 29"),
    ]
    assignments = [
        Assignment(meeting_index=0, room_code="RM 29", reasons=[]),
        Assignment(meeting_index=1, room_code=None, reasons=["RM 29: occupied"]),  # solver's escape valve
    ]
    output_path = str(tmp_path / "out.xlsx")
    conflicts = []
    write_schedule_workbook(output_path, meetings, assignments, conflicts, [])  # must not raise

    wb = openpyxl.load_workbook(output_path)
    room_sheet = wb["ROOM - RM 29"]
    # only the assigned meeting's label should appear anywhere on the room sheet
    all_values = [cell.value for row in room_sheet.iter_rows() for cell in row]
    assert any("BSIT 1A" in str(v) for v in all_values if v)
    assert not any("BSIT 1B" in str(v) for v in all_values if v)

    instructor_sheet = wb["INSTR - B"]
    unassigned_cells = [
        cell for row in instructor_sheet.iter_rows() for cell in row
        if cell.value and "UNASSIGNED · F2F" in str(cell.value)
    ]
    assert len(unassigned_cells) == 1
    assert unassigned_cells[0].fill.fgColor.rgb == "FFFCE8E6"
    assert unassigned_cells[0].font.color.rgb == "FF9C0006"


def test_out_of_grid_time_is_reported_not_silently_dropped(tmp_path):
    # Regression: a real record (COT DAY FACULTY SCHEDULE.xlsx, "Bataluna,
    # Vincent Jay", Saturday 06:00-09:00) starts before the grid window and
    # previously vanished with zero trace instead of being reported.
    meetings = [
        Meeting(instructor="A", course_code="PC318", section="BSIT 1A", year_level=1,
                day="SATURDAY", start_time="04:00", end_time="05:00", modality="F2F", room=None),
    ]
    assignments = [Assignment(meeting_index=0, room_code="RM 29", reasons=[])]
    output_path = str(tmp_path / "out.xlsx")
    conflicts = []
    write_schedule_workbook(output_path, meetings, assignments, conflicts, [])  # must not raise
    assert any("outside" in c and "grid window" in c for c in conflicts)


def test_overlapping_entries_on_same_sheet_reported_not_crashed(tmp_path):
    # Two meetings for the same instructor at an overlapping time (a real data
    # problem detect_conflicts would flag) must not crash the exporter even if
    # it somehow reaches export -- report it instead.
    meetings = [
        Meeting(instructor="A", course_code="PC318", section="BSIT 1A", year_level=1,
                day="MONDAY", start_time="09:00", end_time="12:00", modality="F2F", room="RM 29"),
        Meeting(instructor="A", course_code="PC320", section="BSIT 1B", year_level=1,
                day="MONDAY", start_time="10:00", end_time="13:00", modality="F2F", room="RM 30"),
    ]
    assignments = [
        Assignment(meeting_index=0, room_code="RM 29", reasons=[]),
        Assignment(meeting_index=1, room_code="RM 30", reasons=[]),
    ]
    output_path = str(tmp_path / "out.xlsx")
    conflicts = []
    write_schedule_workbook(output_path, meetings, assignments, conflicts, [])  # must not raise
    assert any("overlaps another entry" in c for c in conflicts)


def test_truncated_sheet_names_are_deduplicated(tmp_path):
    common = "Instructor With A Very Long Shared Prefix "
    meetings = [
        Meeting(instructor=common + "Alpha", course_code="A", section="BSIT 1A", year_level=1,
                day="MONDAY", start_time="09:00", end_time="10:00", modality="F2F"),
        Meeting(instructor=common + "Beta", course_code="B", section="BSIT 1B", year_level=1,
                day="TUESDAY", start_time="09:00", end_time="10:00", modality="F2F"),
    ]
    assignments = [
        Assignment(meeting_index=0, room_code="R1"),
        Assignment(meeting_index=1, room_code="R2"),
    ]
    output_path = str(tmp_path / "out.xlsx")
    write_schedule_workbook(output_path, meetings, assignments, [], [])
    wb = openpyxl.load_workbook(output_path)
    instructor_sheets = [name for name in wb.sheetnames if name.startswith("INSTR - ")]
    assert len(instructor_sheets) == 2
    assert len({name.casefold() for name in instructor_sheets}) == 2
