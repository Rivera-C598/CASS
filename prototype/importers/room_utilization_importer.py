from pathlib import Path

import openpyxl
from prototype.parsing.block_scanner import scan_blocks


def parse_room_utilization_workbook(path: str) -> list[dict]:
    """Parse DAY and NIGHT CLASS ROOM UTILIZATION.xlsx into raw records. Intended
    for cross-validation against the faculty-derived meetings (design doc §8) --
    NOT as a source of room capability data, which does not exist in any real
    workbook (capacity/type/resources must be hand-authored, design doc §6).

    Note: this MVP slice builds the extraction only -- nothing in the pipeline
    (validator, solver, CLI) consumes these records yet to perform an actual
    comparison against faculty-derived Meetings. That comparison logic is
    deferred to a later task; this importer exists now so the parser is proven
    against a third real file shape and the records are ready when that task
    is added."""
    wb = openpyxl.load_workbook(path, data_only=True)
    records = []
    for sheet_name in wb.sheetnames:
        ws = wb[sheet_name]
        for block in scan_blocks(ws):
            if not block.course_field and not block.suspect:
                continue
            records.append({
                # .strip() because this must eventually exact-match hand-authored
                # rooms.json room_code strings (Task 10) for cross-validation to
                # mean anything -- unlike course/section/room fields above, a
                # sheet tab name isn't guaranteed clean by convention.
                "room_code": sheet_name.strip(),
                "course_code": (block.course_field or "").lstrip("-").strip(),
                "section": block.section_field,
                "modality_field": block.room_field,  # may hold "Alternative Learning Modality ..."
                "day": block.day,
                "start_time": block.start_time,
                "end_time": block.end_time,
                "suspect": block.suspect,
                "source_workbook": Path(path).name,
                "source_sheet": sheet_name,
                "source_cell": block.source_cell,
            })
    return records
