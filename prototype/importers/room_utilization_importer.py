import openpyxl
from prototype.parsing.block_scanner import scan_blocks


def parse_room_utilization_workbook(path: str) -> list[dict]:
    """Parse DAY and NIGHT CLASS ROOM UTILIZATION.xlsx. Used only for
    cross-validation against the faculty-derived meetings (design doc §8) --
    NOT as a source of room capability data, which does not exist in any real
    workbook (capacity/type/resources must be hand-authored, design doc §6)."""
    wb = openpyxl.load_workbook(path, data_only=True)
    records = []
    for sheet_name in wb.sheetnames:
        ws = wb[sheet_name]
        for block in scan_blocks(ws):
            if not block.course_field and not block.suspect:
                continue
            records.append({
                "room_code": sheet_name,
                "course_code": (block.course_field or "").lstrip("-").strip(),
                "section": block.section_field,
                "modality_field": block.room_field,  # may hold "Alternative Learning Modality ..."
                "day": block.day,
                "start_time": block.start_time,
                "end_time": block.end_time,
                "suspect": block.suspect,
            })
    return records
