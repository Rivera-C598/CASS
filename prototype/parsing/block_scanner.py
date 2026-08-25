import re
from dataclasses import dataclass

DAY_NAMES = {"MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY"}
TIME_RANGE_PATTERN = re.compile(r"(\d{1,2}:\d{2})\s*-\s*(\d{1,2}:\d{2})")


@dataclass
class RawBlock:
    day: str
    start_time: str
    end_time: str
    course_field: str | None
    section_field: str | None
    room_field: str | None


def find_day_columns(worksheet) -> dict[int, str]:
    """Scan every cell for a literal day name; return {column_index: DAY_NAME}.
    Self-configuring: works whether the header row is at row 15, row 21, or row 57,
    and whether there are one or two separate header rows in the same sheet."""
    day_columns: dict[int, str] = {}
    for row in worksheet.iter_rows():
        for cell in row:
            if isinstance(cell.value, str):
                candidate = cell.value.strip().upper()
                if candidate in DAY_NAMES:
                    day_columns[cell.column] = candidate
    return day_columns


def scan_blocks(worksheet) -> list[RawBlock]:
    """Anchor-based scan: find every cell matching an HH:MM - HH:MM time range in a
    day-mapped column, then read course/section/room from the 3/2/1 rows directly
    above it. Works regardless of how many rows separate one block from the next --
    real workbooks do not keep that spacing consistent (confirmed against both the
    day and night faculty workbooks during design; see plan Task 8)."""
    day_columns = find_day_columns(worksheet)
    blocks: list[RawBlock] = []
    for row in worksheet.iter_rows():
        for cell in row:
            if cell.column not in day_columns:
                continue
            if not isinstance(cell.value, str):
                continue
            match = TIME_RANGE_PATTERN.search(cell.value)
            if not match:
                continue
            r, c = cell.row, cell.column
            course = worksheet.cell(row=r - 3, column=c).value
            section = worksheet.cell(row=r - 2, column=c).value
            room = worksheet.cell(row=r - 1, column=c).value
            blocks.append(RawBlock(
                day=day_columns[c],
                start_time=match.group(1).zfill(5),
                end_time=match.group(2).zfill(5),
                course_field=str(course).strip() if course else None,
                section_field=str(section).strip() if section else None,
                room_field=str(room).strip() if room else None,
            ))
    return blocks
