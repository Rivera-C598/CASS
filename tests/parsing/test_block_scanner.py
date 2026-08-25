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


def test_scan_blocks_irregular_grid_finds_both_blocks():
    ws = _make_irregular_grid_workbook()
    blocks = scan_blocks(ws)
    assert len(blocks) == 2
    starts = sorted(b.start_time for b in blocks)
    assert starts == ["07:00", "17:30"]
    for b in blocks:
        assert b.day == "SATURDAY"
