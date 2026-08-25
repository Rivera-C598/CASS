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
    suspect: bool = False
    source_cell: str | None = None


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
    day and night faculty workbooks during design; see plan Task 8).

    A match within 3 rows of the sheet's top is skipped (no valid course/section/room
    read is possible). Each returned RawBlock also carries a `suspect` flag, set when
    the read looks corrupted by real-world variable block height -- e.g. an ALM/online
    class with no room row shifts everything above it by one row, which can make the
    fixed -3/-2/-1 offsets land on a neighboring block's own time-range text instead
    (confirmed against the real room-utilization workbook, ~2.5% of its blocks).
    Suspect blocks are never dropped here -- flagging, not discarding, is this
    project's principle (design doc §8); a downstream task decides what to do with them."""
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
            if r - 3 < 1:
                # Too close to the top of the sheet for a valid course/section/room
                # read -- skip this match rather than let openpyxl raise ValueError.
                continue
            course = worksheet.cell(row=r - 3, column=c).value
            section = worksheet.cell(row=r - 2, column=c).value
            room = worksheet.cell(row=r - 1, column=c).value
            course_field = str(course).strip() if course else None
            section_field = str(section).strip() if section else None
            room_field = str(room).strip() if room else None

            start_time = match.group(1).zfill(5)
            end_time = match.group(2).zfill(5)
            start_hour = int(start_time.split(":")[0])
            end_hour = int(end_time.split(":")[0])

            # Real workbooks have variable block height (e.g. an ALM/online class
            # has no room row, only 3 rows instead of 4). That shifts every field
            # above it by one row, so the fixed -3/-2/-1 offsets can silently read
            # the wrong cells -- including a neighboring block's own time-range
            # text. Flag both symptoms as suspect rather than dropping the block.
            suspect = start_hour < 5 or start_hour > 23 or end_hour < 5 or end_hour > 23
            if not suspect:
                for field in (course_field, section_field, room_field):
                    if field and TIME_RANGE_PATTERN.search(field):
                        suspect = True
                        break

            blocks.append(RawBlock(
                day=day_columns[c],
                start_time=start_time,
                end_time=end_time,
                course_field=course_field,
                section_field=section_field,
                room_field=room_field,
                suspect=suspect,
                source_cell=cell.coordinate,
            ))
    return blocks
