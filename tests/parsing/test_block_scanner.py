import openpyxl
from prototype.parsing.block_scanner import find_day_columns, scan_blocks


def _make_fixed_grid_workbook():
    wb = openpyxl.Workbook()
    ws = wb.active
    ws["B21"] = "TIME"
    ws["C21"] = "Monday"
    ws["D21"] = "Tuesday"
    ws["C22"] = "-PATHFit 2"
    ws["C23"] = "BIT COMP - 2C 26"
    ws["C24"] = "Kadasig Gym 4"
    ws["C25"] = "07:00 - 09:00"
    return ws


def _make_irregular_grid_workbook():
    wb = openpyxl.Workbook()
    ws = wb.active
    ws["H21"] = "Saturday"
    ws["I21"] = "Sunday"
    # first block starts at row 26 (not a fixed offset from row 21)
    ws["H26"] = "-PATHFit 1"
    ws["H27"] = "BSMX 1A N - 26"
    ws["H28"] = "Kadasig Gym 2"
    ws["H29"] = "07:00 - 09:00"
    # second block starts at row 68 -- a different, irregular spacing from the first
    ws["H68"] = "-PATHFit 1"
    ws["H69"] = "BIT COMP - 1C N 26"
    ws["H70"] = "Kadasig Gym 1"
    ws["H71"] = "17:30 - 19:30"
    return ws


def _make_match_too_near_top_workbook():
    wb = openpyxl.Workbook()
    ws = wb.active
    # header and time-range match both near the very top of the sheet, so
    # r - 3 goes negative (row 2 - 3 = -1) for this match.
    ws["C1"] = "Monday"
    ws["C2"] = "07:00 - 09:00"
    return ws


def _make_variable_block_height_workbook():
    wb = openpyxl.Workbook()
    ws = wb.active
    ws["C21"] = "Monday"
    ws["D21"] = "Tuesday"
    # Column C: one normal, well-formed 4-row block (control case).
    ws["C24"] = "-PATHFit 2"
    ws["C25"] = "BIT COMP - 2C 26"
    ws["C26"] = "Kadasig Gym 4"
    ws["C27"] = "07:00 - 09:00"
    # Column D: a normal 4-row block first...
    ws["D24"] = "-PATHFit 1"
    ws["D25"] = "BIT COMP - 2C 26"
    ws["D26"] = "Kadasig Gym 4"
    ws["D27"] = "08:00 - 10:00"
    # ...then a real-world-style 3-row block right after it (no room row --
    # the class is actually ALM/online). Because scan_blocks always reads
    # r-3/r-2/r-1, it walks one row too far up and lands on the PRECEDING
    # block's own time-range cell (D27), exactly 3 rows above this match.
    ws["D28"] = "-PATHFit ONLINE"
    ws["D29"] = "BSED-ENGL 3A N"
    ws["D30"] = "10:00 - 12:00"
    return ws


def test_find_day_columns_reads_header_text_anywhere_in_sheet():
    ws = _make_fixed_grid_workbook()
    assert find_day_columns(ws) == {3: "MONDAY", 4: "TUESDAY"}


def test_scan_blocks_fixed_grid():
    ws = _make_fixed_grid_workbook()
    blocks = scan_blocks(ws)
    assert len(blocks) == 1
    b = blocks[0]
    assert b.day == "MONDAY"
    assert b.start_time == "07:00"
    assert b.end_time == "09:00"
    assert b.course_field == "-PATHFit 2"
    assert b.section_field == "BIT COMP - 2C 26"
    assert b.room_field == "Kadasig Gym 4"
    assert b.suspect is False
    assert b.source_cell == "C25"


def test_scan_blocks_irregular_grid_finds_both_blocks():
    ws = _make_irregular_grid_workbook()
    blocks = scan_blocks(ws)
    assert len(blocks) == 2
    starts = sorted(b.start_time for b in blocks)
    assert starts == ["07:00", "17:30"]
    for b in blocks:
        assert b.day == "SATURDAY"


def test_scan_blocks_match_too_near_top_is_skipped_not_raised():
    ws = _make_match_too_near_top_workbook()
    # Must not raise ValueError from openpyxl for a negative row index.
    blocks = scan_blocks(ws)
    assert blocks == []


def test_scan_blocks_marks_variable_height_misalignment_as_suspect():
    ws = _make_variable_block_height_workbook()
    blocks = scan_blocks(ws)
    assert len(blocks) == 3

    control = next(b for b in blocks if b.day == "MONDAY")
    assert control.suspect is False

    tuesday_blocks = sorted(
        (b for b in blocks if b.day == "TUESDAY"), key=lambda b: b.start_time
    )
    assert len(tuesday_blocks) == 2

    normal_block = tuesday_blocks[0]
    assert normal_block.start_time == "08:00"
    assert normal_block.suspect is False
    assert normal_block.course_field == "-PATHFit 1"

    misaligned_block = tuesday_blocks[1]
    assert misaligned_block.start_time == "10:00"
    assert misaligned_block.suspect is True
    # The anchor walked onto the preceding block's own time-range cell.
    assert misaligned_block.course_field == "08:00 - 10:00"


def test_scan_blocks_marks_implausible_hour_as_suspect():
    wb = openpyxl.Workbook()
    ws = wb.active
    ws["C21"] = "Monday"
    ws["C24"] = "-PATHFit 2"
    ws["C25"] = "BIT COMP - 2C 26"
    ws["C26"] = "Kadasig Gym 4"
    ws["C27"] = "01:00 - 02:00"
    blocks = scan_blocks(ws)
    assert len(blocks) == 1
    assert blocks[0].suspect is True
