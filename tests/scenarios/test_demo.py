import openpyxl

from prototype.demo import create_demo_workspace


def test_demo_generates_optimal_room_schedule(tmp_path):
    output_path = create_demo_workspace(tmp_path / "demo")
    workbook = openpyxl.load_workbook(output_path, data_only=True)
    assert "ROOM - COMLAB 1" in workbook.sheetnames
    assert "ROOM - RM 101" in workbook.sheetnames
    assert "ROOM - DRAFT LAB" in workbook.sheetnames
    summary = [cell.value for cell in workbook["SUMMARY"]["A"] if cell.value]
    assert "Meetings processed: 5" in summary
    assert "Assigned: 4" in summary
    assert "Unsatisfied: 0" in summary
    assert "Solver status: OPTIMAL" in summary
    assert "Optimal: YES" in summary
    instructor_values = [
        cell.value for row in workbook["INSTR - Instructor Alpha"].iter_rows() for cell in row
        if cell.value
    ]
    assert any(str(value).endswith("ONLINE") for value in instructor_values)
