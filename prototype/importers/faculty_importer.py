from pathlib import Path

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
        # D15 is preferred over the sheet tab name when both exist. A few real
        # sheets have D15 and the tab name disagree (spelling variant, or a
        # suffix like " L." present in one but not the other) with no current
        # cross-check, so a caller filtering by instructor name (Task 11)
        # should expect the D15-derived name, not necessarily the Excel tab name.
        instructor = ws["D15"].value or sheet_name
        for block in scan_blocks(ws):
            if not block.course_field and not block.suspect:
                continue
            records.append({
                "instructor": str(instructor).strip(),
                "course_code": (block.course_field or "").lstrip("-").strip(),
                "section": block.section_field,
                "room_field": block.room_field,
                "day": block.day,
                "start_time": block.start_time,
                "end_time": block.end_time,
                "suspect": block.suspect,
                "source_workbook": Path(path).name,
                "source_sheet": sheet_name,
                "source_cell": block.source_cell,
            })
    return records
