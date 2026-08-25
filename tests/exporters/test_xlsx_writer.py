import openpyxl
from prototype.models import Meeting
from prototype.solver.room_allocator import Assignment
from prototype.exporters.xlsx_writer import write_schedule_workbook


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

    room_sheet = wb["ROOM - COMLAB 1"]
    assert room_sheet["B1"].value == "Monday"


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
