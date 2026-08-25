import openpyxl
from prototype.parsing.block_scanner import scan_blocks


def parse_faculty_workbook(path: str) -> list[dict]:
    """Parse a COT DAY or NIGHT FACULTY SCHEDULE.xlsx workbook into raw meeting
    records, one dict per class meeting found. One implementation covers both
    formats because it shares the anchor-based block scanner rather than
    assuming a fixed row layout (see plan Task 3)."""
    wb = openpyxl.load_workbook(path, data_only=True)
    records = []
    for sheet_name in wb.sheetnames:
        ws = wb[sheet_name]
        instructor = ws["D15"].value or sheet_name
        for block in scan_blocks(ws):
            if not block.course_field:
                continue
            records.append({
                "instructor": str(instructor).strip(),
                "course_code": block.course_field.lstrip("-").strip(),
                "section": block.section_field,
                "room_field": block.room_field,
                "day": block.day,
                "start_time": block.start_time,
                "end_time": block.end_time,
                "suspect": block.suspect,
            })
    return records
