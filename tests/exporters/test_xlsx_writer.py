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
