# CASS MVP (Phase 0-4 Merged) Implementation Plan

> **Execution status:** Complete. The unchecked task boxes below are retained as the historical
> TDD execution recipe; current operator instructions and verified commands live in `README.md`.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Given real university faculty-schedule workbooks (or a hand-authored test subset), automatically allocate the best classroom/COMLAB/specialized-lab to each fixed class meeting — respecting capacity, resource requirements, first-year COMLAB priority, and the Friday-online policy — and export the result as `CASS_FINAL_SCHEDULE.xlsx`.

**Architecture:** Pure Python package (`prototype/`), no UI/DB. Pipeline: xlsx import → canonical normalize → validate → OR-Tools CP-SAT room allocator → xlsx export. All logic is unit-testable independent of any file I/O; the CLI (`prototype/cli.py`) is the only place that touches disk paths end-to-end.

**Tech Stack:** Python, OR-Tools CP-SAT, pandas (not directly used yet — openpyxl covers import needs), openpyxl (import), xlsxwriter (export), Pydantic (schemas), pytest (tests).

**Governing spec:** `docs/specs/2026-08-25-cass-mvp-design.md` — read it first if anything below is ambiguous.

**A note on test-tree layout:** the parent spec's repo-structure sketch (`tests/{importers,constraints,scenarios,solver}`) is a starting guideline, not a strict boundary. This plan mirrors the source tree one-for-one instead (`tests/parsing/`, `tests/normalizers/`, `tests/inputs/`, `tests/validators/`, `tests/solver/`, `tests/exporters/`, `tests/importers/`, `tests/scenarios/`) — clearer for an engineer with zero context, each test file sits next to the module it tests.

**A note on the importer design:** the spec assumed day-faculty and night-faculty workbooks would need separate parsers (doc §45). Direct inspection of both real files (done during planning, see Task 8) found the day file uses a clean fixed 4-row-per-hour grid, but the night file's grid is NOT uniformly spaced — blocks start at irregular row offsets. However, in every block (in both files), the *relative* structure is constant: the actual `"HH:MM - HH:MM"` time text always sits exactly 3 rows below the course-code cell, 2 below the section cell, 1 below the room cell, regardless of which absolute row the block starts at. So instead of two fixed-offset parsers, this plan builds **one shared anchor-based scanner** (Task 3) that finds every time-range cell and reads course/section/room from fixed relative offsets above it — robust to both files' layouts, and to the room-utilization file's layout too, with a single implementation. This is a simplification discovered during planning, not a deviation from the spec's intent (one canonical output shape from multiple formats, doc §45).

---

## Task 0: Project Scaffolding

**Files:**
- Create: `requirements.txt`
- Create: `pytest.ini`
- Create: `conftest.py`
- Create: `prototype/__init__.py`
- Create: `prototype/parsing/__init__.py`
- Create: `prototype/importers/__init__.py`
- Create: `prototype/normalizers/__init__.py`
- Create: `prototype/inputs/__init__.py`
- Create: `prototype/validators/__init__.py`
- Create: `prototype/solver/__init__.py`
- Create: `prototype/exporters/__init__.py`

- [ ] **Step 1: Create the package directories and empty `__init__.py` files**

```bash
mkdir -p prototype/parsing prototype/importers prototype/normalizers prototype/inputs prototype/validators prototype/solver prototype/exporters
mkdir -p tests/parsing tests/importers tests/normalizers tests/inputs tests/validators tests/solver tests/exporters tests/scenarios
touch prototype/__init__.py prototype/parsing/__init__.py prototype/importers/__init__.py prototype/normalizers/__init__.py prototype/inputs/__init__.py prototype/validators/__init__.py prototype/solver/__init__.py prototype/exporters/__init__.py
mkdir -p output sample-data/original sample-data/normalized
```

- [ ] **Step 2: Write `requirements.txt`**

```text
ortools>=9.9
pandas>=2.0
openpyxl>=3.1
xlsxwriter>=3.2
pydantic>=2.5
pytest>=8.0
```

- [ ] **Step 3: Write `conftest.py`** (repo root — makes `prototype` importable from `tests/` without an install step)

```python
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
```

- [ ] **Step 4: Write `pytest.ini`**

```ini
[pytest]
testpaths = tests
python_files = test_*.py
```

- [ ] **Step 5: Install dependencies and verify**

```bash
pip install -r requirements.txt
python -c "import ortools, pandas, openpyxl, xlsxwriter, pydantic; print('ok')"
```
Expected output: `ok`

- [ ] **Step 6: Commit**

```bash
git add requirements.txt pytest.ini conftest.py prototype/ tests/ output/ sample-data/
git commit -m "chore: project scaffolding"
```

---

## Task 1: Canonical Data Models

**Files:**
- Create: `prototype/models.py`
- Test: `tests/test_models.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_models.py
import pytest
from pydantic import ValidationError

from prototype.models import Meeting, Room, Section, CourseProfile


def test_meeting_requires_valid_day():
    with pytest.raises(ValidationError):
        Meeting(
            instructor="A", course_code="PC318", section="BSIT 3A", year_level=3,
            day="FUNDAY", start_time="09:00", end_time="12:00", modality="F2F", room="COT 29",
        )


def test_meeting_online_has_no_room():
    m = Meeting(
        instructor="A", course_code="AP6", section="BSIT 3A", year_level=3,
        day="FRIDAY", start_time="13:00", end_time="16:00", modality="ONLINE", room=None,
    )
    assert m.room is None


def test_room_type_and_resources():
    r = Room(room_code="COMLAB 1", building="COT", capacity=40, room_type="COMPUTER_LAB",
              resources={"computers": 40, "internet": True})
    assert r.resources["computers"] == 40


def test_section_defaults_headcount():
    s = Section(section_code="BSIT 3A")
    assert s.headcount == 40


def test_course_profile_defaults_to_not_needed():
    p = CourseProfile(course_code="UNKNOWN101")
    assert p.comlab_requirement == "NOT_NEEDED"
    assert p.specialized_requirement == "NOT_NEEDED"
    assert p.min_resources == {}
```

- [ ] **Step 2: Run test to verify it fails**

```bash
pytest tests/test_models.py -v
```
Expected: FAIL with `ModuleNotFoundError: No module named 'prototype.models'`

- [ ] **Step 3: Write `prototype/models.py`**

```python
from typing import Literal
from pydantic import BaseModel, Field

Day = Literal["MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY"]
Modality = Literal["F2F", "ONLINE", "ALM", "HYBRID"]
RoomType = Literal["CLASSROOM", "COMPUTER_LAB", "SPECIALIZED_LAB"]
ResourceLevel = Literal["REQUIRED", "STRONGLY_PREFERRED", "PREFERRED", "NOT_NEEDED"]


class Meeting(BaseModel):
    instructor: str
    course_code: str
    section: str
    year_level: int
    day: Day
    start_time: str
    end_time: str
    modality: Modality
    room: str | None = None


class Room(BaseModel):
    room_code: str
    building: str
    capacity: int
    room_type: RoomType
    resources: dict[str, int | bool] = Field(default_factory=dict)


class Section(BaseModel):
    section_code: str
    headcount: int = 40


class CourseProfile(BaseModel):
    course_code: str
    comlab_requirement: ResourceLevel = "NOT_NEEDED"
    specialized_resource: str | None = None
    specialized_requirement: ResourceLevel = "NOT_NEEDED"
    min_resources: dict[str, int] = Field(default_factory=dict)
```

- [ ] **Step 4: Run test to verify it passes**

```bash
pytest tests/test_models.py -v
```
Expected: 5 passed

- [ ] **Step 5: Commit**

```bash
git add prototype/models.py tests/test_models.py
git commit -m "feat: canonical Pydantic models"
```

---

## Task 2: Time Utilities

**Files:**
- Create: `prototype/time_utils.py`
- Test: `tests/test_time_utils.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_time_utils.py
from prototype.time_utils import to_minutes, duration_minutes


def test_to_minutes_monday_seven_am():
    assert to_minutes("MONDAY", "07:00") == 7 * 60


def test_to_minutes_tuesday_offset_by_a_day():
    assert to_minutes("TUESDAY", "07:00") == 1440 + 7 * 60


def test_duration_minutes():
    assert duration_minutes("09:00", "12:00") == 180
```

- [ ] **Step 2: Run test to verify it fails**

```bash
pytest tests/test_time_utils.py -v
```
Expected: FAIL with `ModuleNotFoundError: No module named 'prototype.time_utils'`

- [ ] **Step 3: Write `prototype/time_utils.py`**

```python
DAY_OFFSET = {
    "MONDAY": 0, "TUESDAY": 1, "WEDNESDAY": 2, "THURSDAY": 3,
    "FRIDAY": 4, "SATURDAY": 5, "SUNDAY": 6,
}


def to_minutes(day: str, hhmm: str) -> int:
    """Absolute minute offset from Monday 00:00, for use as a CP-SAT interval coordinate."""
    hours, minutes = map(int, hhmm.split(":"))
    return DAY_OFFSET[day] * 1440 + hours * 60 + minutes


def duration_minutes(start_time: str, end_time: str) -> int:
    sh, sm = map(int, start_time.split(":"))
    eh, em = map(int, end_time.split(":"))
    return (eh * 60 + em) - (sh * 60 + sm)
```

- [ ] **Step 4: Run test to verify it passes**

```bash
pytest tests/test_time_utils.py -v
```
Expected: 3 passed

- [ ] **Step 5: Commit**

```bash
git add prototype/time_utils.py tests/test_time_utils.py
git commit -m "feat: time utilities for CP-SAT interval coordinates"
```

---

## Task 3: Shared Anchor-Based Block Scanner

**Files:**
- Create: `prototype/parsing/block_scanner.py`
- Test: `tests/parsing/test_block_scanner.py`

- [ ] **Step 1: Write the failing test** (builds two synthetic in-memory workbooks: one with a clean fixed-step grid like the day file, one with irregular block spacing like the night file — proves the anchor approach handles both without knowing which layout it's looking at)

```python
# tests/parsing/test_block_scanner.py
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
```

- [ ] **Step 2: Run test to verify it fails**

```bash
pytest tests/parsing/test_block_scanner.py -v
```
Expected: FAIL with `ModuleNotFoundError: No module named 'prototype.parsing.block_scanner'`

- [ ] **Step 3: Write `prototype/parsing/block_scanner.py`**

```python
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
```

- [ ] **Step 4: Run test to verify it passes**

```bash
pytest tests/parsing/test_block_scanner.py -v
```
Expected: 3 passed

- [ ] **Step 5: Commit**

```bash
git add prototype/parsing/ tests/parsing/
git commit -m "feat: anchor-based block scanner for faculty/room workbooks"
```

**AMENDMENT (added after code review, before Task 4 started):** review ran `scan_blocks` against the real room-utilization workbook and found two real gaps: (1) `worksheet.cell(row=r-3, ...)` crashes if a match falls within 3 rows of the sheet's top; (2) real variable block height (a class with no room row is 3 rows tall instead of 4) shifts neighboring columns out of alignment, making the fixed `-3/-2/-1` offsets silently read the wrong cells for ~2.5% of that file's blocks -- confirmed on real data, not hypothetical. Fix, applied as a follow-up commit:
- In `scan_blocks`, before reading `r-3/r-2/r-1`: `if r - 3 < 1: continue` (skip the match, no RawBlock produced, no crash).
- Add `suspect: bool = False` to `RawBlock`. Set `suspect=True` (block is still appended, never dropped) when either the parsed start/end hour falls outside 5-23, or any non-None field among course_field/section_field/room_field itself matches `TIME_RANGE_PATTERN` (signals the read landed on a neighboring block's own time cell).
- Three additional tests cover this: a near-top match is skipped not crashed; a synthetic variable-height-misalignment fixture is marked suspect; an implausible-hour fixture is marked suspect. Total test count after this amendment is 6, not 3.
- Commit message used: `"Guard block_scanner against near-top crashes and flag row-shifted blocks as suspect"`.

This `suspect` flag is load-bearing for Tasks 7, 8, and 9 below -- it must be threaded through the raw record dict (Task 8/9) and checked in `build_meeting` (Task 7) or misaligned real data silently produces wrong Meetings instead of being rejected. See the amendments on those tasks.

---

## Task 4: Modality Inference

**Files:**
- Create: `prototype/normalizers/modality.py`
- Test: `tests/normalizers/test_modality.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/normalizers/test_modality.py
from prototype.normalizers.modality import infer_modality


def test_plain_room_code_is_f2f():
    modality, room = infer_modality("Rm. 29")
    assert modality == "F2F"
    assert room == "Rm. 29"


def test_alm_text_is_online_with_no_room():
    modality, room = infer_modality("Alternative Learning Modality CME 5")
    assert modality == "ALM"
    assert room is None


def test_alm_text_case_insensitive():
    modality, room = infer_modality("alternative learning modality room 5")
    assert modality == "ALM"
    assert room is None


def test_missing_room_field_defaults_f2f_with_no_room():
    modality, room = infer_modality(None)
    assert modality == "F2F"
    assert room is None
```

- [ ] **Step 2: Run test to verify it fails**

```bash
pytest tests/normalizers/test_modality.py -v
```
Expected: FAIL with `ModuleNotFoundError: No module named 'prototype.normalizers.modality'`

- [ ] **Step 3: Write `prototype/normalizers/modality.py`**

```python
import re

ALM_PATTERN = re.compile(r"alternative learning modality", re.IGNORECASE)


def infer_modality(room_field: str | None) -> tuple[str, str | None]:
    """Real room-utilization workbooks embed modality inline in the room-field text
    (e.g. "Alternative Learning Modality CME 5" instead of a room code) rather than
    using a dedicated modality column. This decodes that convention.
    A missing room field is treated as F2F/no-room -- the validator flags it as a
    missing-field finding rather than this function guessing a modality."""
    if not room_field or not room_field.strip():
        return "F2F", None
    if ALM_PATTERN.search(room_field):
        return "ALM", None
    return "F2F", room_field.strip()
```

- [ ] **Step 4: Run test to verify it passes**

```bash
pytest tests/normalizers/test_modality.py -v
```
Expected: 4 passed

- [ ] **Step 5: Commit**

```bash
git add prototype/normalizers/modality.py tests/normalizers/test_modality.py
git commit -m "feat: modality inference from room-field text"
```

---

## Task 5: Year-Level Parsing

**Files:**
- Create: `prototype/normalizers/year_level.py`
- Test: `tests/normalizers/test_year_level.py`

- [ ] **Step 1: Write the failing test** (both real orderings observed in the data: "PROGRAM - 2C 26" and "PROGRAM 2A - 26")

```python
# tests/normalizers/test_year_level.py
from prototype.normalizers.year_level import parse_year_level


def test_year_before_dash():
    assert parse_year_level("BIT COMP - 2C 26") == 2


def test_year_after_program_before_dash():
    assert parse_year_level("BSTM 2A - 26") == 2


def test_first_year_section():
    assert parse_year_level("BIT COMP - 1B 26") == 1


def test_unparseable_section_returns_none():
    assert parse_year_level("SOME WEIRD LABEL") is None
```

- [ ] **Step 2: Run test to verify it fails**

```bash
pytest tests/normalizers/test_year_level.py -v
```
Expected: FAIL with `ModuleNotFoundError: No module named 'prototype.normalizers.year_level'`

- [ ] **Step 3: Write `prototype/normalizers/year_level.py`**

```python
import re

# Matches a digit immediately followed by a section letter, e.g. "2C" in
# "BIT COMP - 2C 26" or "2A" in "BSTM 2A - 26". Real section codes use both
# orderings (dash-before-year and dash-after-year) so this deliberately does
# not anchor on the dash.
YEAR_LEVEL_PATTERN = re.compile(r"(\d)[A-Z]")


def parse_year_level(section_code: str) -> int | None:
    match = YEAR_LEVEL_PATTERN.search(section_code)
    if match:
        return int(match.group(1))
    return None
```

- [ ] **Step 4: Run test to verify it passes**

```bash
pytest tests/normalizers/test_year_level.py -v
```
Expected: 4 passed

- [ ] **Step 5: Commit**

```bash
git add prototype/normalizers/year_level.py tests/normalizers/test_year_level.py
git commit -m "feat: year-level parser from section code"
```

---

## Task 6: Friday-Online Guard

**Files:**
- Create: `prototype/normalizers/friday_guard.py`
- Test: `tests/normalizers/test_friday_guard.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/normalizers/test_friday_guard.py
from prototype.models import Meeting
from prototype.normalizers.friday_guard import apply_friday_guard


def test_friday_meeting_becomes_online_with_no_room():
    m = Meeting(instructor="A", course_code="AP6", section="BSIT 3A", year_level=3,
                day="FRIDAY", start_time="13:00", end_time="16:00", modality="F2F", room="COMLAB 1")
    result = apply_friday_guard(m)
    assert result.modality == "ONLINE"
    assert result.room is None


def test_non_friday_meeting_is_unchanged():
    m = Meeting(instructor="A", course_code="AP6", section="BSIT 3A", year_level=3,
                day="MONDAY", start_time="13:00", end_time="16:00", modality="F2F", room="COMLAB 1")
    result = apply_friday_guard(m)
    assert result.modality == "F2F"
    assert result.room == "COMLAB 1"
```

- [ ] **Step 2: Run test to verify it fails**

```bash
pytest tests/normalizers/test_friday_guard.py -v
```
Expected: FAIL with `ModuleNotFoundError: No module named 'prototype.normalizers.friday_guard'`

- [ ] **Step 3: Write `prototype/normalizers/friday_guard.py`**

```python
from prototype.models import Meeting


def apply_friday_guard(meeting: Meeting) -> Meeting:
    """A currently-active real university policy: Friday classes are online-only,
    no physical room needed (design doc §8b). This is a single hardcoded guard,
    not the general Policy Engine (doc Phase 5) -- no toggle, no reversibility,
    no scope/date-range targeting. It exists because the policy is real and active
    today. Applied after modality inference, before validation/solving, so the
    solver never attempts to allocate a room for a Friday meeting."""
    if meeting.day == "FRIDAY":
        return meeting.model_copy(update={"modality": "ONLINE", "room": None})
    return meeting
```

- [ ] **Step 4: Run test to verify it passes**

```bash
pytest tests/normalizers/test_friday_guard.py -v
```
Expected: 2 passed

- [ ] **Step 5: Commit**

```bash
git add prototype/normalizers/friday_guard.py tests/normalizers/test_friday_guard.py
git commit -m "feat: Friday-online policy guard"
```

---

## Task 7: Assemble Raw Records into Canonical Meetings

**Files:**
- Create: `prototype/normalizers/build_meetings.py`
- Test: `tests/normalizers/test_build_meetings.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/normalizers/test_build_meetings.py
from prototype.normalizers.build_meetings import build_meeting, build_meetings


def _raw(**overrides):
    base = {
        "instructor": "Alfoja, Kevin",
        "course_code": "PATHFit 2",
        "section": "BIT COMP - 2C 26",
        "room_field": "Kadasig Gym 4",
        "day": "MONDAY",
        "start_time": "07:00",
        "end_time": "09:00",
    }
    base.update(overrides)
    return base


def test_build_meeting_happy_path():
    m = build_meeting(_raw())
    assert m.instructor == "Alfoja, Kevin"
    assert m.year_level == 2
    assert m.modality == "F2F"
    assert m.room == "Kadasig Gym 4"


def test_build_meeting_applies_friday_guard():
    m = build_meeting(_raw(day="FRIDAY"))
    assert m.modality == "ONLINE"
    assert m.room is None


def test_build_meeting_infers_alm_modality():
    m = build_meeting(_raw(room_field="Alternative Learning Modality CME 5"))
    assert m.modality == "ALM"
    assert m.room is None


def test_build_meeting_returns_none_for_missing_section():
    assert build_meeting(_raw(section="")) is None


def test_build_meeting_returns_none_for_unparseable_section():
    assert build_meeting(_raw(section="NO YEAR HERE")) is None


def test_build_meetings_splits_good_and_rejected():
    raw_records = [_raw(), _raw(section="NO YEAR HERE")]
    meetings, rejected = build_meetings(raw_records)
    assert len(meetings) == 1
    assert len(rejected) == 1
    assert rejected[0]["section"] == "NO YEAR HERE"


def test_build_meeting_rejects_suspect_records_even_if_otherwise_valid():
    assert build_meeting(_raw(suspect=True)) is None


def test_build_meetings_routes_suspect_records_to_rejected():
    raw_records = [_raw(), _raw(suspect=True)]
    meetings, rejected = build_meetings(raw_records)
    assert len(meetings) == 1
    assert len(rejected) == 1
    assert rejected[0]["suspect"] is True
```

**AMENDMENT (added after a Task 5 code-review finding):** `block_scanner.py`'s `RawBlock.suspect` flag (Task 3) exists because a misaligned real block can hand `parse_year_level` a course-code substring that coincidentally parses as a plausible-but-wrong year level (confirmed on real data, e.g. `"-PC 315L"` → `year_level=5` with no error). Checking only "section missing" / "year-level unparseable" is not enough to catch this. `build_meeting` must ALSO reject (return `None`) when `raw.get("suspect", False)` is truthy, as an explicit, separate check -- not folded into the year-level check -- so a suspect record is rejected even when its section/year-level would otherwise parse fine. Use `.get("suspect", False)` so records without the key (nothing sets it until Task 8 is updated below) are unaffected. The two tests above (`test_build_meeting_rejects_suspect_records_even_if_otherwise_valid`, `test_build_meetings_routes_suspect_records_to_rejected`) enforce this. Total test count for this task is 8, not 6.

- [ ] **Step 2: Run test to verify it fails**

```bash
pytest tests/normalizers/test_build_meetings.py -v
```
Expected: FAIL with `ModuleNotFoundError: No module named 'prototype.normalizers.build_meetings'`

- [ ] **Step 3: Write `prototype/normalizers/build_meetings.py`**

```python
from prototype.models import Meeting
from prototype.normalizers.modality import infer_modality
from prototype.normalizers.year_level import parse_year_level
from prototype.normalizers.friday_guard import apply_friday_guard


def build_meeting(raw: dict) -> Meeting | None:
    """Convert one raw importer record into a canonical Meeting.
    Returns None when the record can't be normalized (missing section, a
    section code that doesn't match the expected year-level pattern, or the
    scanner already flagged the block as suspect) -- the caller routes rejects
    to the validation report instead of crashing."""
    if not raw.get("section"):
        return None
    if raw.get("suspect", False):
        # The block scanner already decided this read looks corrupted by real-world
        # variable block height -- don't trust any of its fields, even if section/
        # year-level would otherwise parse without error (design doc §8, Task 3/5).
        return None
    year_level = parse_year_level(raw["section"])
    if year_level is None:
        return None
    modality, room = infer_modality(raw.get("room_field"))
    meeting = Meeting(
        instructor=raw["instructor"],
        course_code=raw["course_code"],
        section=raw["section"],
        year_level=year_level,
        day=raw["day"],
        start_time=raw["start_time"],
        end_time=raw["end_time"],
        modality=modality,
        room=room,
    )
    return apply_friday_guard(meeting)


def build_meetings(raw_records: list[dict]) -> tuple[list[Meeting], list[dict]]:
    """Returns (meetings, rejected_raw_records). Rejected records feed the
    CONFLICTS sheet as findings rather than aborting the import."""
    meetings: list[Meeting] = []
    rejected: list[dict] = []
    for raw in raw_records:
        meeting = build_meeting(raw)
        if meeting is None:
            rejected.append(raw)
        else:
            meetings.append(meeting)
    return meetings, rejected
```

- [ ] **Step 4: Run test to verify it passes**

```bash
pytest tests/normalizers/test_build_meetings.py -v
```
Expected: 8 passed

- [ ] **Step 5: Commit**

```bash
git add prototype/normalizers/build_meetings.py tests/normalizers/test_build_meetings.py
git commit -m "feat: assemble raw records into canonical Meetings, reject suspect blocks"
```

---

## Task 8: Faculty Workbook Importer (Day + Night, Real Data)

**Files:**
- Create: `prototype/importers/faculty_importer.py`
- Test: `tests/importers/test_faculty_importer.py`

- [ ] **Step 1: Write the failing test** — this is an integration test against the real files in `CASS-context-xlsx-data/`, asserting known values already confirmed by hand during design (see design doc §4). It does not hardcode a total meeting count (real data may contain quirks not yet fully audited) — only that parsing succeeds and specific known records are present.

```python
# tests/importers/test_faculty_importer.py
from pathlib import Path

from prototype.importers.faculty_importer import parse_faculty_workbook

DATA_DIR = Path(__file__).parent.parent.parent / "CASS-context-xlsx-data"


def test_day_workbook_parses_without_error():
    records = parse_faculty_workbook(str(DATA_DIR / "COT DAY FACULTY SCHEDULE.xlsx"))
    assert len(records) > 0


def test_day_workbook_contains_known_record():
    records = parse_faculty_workbook(str(DATA_DIR / "COT DAY FACULTY SCHEDULE.xlsx"))
    matches = [
        r for r in records
        if r["instructor"] == "Alfoja, Kevin"
        and r["day"] == "MONDAY"
        and r["start_time"] == "07:00"
    ]
    assert len(matches) == 1
    assert matches[0]["course_code"] == "PATHFit 2"
    assert matches[0]["section"] == "BIT COMP - 2C 26"
    assert matches[0]["room_field"] == "Kadasig Gym 4"


def test_night_workbook_parses_without_error():
    records = parse_faculty_workbook(str(DATA_DIR / "COT NIGHT FACULTY SCHEDULE.xlsx"))
    assert len(records) > 0


def test_night_workbook_contains_known_irregular_block():
    records = parse_faculty_workbook(str(DATA_DIR / "COT NIGHT FACULTY SCHEDULE.xlsx"))
    matches = [
        r for r in records
        if r["instructor"] == "Alfoja, Kevin"
        and r["day"] == "SATURDAY"
        and r["start_time"] == "17:30"
    ]
    assert len(matches) == 1
    assert matches[0]["section"] == "BIT COMP - 1C N 26"
    assert matches[0]["room_field"] == "Kadasig Gym 1"


def test_known_record_is_not_suspect():
    records = parse_faculty_workbook(str(DATA_DIR / "COT DAY FACULTY SCHEDULE.xlsx"))
    matches = [
        r for r in records
        if r["instructor"] == "Alfoja, Kevin" and r["day"] == "MONDAY" and r["start_time"] == "07:00"
    ]
    assert matches[0]["suspect"] is False


def test_record_carries_suspect_flag_from_scanner(tmp_path):
    # Unit-level proof that the importer copies block.suspect through, using a
    # synthetic workbook reproducing the real variable-block-height misalignment
    # (see block_scanner.py's suspect logic, Task 3/5) rather than relying on
    # locating a suspect real record by hand.
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws["D15"] = "Test Instructor"
    ws["C21"] = "Monday"
    # implausible hour (25:00 is unparseable as a real class time -- use an
    # out-of-range but regex-valid hour instead, e.g. "01:00", to trip the
    # suspect heuristic's hour-range check)
    ws["C22"] = "-SOMECOURSE"
    ws["C23"] = "BSIT 1A - 26"
    ws["C24"] = "RM 29"
    ws["C25"] = "01:00 - 04:00"
    path = tmp_path / "suspect_test.xlsx"
    wb.save(path)

    records = parse_faculty_workbook(str(path))
    assert len(records) == 1
    assert records[0]["suspect"] is True


def test_suspect_block_with_missing_course_field_is_not_dropped(tmp_path):
    # A suspect block whose course cell (r-3) is blank must still produce a
    # record -- the "flag anomalies, never silently discard" principle means
    # a suspect block has to reach build_meetings' rejected list, not vanish
    # because course_field happened to be None (see block_scanner.py docstring).
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws["D15"] = "Test Instructor"
    ws["C21"] = "Monday"
    # C22 (course cell) intentionally left blank -> course_field will be None
    ws["C23"] = "BSIT 1A - 26"
    ws["C24"] = "RM 29"
    # implausible hour (start_hour < 5) trips the suspect heuristic
    ws["C25"] = "01:00 - 04:00"
    path = tmp_path / "suspect_missing_course_test.xlsx"
    wb.save(path)

    records = parse_faculty_workbook(str(path))
    assert len(records) == 1
    assert records[0]["suspect"] is True
    assert records[0]["course_code"] == ""
```

- [ ] **Step 2: Run test to verify it fails**

```bash
pytest tests/importers/test_faculty_importer.py -v
```
Expected: FAIL with `ModuleNotFoundError: No module named 'prototype.importers.faculty_importer'`

- [ ] **Step 3: Write `prototype/importers/faculty_importer.py`**

```python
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
            })
    return records
```

**AMENDMENT (added after a Task 7 code-review finding):** the `"suspect": block.suspect` line is required, not optional decoration -- without it, every real record reaching `build_meeting` (Task 7) has the key absent, `raw.get("suspect", False)` silently defaults to `False`, and Task 7's entire suspect-rejection safety net becomes dead code for real data. This is why `test_record_carries_suspect_flag_from_scanner` and `test_known_record_is_not_suspect` above exist -- they fail if this line is missing.

**AMENDMENT (added after a Task 8 code-review finding):** the original `if not block.course_field: continue` guard ran *before* the record dict (and its `suspect` key) was ever built, so a suspect block with `course_field=None` -- a realistic corrupted/misaligned combination, confirmed possible by construction even though not currently present in the two real faculty files -- was silently dropped with zero trace, never reaching `build_meetings`' `rejected` list. This directly violated the "flag anomalies, never silently discard" principle from `block_scanner.py`'s own docstring. Fixed by changing the guard to `if not block.course_field and not block.suspect: continue` (a suspect block always produces a record, regardless of its course_field) and changing `block.course_field.lstrip("-").strip()` to `(block.course_field or "").lstrip("-").strip()` so building that record doesn't crash on `None.lstrip()`. This is safe downstream because `build_meeting` (Task 7) checks `raw.get("suspect")` and rejects before ever touching `course_code`. `test_suspect_block_with_missing_course_field_is_not_dropped` above exists to catch a regression here.

- [ ] **Step 4: Run test to verify it passes**

```bash
pytest tests/importers/test_faculty_importer.py -v
```
Expected: 7 passed

- [ ] **Step 5: Commit**

```bash
git add prototype/importers/faculty_importer.py tests/importers/test_faculty_importer.py
git commit -m "feat: faculty workbook importer for day and night schedules"
```

---

## Task 9: Room-Utilization Workbook Importer (Cross-Validation Only)

**Files:**
- Create: `prototype/importers/room_utilization_importer.py`
- Test: `tests/importers/test_room_utilization_importer.py`

- [ ] **Step 1: Write the failing test** (known values confirmed during design against `RM 29`, including the ALM/Friday case)

```python
# tests/importers/test_room_utilization_importer.py
from pathlib import Path

from prototype.importers.room_utilization_importer import parse_room_utilization_workbook

DATA_DIR = Path(__file__).parent.parent.parent / "CASS-context-xlsx-data"
WORKBOOK = str(DATA_DIR / "DAY and NIGHT CLASS ROOM UTILIZATION.xlsx")


def test_parses_without_error():
    records = parse_room_utilization_workbook(WORKBOOK)
    assert len(records) > 0


def test_known_monday_record_in_rm29():
    records = parse_room_utilization_workbook(WORKBOOK)
    matches = [
        r for r in records
        if r["room_code"] == "RM 29" and r["day"] == "MONDAY" and r["start_time"] == "09:00"
    ]
    assert len(matches) == 1
    assert matches[0]["course_code"] == "CompTech 213"
    assert matches[0]["section"] == "BIT COMP - 2A 26"


def test_friday_shows_alm_modality_text_in_rm29():
    records = parse_room_utilization_workbook(WORKBOOK)
    matches = [
        r for r in records
        if r["room_code"] == "RM 29" and r["day"] == "FRIDAY" and r["start_time"] == "09:00"
    ]
    assert len(matches) == 1
    assert "Alternative Learning Modality" in matches[0]["modality_field"]


def test_some_real_blocks_are_flagged_suspect():
    # This file has real variable-block-height misalignment (confirmed during
    # Task 3/5 review: ~2.5% of its blocks, from classes with no room row). This
    # test proves the importer actually surfaces that signal from real production
    # data, not just from a synthetic fixture.
    records = parse_room_utilization_workbook(WORKBOOK)
    suspect_count = sum(1 for r in records if r["suspect"])
    assert suspect_count > 0


def test_known_good_record_is_not_suspect():
    records = parse_room_utilization_workbook(WORKBOOK)
    matches = [
        r for r in records
        if r["room_code"] == "RM 29" and r["day"] == "MONDAY" and r["start_time"] == "09:00"
    ]
    assert matches[0]["suspect"] is False


def test_suspect_block_with_missing_course_field_is_not_dropped(tmp_path):
    # Same regression this project already found and fixed once in Task 8's
    # faculty importer: a suspect block whose course cell is blank must still
    # produce a record (with the suspect flag intact), not vanish silently.
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws["C21"] = "Monday"
    # C22 (course cell) intentionally left blank -> course_field will be None
    ws["C23"] = "BSIT 1A - 26"
    ws["C24"] = "RM 29"
    # implausible hour (start_hour < 5) trips the suspect heuristic
    ws["C25"] = "01:00 - 04:00"
    path = tmp_path / "room_util_suspect_missing_course_test.xlsx"
    wb.save(path)

    records = parse_room_utilization_workbook(str(path))
    assert len(records) == 1
    assert records[0]["suspect"] is True
    assert records[0]["course_code"] == ""
```

- [ ] **Step 2: Run test to verify it fails**

```bash
pytest tests/importers/test_room_utilization_importer.py -v
```
Expected: FAIL with `ModuleNotFoundError: No module named 'prototype.importers.room_utilization_importer'`

- [ ] **Step 3: Write `prototype/importers/room_utilization_importer.py`**

```python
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
```

**AMENDMENT (added after a Task 7 code-review finding, and folding in a Task 8 code-review fix pre-emptively):** `"suspect": block.suspect` must be copied through -- this file is where the suspect flag matters most in practice: real variable block height (Task 3/5) is confirmed present here at ~2.5% of blocks, unlike the faculty workbooks where it's 0%. `test_some_real_blocks_are_flagged_suspect` fails if this line is missing or wrong.

Additionally, the guard is `if not block.course_field and not block.suspect: continue` (not a bare `if not block.course_field: continue`), and course_code uses `(block.course_field or "")`, matching the fix applied to Task 8's faculty importer after review found the bare guard silently drops a suspect block whose course_field happens to be None -- before the record (and its suspect key) is ever built, defeating the whole point of the flag. Since this file has real, confirmed suspect blocks (unlike the faculty files, which had zero), building it with the corrected guard from the start avoids reproducing a bug already found and fixed once.

- [ ] **Step 4: Run test to verify it passes**

```bash
pytest tests/importers/test_room_utilization_importer.py -v
```
Expected: 6 passed

- [ ] **Step 5: Commit**

```bash
git add prototype/importers/room_utilization_importer.py tests/importers/test_room_utilization_importer.py
git commit -m "feat: room-utilization importer for cross-validation"
```

---

## Task 10: Hand-Authored Input Loaders (rooms, sections, course profiles)

**Files:**
- Create: `prototype/inputs/rooms.py`
- Create: `prototype/inputs/sections.py`
- Create: `prototype/inputs/course_profiles.py`
- Test: `tests/inputs/test_rooms.py`
- Test: `tests/inputs/test_sections.py`
- Test: `tests/inputs/test_course_profiles.py`

- [ ] **Step 1: Write the failing tests**

```python
# tests/inputs/test_rooms.py
import json
from prototype.inputs.rooms import load_rooms


def test_load_rooms(tmp_path):
    path = tmp_path / "rooms.json"
    path.write_text(json.dumps([
        {"room_code": "COMLAB 1", "building": "COT", "capacity": 40,
         "room_type": "COMPUTER_LAB", "resources": {"computers": 40, "internet": True}},
        {"room_code": "RM 29", "building": "COT", "capacity": 45, "room_type": "CLASSROOM"},
    ]))
    rooms = load_rooms(str(path))
    assert len(rooms) == 2
    assert rooms[0].room_code == "COMLAB 1"
    assert rooms[0].resources["computers"] == 40
    assert rooms[1].resources == {}
```

```python
# tests/inputs/test_sections.py
import json
from prototype.inputs.sections import load_sections, get_section


def test_load_sections_and_default_missing(tmp_path):
    path = tmp_path / "sections.json"
    path.write_text(json.dumps([{"section_code": "BSIT 3A", "headcount": 35}]))
    sections = load_sections(str(path))
    assert sections["BSIT 3A"].headcount == 35
    missing = get_section(sections, "BSIT 9Z")
    assert missing.headcount == 40
```

```python
# tests/inputs/test_course_profiles.py
import json
from prototype.inputs.course_profiles import load_course_profiles, get_course_profile


def test_load_course_profiles_and_default_missing(tmp_path):
    path = tmp_path / "course_profiles.json"
    path.write_text(json.dumps([
        {"course_code": "PC318", "comlab_requirement": "STRONGLY_PREFERRED"},
    ]))
    profiles = load_course_profiles(str(path))
    assert profiles["PC318"].comlab_requirement == "STRONGLY_PREFERRED"
    missing = get_course_profile(profiles, "UNKNOWN101")
    assert missing.comlab_requirement == "NOT_NEEDED"
    assert missing.specialized_requirement == "NOT_NEEDED"
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
pytest tests/inputs/ -v
```
Expected: FAIL with `ModuleNotFoundError` for each of `prototype.inputs.rooms`, `prototype.inputs.sections`, `prototype.inputs.course_profiles`

- [ ] **Step 3: Write `prototype/inputs/rooms.py`**

```python
import json
from prototype.models import Room


def load_rooms(path: str) -> list[Room]:
    with open(path, "r", encoding="utf-8") as f:
        raw = json.load(f)
    return [Room(**entry) for entry in raw]
```

- [ ] **Step 4: Write `prototype/inputs/sections.py`**

```python
import json
from prototype.models import Section

DEFAULT_HEADCOUNT = 40


def load_sections(path: str) -> dict[str, Section]:
    with open(path, "r", encoding="utf-8") as f:
        raw = json.load(f)
    return {entry["section_code"]: Section(**entry) for entry in raw}


def get_section(sections: dict[str, Section], section_code: str) -> Section:
    """Missing section -> safe default headcount (design doc §5)."""
    return sections.get(section_code, Section(section_code=section_code, headcount=DEFAULT_HEADCOUNT))
```

- [ ] **Step 5: Write `prototype/inputs/course_profiles.py`**

```python
import json
from prototype.models import CourseProfile


def load_course_profiles(path: str) -> dict[str, CourseProfile]:
    with open(path, "r", encoding="utf-8") as f:
        raw = json.load(f)
    return {entry["course_code"]: CourseProfile(**entry) for entry in raw}


def get_course_profile(profiles: dict[str, CourseProfile], course_code: str) -> CourseProfile:
    """Missing course -> safe default: general classroom only, no special
    requirement, no priority boost (design doc §5)."""
    return profiles.get(course_code, CourseProfile(course_code=course_code))
```

- [ ] **Step 6: Run tests to verify they pass**

```bash
pytest tests/inputs/ -v
```
Expected: 3 passed

- [ ] **Step 7: Commit**

```bash
git add prototype/inputs/rooms.py prototype/inputs/sections.py prototype/inputs/course_profiles.py tests/inputs/test_rooms.py tests/inputs/test_sections.py tests/inputs/test_course_profiles.py
git commit -m "feat: hand-authored room/section/course-profile loaders"
```

**AMENDMENT (added after code review):** `load_sections`/`load_course_profiles` originally built their dict via a plain dict comprehension, which silently lets a later duplicate key overwrite an earlier one -- a real risk since these files are hand-authored and typo-prone (design doc §6). Fixed by building the dict in a loop and raising `ValueError(f"{path}: duplicate section_code {code!r}")` (or `duplicate course_code`) on collision. Two regression tests added per file: one confirming `get_section`/`get_course_profile` returns a present value unmodified (previously only exercised via a plain dict lookup, not through the getter itself), one confirming the duplicate-key `ValueError`.

---

## Task 11: Filter Config (Operator-Chosen Roster)

**Files:**
- Create: `prototype/inputs/filter_config.py`
- Test: `tests/inputs/test_filter_config.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/inputs/test_filter_config.py
import json
from prototype.models import Meeting
from prototype.inputs.filter_config import load_filter_config, apply_filter


def _meeting(instructor, section):
    return Meeting(instructor=instructor, course_code="PC318", section=section, year_level=3,
                   day="MONDAY", start_time="09:00", end_time="12:00", modality="F2F", room="RM 29")


def test_filter_by_instructor(tmp_path):
    path = tmp_path / "filter.json"
    path.write_text(json.dumps({"instructors": ["Alfoja, Kevin"]}))
    config = load_filter_config(str(path))
    meetings = [_meeting("Alfoja, Kevin", "BSIT 3A"), _meeting("Someone Else", "BSIT 3A")]
    result = apply_filter(meetings, config)
    assert len(result) == 1
    assert result[0].instructor == "Alfoja, Kevin"


def test_filter_by_section(tmp_path):
    path = tmp_path / "filter.json"
    path.write_text(json.dumps({"sections": ["BSIT 1A"]}))
    config = load_filter_config(str(path))
    meetings = [_meeting("A", "BSIT 1A"), _meeting("A", "BSIT 4A")]
    result = apply_filter(meetings, config)
    assert len(result) == 1
    assert result[0].section == "BSIT 1A"


def test_no_filter_keys_returns_everything(tmp_path):
    path = tmp_path / "filter.json"
    path.write_text(json.dumps({}))
    config = load_filter_config(str(path))
    meetings = [_meeting("A", "BSIT 1A"), _meeting("B", "BSIT 4A")]
    result = apply_filter(meetings, config)
    assert len(result) == 2
```

- [ ] **Step 2: Run test to verify it fails**

```bash
pytest tests/inputs/test_filter_config.py -v
```
Expected: FAIL with `ModuleNotFoundError: No module named 'prototype.inputs.filter_config'`

- [ ] **Step 3: Write `prototype/inputs/filter_config.py`**

```python
import json
from prototype.models import Meeting


def load_filter_config(path: str) -> dict:
    """Expected shape: {"instructors": [...], "sections": [...]} -- either or
    both keys may be omitted/empty, meaning 'no restriction on that axis'.
    This is how an operator picks a small instructor/room roster to work with
    (design doc §6): any size, any composition, freely chosen per run."""
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def apply_filter(meetings: list[Meeting], filter_config: dict) -> list[Meeting]:
    instructors = filter_config.get("instructors")
    sections = filter_config.get("sections")
    result = meetings
    if instructors:
        result = [m for m in result if m.instructor in instructors]
    if sections:
        result = [m for m in result if m.section in sections]
    return result
```

- [ ] **Step 4: Run test to verify it passes**

```bash
pytest tests/inputs/test_filter_config.py -v
```
Expected: 3 passed

- [ ] **Step 5: Commit**

```bash
git add prototype/inputs/filter_config.py tests/inputs/test_filter_config.py
git commit -m "feat: operator-chosen instructor/section filter"
```

**AMENDMENT (added after code review):** `load_filter_config` now raises `ValueError` on an unrecognized top-level key (e.g. `"instructor"` typo'd for `"instructors"`) or a non-list value for either key -- both are the mirror-image risk of Task 10's silent-overwrite finding: here, a typo'd key would silently no-op the filter and pass every meeting through unfiltered, rather than narrowing anything. Three more tests added: unrecognized-key raises, non-list-value raises, and both filters combining as AND (previously untested in combination). `apply_filter`'s docstring now states the AND semantics explicitly. Total test count is 6, not 3.

---

## Task 12: Validator — Conflict Detection

**Files:**
- Create: `prototype/validators/report.py`
- Create: `prototype/validators/conflicts.py`
- Test: `tests/validators/test_conflicts.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/validators/test_conflicts.py
from prototype.models import Meeting
from prototype.validators.conflicts import detect_conflicts, detect_unknown_rooms


def _meeting(**overrides):
    base = dict(instructor="A", course_code="PC318", section="BSIT 3A", year_level=3,
                day="MONDAY", start_time="09:00", end_time="12:00", modality="F2F", room="RM 29")
    base.update(overrides)
    return Meeting(**base)


def test_no_conflicts_for_disjoint_meetings():
    meetings = [_meeting(), _meeting(instructor="B", section="BSIT 4A", room="RM 30",
                                      start_time="13:00", end_time="16:00")]
    report = detect_conflicts(meetings)
    assert report.findings == []


def test_instructor_double_booking_detected():
    meetings = [_meeting(), _meeting(section="BSIT 4A", room="RM 30")]
    report = detect_conflicts(meetings)
    assert any(f.category == "INSTRUCTOR_CONFLICT" for f in report.findings)


def test_room_double_booking_detected():
    meetings = [_meeting(), _meeting(instructor="B", section="BSIT 4A")]
    report = detect_conflicts(meetings)
    assert any(f.category == "ROOM_CONFLICT" for f in report.findings)


def test_section_double_booking_detected():
    meetings = [_meeting(), _meeting(instructor="B", room="RM 30")]
    report = detect_conflicts(meetings)
    assert any(f.category == "SECTION_CONFLICT" for f in report.findings)


def test_duplicate_meeting_detected():
    meetings = [_meeting(), _meeting()]
    report = detect_conflicts(meetings)
    assert any(f.category == "DUPLICATE_MEETING" for f in report.findings)


def test_non_overlapping_same_room_different_time_is_fine():
    meetings = [_meeting(), _meeting(instructor="B", section="BSIT 4A",
                                      start_time="13:00", end_time="16:00")]
    report = detect_conflicts(meetings)
    assert report.findings == []


def test_unknown_room_flagged():
    meetings = [_meeting(room="GHOST ROOM")]
    report = detect_unknown_rooms(meetings, known_room_codes={"RM 29", "RM 30"})
    assert any(f.category == "UNKNOWN_ROOM" for f in report.findings)
```

- [ ] **Step 2: Run test to verify it fails**

```bash
pytest tests/validators/test_conflicts.py -v
```
Expected: FAIL with `ModuleNotFoundError: No module named 'prototype.validators.report'`

- [ ] **Step 3: Write `prototype/validators/report.py`**

```python
from pydantic import BaseModel, Field


class Finding(BaseModel):
    severity: str  # "ERROR" | "WARNING"
    category: str
    message: str


class ValidationReport(BaseModel):
    findings: list[Finding] = Field(default_factory=list)

    def add(self, severity: str, category: str, message: str) -> None:
        self.findings.append(Finding(severity=severity, category=category, message=message))

    @property
    def has_errors(self) -> bool:
        return any(f.severity == "ERROR" for f in self.findings)
```

- [ ] **Step 4: Write `prototype/validators/conflicts.py`**

```python
from prototype.models import Meeting
from prototype.validators.report import ValidationReport
from prototype.time_utils import to_minutes


def _overlaps(a: Meeting, b: Meeting) -> bool:
    a_start, a_end = to_minutes(a.day, a.start_time), to_minutes(a.day, a.end_time)
    b_start, b_end = to_minutes(b.day, b.start_time), to_minutes(b.day, b.end_time)
    return a_start < b_end and b_start < a_end


def detect_conflicts(meetings: list[Meeting]) -> ValidationReport:
    report = ValidationReport()
    seen = set()
    for meeting in meetings:
        key = (meeting.instructor, meeting.course_code, meeting.section, meeting.day,
               meeting.start_time, meeting.end_time)
        if key in seen:
            report.add("WARNING", "DUPLICATE_MEETING",
                        f"Duplicate meeting: {meeting.instructor} {meeting.course_code} "
                        f"{meeting.section} {meeting.day} {meeting.start_time}-{meeting.end_time}")
        seen.add(key)

    for i, a in enumerate(meetings):
        for b in meetings[i + 1:]:
            if a.day != b.day or not _overlaps(a, b):
                continue
            if a.instructor == b.instructor:
                report.add("ERROR", "INSTRUCTOR_CONFLICT",
                            f"{a.instructor} double-booked {a.day} "
                            f"{a.start_time}-{a.end_time} vs {b.start_time}-{b.end_time}")
            if a.section == b.section:
                report.add("ERROR", "SECTION_CONFLICT",
                            f"{a.section} double-booked {a.day} "
                            f"{a.start_time}-{a.end_time} vs {b.start_time}-{b.end_time}")
            if a.room and a.room == b.room:
                report.add("ERROR", "ROOM_CONFLICT",
                            f"{a.room} double-booked {a.day} "
                            f"{a.start_time}-{a.end_time} vs {b.start_time}-{b.end_time}")
    return report


def detect_unknown_rooms(meetings: list[Meeting], known_room_codes: set[str]) -> ValidationReport:
    report = ValidationReport()
    for meeting in meetings:
        if meeting.room and meeting.room not in known_room_codes:
            report.add("WARNING", "UNKNOWN_ROOM",
                        f"Room '{meeting.room}' referenced by {meeting.instructor}/"
                        f"{meeting.section} not found in rooms.json")
    return report
```

- [ ] **Step 5: Run test to verify it passes**

```bash
pytest tests/validators/test_conflicts.py -v
```
Expected: 7 passed

- [ ] **Step 6: Commit**

```bash
git add prototype/validators/ tests/validators/test_conflicts.py
git commit -m "feat: conflict detection and validation report"
```

---

## Task 13: Solver — Candidate Room Filtering

**Files:**
- Create: `prototype/solver/candidates.py`
- Test: `tests/solver/test_candidates.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/solver/test_candidates.py
from prototype.models import Room, Section, CourseProfile
from prototype.solver.candidates import candidate_rooms, meets_min_resources


def _rooms():
    return [
        Room(room_code="RM 29", building="COT", capacity=45, room_type="CLASSROOM"),
        Room(room_code="COMLAB 1", building="COT", capacity=40, room_type="COMPUTER_LAB",
             resources={"computers": 40}),
        Room(room_code="MECH LAB", building="COT", capacity=30, room_type="SPECIALIZED_LAB"),
    ]


def test_capacity_excludes_too_small_room():
    section = Section(section_code="BIG", headcount=50)
    profile = CourseProfile(course_code="X")
    candidates = candidate_rooms(section, profile, _rooms())
    assert candidates == []


def test_required_comlab_restricts_to_computer_lab_only():
    section = Section(section_code="BSIT 1A", headcount=35)
    profile = CourseProfile(course_code="PC318", comlab_requirement="REQUIRED")
    candidates = candidate_rooms(section, profile, _rooms())
    assert [r.room_code for r in candidates] == ["COMLAB 1"]


def test_required_specialized_restricts_to_specialized_lab_only():
    section = Section(section_code="BIT 4A", headcount=25)
    profile = CourseProfile(course_code="MECHATRONICS", specialized_requirement="REQUIRED")
    candidates = candidate_rooms(section, profile, _rooms())
    assert [r.room_code for r in candidates] == ["MECH LAB"]


def test_not_needed_allows_any_room_type_that_fits_capacity():
    section = Section(section_code="BSIT 2A", headcount=20)
    profile = CourseProfile(course_code="THEORY101")
    candidates = candidate_rooms(section, profile, _rooms())
    assert {r.room_code for r in candidates} == {"RM 29", "COMLAB 1", "MECH LAB"}


def test_min_resources_excludes_insufficient_room():
    section = Section(section_code="BSIT 1A", headcount=35)
    profile = CourseProfile(course_code="PC318", comlab_requirement="REQUIRED",
                             min_resources={"computers": 35})
    rooms = _rooms()
    rooms[1].resources["computers"] = 20
    candidates = candidate_rooms(section, profile, rooms)
    assert candidates == []


def test_meets_min_resources_bool_flag():
    room = _rooms()[1]
    room.resources["internet"] = False
    assert meets_min_resources(room, {"internet": 1}) is False
```

- [ ] **Step 2: Run test to verify it fails**

```bash
pytest tests/solver/test_candidates.py -v
```
Expected: FAIL with `ModuleNotFoundError: No module named 'prototype.solver.candidates'`

- [ ] **Step 3: Write `prototype/solver/candidates.py`**

```python
from prototype.models import Room, Section, CourseProfile


def meets_min_resources(room: Room, min_resources: dict[str, int]) -> bool:
    for resource_name, min_quantity in min_resources.items():
        have = room.resources.get(resource_name, 0)
        if isinstance(have, bool):
            if not have:
                return False
        elif have < min_quantity:
            return False
    return True


def candidate_rooms(section: Section, profile: CourseProfile, rooms: list[Room]) -> list[Room]:
    """Hard-constraint filtering (design doc §7, H004/H008): a room is only a
    candidate if it fits the section's headcount and satisfies any REQUIRED
    resource level. STRONGLY_PREFERRED/PREFERRED are NOT filtered here -- they
    only affect the solver's objective weighting, since the activity can still
    proceed without them (design doc §10)."""
    candidates = []
    for room in rooms:
        if room.capacity < section.headcount:
            continue
        if profile.comlab_requirement == "REQUIRED" and room.room_type != "COMPUTER_LAB":
            continue
        if profile.specialized_requirement == "REQUIRED" and room.room_type != "SPECIALIZED_LAB":
            continue
        if not meets_min_resources(room, profile.min_resources):
            continue
        candidates.append(room)
    return candidates
```

- [ ] **Step 4: Run test to verify it passes**

```bash
pytest tests/solver/test_candidates.py -v
```
Expected: 6 passed

- [ ] **Step 5: Commit**

```bash
git add prototype/solver/candidates.py tests/solver/test_candidates.py
git commit -m "feat: candidate-room hard-constraint filtering"
```

**AMENDMENT (added after code review):** `CourseProfile` (Task 1, `prototype/models.py`) gained a `model_validator` rejecting `comlab_requirement == "REQUIRED"` and `specialized_requirement == "REQUIRED"` simultaneously -- a room can never be both `COMPUTER_LAB` and `SPECIALIZED_LAB`, so both REQUIRED at once made `candidate_rooms` always return `[]`, silently indistinguishable from a genuine room shortage. Also added a test proving `meets_min_resources` correctly fails when a required resource key is entirely absent from `room.resources` (not just present-and-False) -- this path was already correct but untested, and is the most common real-world case (most rooms won't enumerate every possible resource key).

---

## Task 14: Solver — CP-SAT Room Allocator

**Files:**
- Create: `prototype/solver/room_allocator.py`
- Test: `tests/solver/test_room_allocator.py`

This is the core solver. Design doc §7 scenarios A-F (adapted from parent doc §61) become the six tests below.

- [ ] **Step 1: Write the failing tests**

```python
# tests/solver/test_room_allocator.py
from prototype.models import Meeting, Room, Section, CourseProfile
from prototype.solver.room_allocator import solve_room_allocation


def _meeting(instructor, section, day="MONDAY", start="09:00", end="12:00", course="PC318", modality="F2F"):
    return Meeting(instructor=instructor, course_code=course, section=section, year_level=1,
                   day=day, start_time=start, end_time=end, modality=modality, room=None)


def test_sufficient_rooms_all_assigned():
    meetings = [
        _meeting("A", "BSIT 1A", start="09:00", end="12:00"),
        _meeting("B", "BSIT 1B", start="13:00", end="16:00"),
    ]
    rooms = [Room(room_code="RM 29", building="COT", capacity=45, room_type="CLASSROOM")]
    sections = {}
    profiles = {}
    assignments = solve_room_allocation(meetings, rooms, sections, profiles)
    assert all(a.room_code is not None for a in assignments)


def test_room_conflict_one_unsatisfied():
    meetings = [
        _meeting("A", "BSIT 1A"),
        _meeting("B", "BSIT 1B"),  # same day/time, only one room available
    ]
    rooms = [Room(room_code="RM 29", building="COT", capacity=45, room_type="CLASSROOM")]
    assignments = solve_room_allocation(meetings, rooms, {}, {})
    assigned = [a for a in assignments if a.room_code is not None]
    unassigned = [a for a in assignments if a.room_code is None]
    assert len(assigned) == 1
    assert len(unassigned) == 1
    assert unassigned[0].reasons  # explanation present, not a silent failure


def test_first_year_priority_wins_comlab():
    meetings = [
        _meeting("A", "BSIT 1A", course="PROG101"),  # first-year, year_level set below
        _meeting("B", "BSIT 4A", course="THEORY401"),
    ]
    meetings[0] = meetings[0].model_copy(update={"year_level": 1})
    meetings[1] = meetings[1].model_copy(update={"year_level": 4})
    rooms = [
        Room(room_code="COMLAB 1", building="COT", capacity=45, room_type="COMPUTER_LAB"),
        Room(room_code="RM 29", building="COT", capacity=45, room_type="CLASSROOM"),
    ]
    sections = {"BSIT 1A": Section(section_code="BSIT 1A", headcount=35),
                "BSIT 4A": Section(section_code="BSIT 4A", headcount=35)}
    profiles = {"PROG101": CourseProfile(course_code="PROG101", comlab_requirement="STRONGLY_PREFERRED"),
                "THEORY401": CourseProfile(course_code="THEORY401", comlab_requirement="STRONGLY_PREFERRED")}
    assignments = solve_room_allocation(meetings, rooms, sections, profiles)
    by_index = {a.meeting_index: a for a in assignments}
    assert by_index[0].room_code == "COMLAB 1"
    assert by_index[1].room_code == "RM 29"


def test_required_specialized_resource_overrides_first_year():
    meetings = [
        _meeting("A", "BSIT 4A", course="MECHATRONICS"),   # REQUIRED specialized lab
        _meeting("B", "BSIT 1A", course="PROG101"),         # first-year, no hard requirement
    ]
    meetings[0] = meetings[0].model_copy(update={"year_level": 4})
    meetings[1] = meetings[1].model_copy(update={"year_level": 1})
    rooms = [
        Room(room_code="MECH LAB", building="COT", capacity=30, room_type="SPECIALIZED_LAB"),
        Room(room_code="RM 29", building="COT", capacity=45, room_type="CLASSROOM"),
    ]
    sections = {"BSIT 4A": Section(section_code="BSIT 4A", headcount=25),
                "BSIT 1A": Section(section_code="BSIT 1A", headcount=35)}
    profiles = {
        "MECHATRONICS": CourseProfile(course_code="MECHATRONICS", specialized_requirement="REQUIRED"),
        "PROG101": CourseProfile(course_code="PROG101", comlab_requirement="STRONGLY_PREFERRED"),
    }
    assignments = solve_room_allocation(meetings, rooms, sections, profiles)
    by_index = {a.meeting_index: a for a in assignments}
    assert by_index[0].room_code == "MECH LAB"
    assert by_index[1].room_code == "RM 29"


def test_capacity_violation_rejected():
    meetings = [_meeting("A", "HUGE SECTION")]
    rooms = [Room(room_code="RM 29", building="COT", capacity=20, room_type="CLASSROOM")]
    sections = {"HUGE SECTION": Section(section_code="HUGE SECTION", headcount=50)}
    assignments = solve_room_allocation(meetings, rooms, sections, {})
    assert assignments[0].room_code is None
    assert any("capacity" in reason for reason in assignments[0].reasons)


def test_online_meeting_never_gets_a_room():
    meetings = [_meeting("A", "BSIT 1A", modality="ONLINE")]
    rooms = [Room(room_code="RM 29", building="COT", capacity=45, room_type="CLASSROOM")]
    assignments = solve_room_allocation(meetings, rooms, {}, {})
    assert assignments[0].room_code is None
    assert assignments[0].reasons == []
```

- [ ] **Step 2: Run test to verify it fails**

```bash
pytest tests/solver/test_room_allocator.py -v
```
Expected: FAIL with `ModuleNotFoundError: No module named 'prototype.solver.room_allocator'`

- [ ] **Step 3: Write `prototype/solver/room_allocator.py`**

```python
from ortools.sat.python import cp_model
from pydantic import BaseModel, Field

from prototype.models import Meeting, Room, Section, CourseProfile
from prototype.time_utils import to_minutes
from prototype.solver.candidates import candidate_rooms, meets_min_resources
from prototype.inputs.sections import get_section
from prototype.inputs.course_profiles import get_course_profile

# Escape-valve design: every F2F meeting gets an "unassigned" boolean alongside
# its room-choice booleans, with a huge negative weight on being unassigned.
# This keeps the model always feasible (room conflicts never make the whole
# solve fail) while still making the solver work as hard as possible to avoid
# leaving a meeting unassigned -- exactly the "report UNSATISFIED, never crash"
# behavior design doc §7 and §10 require.
UNASSIGNED_PENALTY = 1_000_000
STRONGLY_PREFERRED_BONUS = 50
PREFERRED_BONUS = 5
FIRST_YEAR_PRIORITY_BONUS = 20


class Assignment(BaseModel):
    meeting_index: int
    room_code: str | None = None
    reasons: list[str] = Field(default_factory=list)


def _resource_bonus(profile: CourseProfile, room: Room) -> int:
    bonus = 0
    is_comlab = room.room_type == "COMPUTER_LAB"
    is_specialized = room.room_type == "SPECIALIZED_LAB"
    if profile.comlab_requirement == "STRONGLY_PREFERRED" and is_comlab:
        bonus += STRONGLY_PREFERRED_BONUS
    if profile.specialized_requirement == "STRONGLY_PREFERRED" and is_specialized:
        bonus += STRONGLY_PREFERRED_BONUS
    if profile.comlab_requirement == "PREFERRED" and is_comlab:
        bonus += PREFERRED_BONUS
    if profile.specialized_requirement == "PREFERRED" and is_specialized:
        bonus += PREFERRED_BONUS
    return bonus


def _first_year_bonus(meeting: Meeting, profile: CourseProfile, room: Room) -> int:
    # year_level lives on Meeting, not Section (Section only has section_code
    # and headcount, prototype/models.py) -- caught by TDD during Task 14's
    # implementation, since the original pseudocode here read section.year_level
    # and would have raised AttributeError on every F2F meeting.
    is_comlab = room.room_type == "COMPUTER_LAB"
    wants_comlab = profile.comlab_requirement in ("STRONGLY_PREFERRED", "PREFERRED")
    if meeting.year_level == 1 and is_comlab and wants_comlab:
        return FIRST_YEAR_PRIORITY_BONUS
    return 0


def explain_unsatisfied(section: Section, profile: CourseProfile, rooms: list[Room]) -> list[str]:
    """Per-room reasons for the CONFLICTS sheet (design doc §7/§9, parent doc §40
    style). A candidate room that's simply not chosen is reported as lost to a
    higher-priority assignment -- the only other reasons a room can be excluded
    are structural (capacity, required type, required resource)."""
    reasons = []
    for room in rooms:
        if room.capacity < section.headcount:
            reasons.append(f"{room.room_code}: capacity {room.capacity} < required {section.headcount}")
        elif profile.comlab_requirement == "REQUIRED" and room.room_type != "COMPUTER_LAB":
            reasons.append(f"{room.room_code}: not a COMPUTER_LAB (required)")
        elif profile.specialized_requirement == "REQUIRED" and room.room_type != "SPECIALIZED_LAB":
            reasons.append(f"{room.room_code}: not a SPECIALIZED_LAB (required)")
        elif not meets_min_resources(room, profile.min_resources):
            reasons.append(f"{room.room_code}: missing required resources {profile.min_resources}")
        else:
            reasons.append(f"{room.room_code}: occupied by a higher-priority assignment at this time")
    return reasons


def solve_room_allocation(
    meetings: list[Meeting],
    rooms: list[Room],
    sections: dict[str, Section],
    course_profiles: dict[str, CourseProfile],
) -> list[Assignment]:
    model = cp_model.CpModel()
    assign_vars: dict[tuple[int, str], cp_model.IntVar] = {}
    unassigned_vars: dict[int, cp_model.IntVar] = {}
    intervals_by_room: dict[str, list] = {room.room_code: [] for room in rooms}
    f2f_indices = [i for i, m in enumerate(meetings) if m.modality == "F2F"]

    for i in f2f_indices:
        meeting = meetings[i]
        section = get_section(sections, meeting.section)
        profile = get_course_profile(course_profiles, meeting.course_code)
        candidates = candidate_rooms(section, profile, rooms)
        u = model.NewBoolVar(f"unassigned_{i}")
        unassigned_vars[i] = u
        room_bools = []
        start = to_minutes(meeting.day, meeting.start_time)
        end = to_minutes(meeting.day, meeting.end_time)
        for room in candidates:
            x = model.NewBoolVar(f"assign_{i}_{room.room_code}")
            assign_vars[(i, room.room_code)] = x
            room_bools.append(x)
            interval = model.NewOptionalIntervalVar(start, end - start, end, x, f"interval_{i}_{room.room_code}")
            intervals_by_room[room.room_code].append(interval)
        model.Add(sum(room_bools) + u == 1)

    for intervals in intervals_by_room.values():
        if intervals:
            model.AddNoOverlap(intervals)

    objective_terms = []
    for i in f2f_indices:
        meeting = meetings[i]
        section = get_section(sections, meeting.section)
        profile = get_course_profile(course_profiles, meeting.course_code)
        objective_terms.append(unassigned_vars[i] * (-UNASSIGNED_PENALTY))
        for room in candidate_rooms(section, profile, rooms):
            x = assign_vars[(i, room.room_code)]
            weight = _resource_bonus(profile, room) + _first_year_bonus(meeting, profile, room)
            weight -= (room.capacity - section.headcount)
            objective_terms.append(x * weight)

    if objective_terms:
        model.Maximize(sum(objective_terms))

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = 30
    solver.Solve(model)

    assignments = []
    for i, meeting in enumerate(meetings):
        if i not in f2f_indices:
            assignments.append(Assignment(meeting_index=i, room_code=meeting.room, reasons=[]))
            continue
        section = get_section(sections, meeting.section)
        profile = get_course_profile(course_profiles, meeting.course_code)
        assigned_room = None
        for room in candidate_rooms(section, profile, rooms):
            var = assign_vars.get((i, room.room_code))
            if var is not None and solver.Value(var) == 1:
                assigned_room = room.room_code
                break
        if assigned_room is not None:
            assignments.append(Assignment(meeting_index=i, room_code=assigned_room, reasons=[]))
        else:
            assignments.append(Assignment(
                meeting_index=i, room_code=None,
                reasons=explain_unsatisfied(section, profile, rooms),
            ))
    return assignments
```

- [ ] **Step 4: Run test to verify it passes**

```bash
pytest tests/solver/test_room_allocator.py -v
```
Expected: 6 passed

- [ ] **Step 5: Commit**

```bash
git add prototype/solver/room_allocator.py tests/solver/test_room_allocator.py
git commit -m "feat: CP-SAT room allocator with escape-valve unassigned handling"
```

**AMENDMENT (added after code review of the core solver -- three fixes):**

1. **Critical: unclamped capacity-tightness term silently inverted the priority order.** `weight -= (room.capacity - section.headcount)` is unbounded, so a large capacity room can lose to a snug one even when it's the STRONGLY_PREFERRED/first-year match -- design doc §7 states this term is the *lowest*-priority tier, meant only to break ties among rooms already equal on every tier above. Reproduced concretely: a 200-capacity COMLAB lost to a 21-capacity CLASSROOM for a 20-student STRONGLY_PREFERRED comlab course. Fixed by clamping: `weight -= min(room.capacity - section.headcount, PREFERRED_BONUS - 1)` -- the term can now never exceed `PREFERRED_BONUS - 1` in magnitude, so it's strictly dominated by every real preference bonus.
2. **Important: `solver.Solve(model)`'s status was never checked.** `solver.Value(x)` does not raise on an `UNKNOWN` status -- it silently returns 0 for every variable, which would make every F2F meeting look like a genuine room conflict instead of "solver didn't converge." Fixed by checking `status in (cp_model.OPTIMAL, cp_model.FEASIBLE)` and, if not, returning a distinct `"solver did not converge (status: ...)"` reason for every F2F meeting instead of trusting fabricated zero-values. Not expected to trigger at this project's scale (the model is provably always feasible), but cheap defensive hardening.
3. **Important: `explain_unsatisfied([])` (empty room roster) returned `[]`**, contradicting the file's own "never a silent failure" principle -- an empty/misloaded `rooms.json` would show a bare "unassigned, no reason given" on the CONFLICTS sheet. Fixed: returns `["no rooms configured"]` when `rooms` is empty.

Four regression tests added: `test_capacity_slack_never_outweighs_strongly_preferred_match` (reproduces the exact scenario from finding #1, confirmed to fail without the clamp), `test_partial_time_overlap_is_still_a_conflict` and `test_three_meetings_two_rooms_one_unassigned` (coverage gaps noted in review -- no prior test exercised a genuine partial-overlap or a 3-vs-2 contention), `test_empty_room_roster_gives_diagnosable_reason`. Total test count for this task is 10, not 6.

**AMENDMENT (added after the whole-system final review, once all 18 tasks were built and run together against real data):** the per-task tests above all use 1-3-meeting toy fixtures that solve instantly regardless of time budget, so none of them could have caught this -- running the exact same code against the real ~800-meeting, ~90-room dataset produced wildly different results across repeated runs (0/800, 77/800, 772/800 assigned) because the hardcoded `max_time_in_seconds = 30` was nowhere near enough at real scale, and CP-SAT was hitting the time limit before proving optimality rather than the model genuinely differing run to run. Worse, `explain_unsatisfied`'s "occupied by a higher-priority assignment" reason is flatly wrong in that scenario -- the room may simply not have been explored yet, not genuinely occupied -- so a time-limited result looked exactly like a confidently-explained room shortage. Fixed:
- `solve_room_allocation` gained a `time_limit_seconds: int = 120` parameter (was a hardcoded 30). Confirmed 120s reliably reaches `OPTIMAL` (800/800, later re-confirmed 479/479 on the day-file-only real subset in 17.7s) on the real dataset that previously produced 0-772.
- `solver.parameters.num_search_workers = 8` is now pinned rather than left at CP-SAT's "auto" default, so search behavior doesn't also vary with whatever core count/contention happens to be available on a given run.
- When `status == cp_model.FEASIBLE` (time limit hit, optimality not proven), every unassigned meeting's reasons now get an honest `"NOTE: solver hit its time limit before proving optimality..."` caveat prepended, instead of silently trusting `explain_unsatisfied`'s reasons as if they were certain.

Two more tests added: `test_time_limit_is_configurable`, `test_time_limited_result_carries_honest_caveat` (the latter deterministically forces a `FEASIBLE` status via `monkeypatch` on `CpSolver.Solve`, since the real-scale non-determinism this guards against is exactly what makes it unreliable to reproduce naturally in a fast unit test). Total test count for this task is 12, not 10.

Separately, the same final review found `prototype/inputs/rooms.py` (Task 10) had no duplicate-`room_code` guard, inconsistent with its two siblings (`load_sections`/`load_course_profiles`) from the same task -- a real latent bug, since `room_allocator.py`'s `assign_vars` dict is keyed by `(meeting_index, room_code)` and a duplicate code would let the second `Room`'s solver variable silently shadow the first's. Fixed with the same guard pattern; one regression test (`test_duplicate_room_code_raises`) added to Task 10's test file (now 4 tests, not 3).

---

## Task 15: Solver — COMLAB Shortfall Reporting

**Files:**
- Create: `prototype/solver/shortfall.py`
- Test: `tests/solver/test_shortfall.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/solver/test_shortfall.py
from prototype.models import Meeting, Room, CourseProfile
from prototype.solver.shortfall import compute_comlab_shortfall


def _meeting(course, start, end):
    return Meeting(instructor="A", course_code=course, section="BSIT 1A", year_level=1,
                   day="MONDAY", start_time=start, end_time=end, modality="F2F", room=None)


def test_shortfall_reported_when_demand_exceeds_capacity():
    meetings = [_meeting("PROG101", "07:00", "22:00")]  # 900 minutes, one day
    rooms = [Room(room_code="COMLAB 1", building="COT", capacity=40, room_type="COMPUTER_LAB")]
    profiles = {"PROG101": CourseProfile(course_code="PROG101", comlab_requirement="REQUIRED")}
    result = compute_comlab_shortfall(meetings, rooms, profiles)
    assert result["demand_minutes"] == 900
    assert result["available_minutes"] == 12 * 60 * 6  # one COMLAB, 12h/day, 6 days/week
    assert result["shortfall_minutes"] == 0  # 900 < 4320, no shortfall in this case


def test_no_comlab_rooms_means_full_demand_is_shortfall():
    meetings = [_meeting("PROG101", "07:00", "10:00")]  # 180 minutes
    rooms = []  # no COMLABs in roster at all
    profiles = {"PROG101": CourseProfile(course_code="PROG101", comlab_requirement="REQUIRED")}
    result = compute_comlab_shortfall(meetings, rooms, profiles)
    assert result["available_minutes"] == 0
    assert result["shortfall_minutes"] == 180
```

- [ ] **Step 2: Run test to verify it fails**

```bash
pytest tests/solver/test_shortfall.py -v
```
Expected: FAIL with `ModuleNotFoundError: No module named 'prototype.solver.shortfall'`

- [ ] **Step 3: Write `prototype/solver/shortfall.py`**

```python
from prototype.models import Meeting, Room, CourseProfile
from prototype.time_utils import duration_minutes
from prototype.inputs.course_profiles import get_course_profile

# Naive weekly-capacity assumption: each COMLAB is usable 12 hours/day, 6 days/week.
# This is a coarse placeholder heuristic for the SUMMARY sheet (design doc §9,
# parent doc §41 style) -- an operator with real operating-hours data can refine
# it later; it is not meant as a precise capacity model.
ASSUMED_HOURS_PER_DAY = 12
ASSUMED_DAYS_PER_WEEK = 6


def compute_comlab_shortfall(
    meetings: list[Meeting], rooms: list[Room], course_profiles: dict[str, CourseProfile],
) -> dict:
    demand_minutes = 0
    for meeting in meetings:
        if meeting.modality != "F2F":
            continue
        profile = get_course_profile(course_profiles, meeting.course_code)
        if profile.comlab_requirement in ("REQUIRED", "STRONGLY_PREFERRED"):
            demand_minutes += duration_minutes(meeting.start_time, meeting.end_time)

    comlab_count = sum(1 for r in rooms if r.room_type == "COMPUTER_LAB")
    available_minutes = comlab_count * ASSUMED_HOURS_PER_DAY * 60 * ASSUMED_DAYS_PER_WEEK
    shortfall = max(0, demand_minutes - available_minutes)
    return {
        "demand_minutes": demand_minutes,
        "available_minutes": available_minutes,
        "shortfall_minutes": shortfall,
    }
```

- [ ] **Step 4: Run test to verify it passes**

```bash
pytest tests/solver/test_shortfall.py -v
```
Expected: 2 passed

- [ ] **Step 5: Commit**

```bash
git add prototype/solver/shortfall.py tests/solver/test_shortfall.py
git commit -m "feat: COMLAB demand/shortfall reporting for SUMMARY sheet"
```

**AMENDMENT (added after code review):** `compute_comlab_shortfall`'s docstring now documents two known limitations found in review, neither fixed (this stays a coarse SUMMARY-sheet signal by design): (1) `STRONGLY_PREFERRED` demand is counted at full weight alongside `REQUIRED`, but the actual solver (Task 14) only hard-enforces `REQUIRED` -- a `STRONGLY_PREFERRED` course that can't get a COMLAB is happily assigned a classroom instead, so this can overstate real capacity pressure; cross-check against the solver's own `Unsatisfied` count before trusting a nonzero shortfall here. (2) The comparison is weekly-aggregate only -- demand concentrated on one day can exceed that day's real capacity while `shortfall_minutes` reads 0, since this function has no notion of which day a meeting falls on (unlike the solver, which reasons per time-slot). Four more tests added covering previously-untested branches (PREFERRED/NOT_NEEDED exclusion, non-F2F exclusion, multiple COMLAB rooms combining, REQUIRED+STRONGLY_PREFERRED both counted). Total test count is 6, not 2.

---

## Task 16: Excel Exporter

**Files:**
- Create: `prototype/exporters/xlsx_writer.py`
- Test: `tests/exporters/test_xlsx_writer.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/exporters/test_xlsx_writer.py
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
```

- [ ] **Step 2: Run test to verify it fails**

```bash
pytest tests/exporters/test_xlsx_writer.py -v
```
Expected: FAIL with `ModuleNotFoundError: No module named 'prototype.exporters.xlsx_writer'`

- [ ] **Step 3: Write `prototype/exporters/xlsx_writer.py`**

```python
import xlsxwriter
from prototype.models import Meeting
from prototype.solver.room_allocator import Assignment

DAYS = ["MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY"]
GRID_START_MINUTES = 7 * 60    # 07:00
GRID_END_MINUTES = 22 * 60     # 22:00
SLOT_MINUTES = 15


def _row_for_time(hhmm: str) -> int:
    hours, minutes = map(int, hhmm.split(":"))
    total = hours * 60 + minutes
    return (total - GRID_START_MINUTES) // SLOT_MINUTES


def _write_grid_sheet(workbook, sheet_name: str, entries: list[tuple[Meeting, str]]) -> None:
    """entries: (meeting, label_text) pairs to place on this sheet's day/time grid."""
    worksheet = workbook.add_worksheet(sheet_name[:31])  # Excel's 31-char sheet-name limit
    header_fmt = workbook.add_format({"bold": True, "align": "center", "border": 1})
    cell_fmt = workbook.add_format({"text_wrap": True, "align": "center", "valign": "vcenter", "border": 1})
    time_fmt = workbook.add_format({"bold": True, "border": 1})

    worksheet.write(0, 0, "TIME", header_fmt)
    for col, day in enumerate(DAYS, start=1):
        worksheet.write(0, col, day.title(), header_fmt)

    total_rows = (GRID_END_MINUTES - GRID_START_MINUTES) // SLOT_MINUTES
    for r in range(total_rows):
        minutes = GRID_START_MINUTES + r * SLOT_MINUTES
        worksheet.write(r + 1, 0, f"{minutes // 60:02d}:{minutes % 60:02d}", time_fmt)

    for meeting, label in entries:
        col = DAYS.index(meeting.day) + 1
        start_row = _row_for_time(meeting.start_time) + 1
        end_row = _row_for_time(meeting.end_time) + 1
        if end_row - start_row <= 1:
            worksheet.write(start_row, col, label, cell_fmt)
        else:
            worksheet.merge_range(start_row, col, end_row - 1, col, label, cell_fmt)

    worksheet.set_column(0, 0, 10)
    worksheet.set_column(1, 7, 22)


def write_schedule_workbook(
    output_path: str,
    meetings: list[Meeting],
    assignments: list[Assignment],
    conflicts_findings: list[str],
    summary_lines: list[str],
) -> None:
    """Known limitation: sheet names are truncated to Excel's 31-character limit
    with no de-duplication -- at real-university scale (long instructor names,
    many similarly-named rooms) this can collide. Not solved in this MVP slice;
    flag for a follow-up if it happens with real data."""
    workbook = xlsxwriter.Workbook(output_path)

    by_room: dict[str, list[tuple[Meeting, str]]] = {}
    by_instructor: dict[str, list[tuple[Meeting, str]]] = {}
    by_section: dict[str, list[tuple[Meeting, str]]] = {}

    for assignment in assignments:
        meeting = meetings[assignment.meeting_index]
        label = f"{meeting.course_code}\n{meeting.section}\n{meeting.instructor}"
        by_instructor.setdefault(meeting.instructor, []).append((meeting, label))
        by_section.setdefault(meeting.section, []).append((meeting, label))
        room_code = assignment.room_code or meeting.room
        if room_code:
            by_room.setdefault(room_code, []).append((meeting, label))

    for room_code, entries in by_room.items():
        _write_grid_sheet(workbook, f"ROOM - {room_code}", entries)
    for instructor, entries in by_instructor.items():
        _write_grid_sheet(workbook, f"INSTR - {instructor}", entries)
    for section, entries in by_section.items():
        _write_grid_sheet(workbook, f"SEC - {section}", entries)

    conflicts_sheet = workbook.add_worksheet("CONFLICTS")
    conflicts_sheet.write(0, 0, "Finding")
    for i, line in enumerate(conflicts_findings, start=1):
        conflicts_sheet.write(i, 0, line)

    summary_sheet = workbook.add_worksheet("SUMMARY")
    summary_sheet.write(0, 0, "Summary")
    for i, line in enumerate(summary_lines, start=1):
        summary_sheet.write(i, 0, line)

    workbook.close()
```

- [ ] **Step 4: Run test to verify it passes**

```bash
pytest tests/exporters/test_xlsx_writer.py -v
```
Expected: 1 passed

- [ ] **Step 5: Commit**

```bash
git add prototype/exporters/xlsx_writer.py tests/exporters/test_xlsx_writer.py
git commit -m "feat: Excel exporter with per-room/instructor/section grid sheets"
```

**AMENDMENT (added after code review -- two confirmed-reachable critical bugs, reproduced against real data):**

1. **The `room_code = assignment.room_code or meeting.room` fallback crashed the entire export with no output file produced.** When the solver's escape valve leaves a meeting unassigned (its own documented, expected behavior under real room scarcity -- exactly what Task 15's shortfall reporting exists because it anticipates), the exporter fell back to that meeting's raw pre-solve room field. If another meeting was validly solver-confirmed for that same room/time, both landed in the same ROOM-sheet bucket and `merge_range` raised `OverlappingRange`, uncaught, with the whole (in-memory-buffered) workbook lost. Fixed: only a solver-CONFIRMED `assignment.room_code` ever populates a ROOM sheet now -- never the raw `meeting.room` fallback. Since `NoOverlap` already guarantees solver-confirmed placements never overlap each other, ROOM sheets are now provably crash-free on this path.
2. **A real record starts before the grid window and silently vanished with zero trace.** `COT DAY/NIGHT FACULTY SCHEDULE.xlsx` contains a Saturday 06:00-09:00 meeting, before the original 07:00 grid start. `xlsxwriter`'s `write()`/`merge_range()` return -1 on an out-of-bounds row rather than raising, so the meeting was simply absent from the output with no CONFLICTS entry, no error, nothing. Fixed: grid widened to 06:00-22:00 (confirmed this covers all 1,160 real meetings across both faculty workbooks, 0 remain out-of-grid), AND `_write_grid_sheet` now defensively checks bounds for anything still outside the window and reports it as a CONFLICTS-sheet finding instead of attempting the write.
3. **Same defensive pass also closed the general overlap case** (two meetings for the same instructor/section/room at an overlapping time -- a real data problem `detect_conflicts` should already flag, but the exporter must not trust that gate ran): `_write_grid_sheet` now tracks claimed cells per sheet and reports (rather than crashes on) any entry that would overlap one already placed.

`_write_grid_sheet`'s signature changed: it now returns `list[str]` (descriptions of anything it couldn't place), and `write_schedule_workbook` extends the caller's `conflicts_findings` list in place with these before writing the CONFLICTS sheet. Four regression tests added (merged-span correctness, unassigned-meeting-doesn't-crash-or-appear-on-room-sheet, out-of-grid-time-is-reported, overlap-is-reported). Total test count for this task is 5, not 1.

---

## Task 17: CLI and End-to-End Scenario Test

**Files:**
- Create: `prototype/cli.py`
- Test: `tests/scenarios/test_end_to_end.py`

- [ ] **Step 1: Write the failing test** — builds a tiny synthetic day-faculty workbook (2 instructors, 3 meetings including one Friday class), tiny rooms/sections/course_profiles JSON, runs the full pipeline, and checks the output workbook end to end.

```python
# tests/scenarios/test_end_to_end.py
import json
import openpyxl

from prototype.cli import run


def _build_test_workbook(path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Test Instructor"
    ws["D15"] = "Test Instructor"
    ws["B21"] = "TIME"
    for col, day in zip("CDEFGHI", ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]):
        ws[f"{col}21"] = day

    # Monday: needs a COMLAB, first-year section
    ws["C22"] = "-PROG101"
    ws["C23"] = "BSIT 1A - 26"
    ws["C24"] = "COMLAB 1"
    ws["C25"] = "09:00 - 12:00"

    # Tuesday: general classroom, fourth-year section
    ws["D22"] = "-THEORY401"
    ws["D23"] = "BSIT 4A - 26"
    ws["D24"] = "RM 29"
    ws["D25"] = "09:00 - 12:00"

    # Friday: should be forced ONLINE regardless of what the sheet says
    ws["G22"] = "-AP6"
    ws["G23"] = "BSIT 3A - 26"
    ws["G24"] = "RM 29"
    ws["G25"] = "13:00 - 16:00"

    wb.save(path)


def test_end_to_end_pipeline(tmp_path):
    workbook_path = tmp_path / "faculty.xlsx"
    _build_test_workbook(workbook_path)

    rooms_path = tmp_path / "rooms.json"
    rooms_path.write_text(json.dumps([
        {"room_code": "COMLAB 1", "building": "TEST", "capacity": 40,
         "room_type": "COMPUTER_LAB", "resources": {"computers": 40}},
        {"room_code": "RM 29", "building": "TEST", "capacity": 45, "room_type": "CLASSROOM"},
    ]))

    sections_path = tmp_path / "sections.json"
    sections_path.write_text(json.dumps([
        {"section_code": "BSIT 1A - 26", "headcount": 35},
        {"section_code": "BSIT 4A - 26", "headcount": 35},
        {"section_code": "BSIT 3A - 26", "headcount": 35},
    ]))

    course_profiles_path = tmp_path / "course_profiles.json"
    course_profiles_path.write_text(json.dumps([
        {"course_code": "PROG101", "comlab_requirement": "STRONGLY_PREFERRED"},
    ]))

    output_path = tmp_path / "CASS_FINAL_SCHEDULE.xlsx"

    report, assignments = run(
        faculty_xlsx_paths=[str(workbook_path)],
        rooms_path=str(rooms_path),
        sections_path=str(sections_path),
        course_profiles_path=str(course_profiles_path),
        filter_path=None,
        output_path=str(output_path),
    )

    assert output_path.exists()
    wb = openpyxl.load_workbook(str(output_path))
    assert "ROOM - COMLAB 1" in wb.sheetnames
    assert "ROOM - RM 29" in wb.sheetnames
    assert "SUMMARY" in wb.sheetnames

    # the Friday meeting must not appear on any ROOM sheet (forced ONLINE)
    friday_assignment = next(a for a in assignments if a.meeting_index == 2)
    assert friday_assignment.room_code is None
```

- [ ] **Step 2: Run test to verify it fails**

```bash
pytest tests/scenarios/test_end_to_end.py -v
```
Expected: FAIL with `ModuleNotFoundError: No module named 'prototype.cli'`

- [ ] **Step 3: Write `prototype/cli.py`**

```python
import argparse
import sys

from prototype.importers.faculty_importer import parse_faculty_workbook
from prototype.normalizers.build_meetings import build_meetings
from prototype.inputs.rooms import load_rooms
from prototype.inputs.sections import load_sections
from prototype.inputs.course_profiles import load_course_profiles
from prototype.inputs.filter_config import load_filter_config, apply_filter
from prototype.validators.conflicts import detect_conflicts, detect_unknown_rooms
from prototype.solver.room_allocator import solve_room_allocation
from prototype.solver.shortfall import compute_comlab_shortfall
from prototype.exporters.xlsx_writer import write_schedule_workbook


def run(faculty_xlsx_paths, rooms_path, sections_path, course_profiles_path, filter_path, output_path):
    raw_records = []
    for path in faculty_xlsx_paths:
        raw_records.extend(parse_faculty_workbook(path))

    meetings, rejected = build_meetings(raw_records)

    rooms = load_rooms(rooms_path)
    sections = load_sections(sections_path)
    course_profiles = load_course_profiles(course_profiles_path)

    if filter_path:
        filter_config = load_filter_config(filter_path)
        meetings = apply_filter(meetings, filter_config)

    known_room_codes = {r.room_code for r in rooms}
    report = detect_conflicts(meetings)
    report.findings.extend(detect_unknown_rooms(meetings, known_room_codes).findings)
    for raw in rejected:
        report.add("WARNING", "REJECTED_RECORD", f"Could not normalize record: {raw}")

    assignments = solve_room_allocation(meetings, rooms, sections, course_profiles)

    unsatisfied_lines = [
        f"{meetings[a.meeting_index].instructor} {meetings[a.meeting_index].course_code} "
        f"{meetings[a.meeting_index].section}: UNSATISFIED -- " + "; ".join(a.reasons)
        for a in assignments if a.room_code is None and a.reasons
    ]

    shortfall = compute_comlab_shortfall(meetings, rooms, course_profiles)
    assigned_count = sum(1 for a in assignments if a.room_code)
    unsatisfied_count = sum(
        1 for a in assignments
        if a.room_code is None and meetings[a.meeting_index].modality == "F2F"
    )
    summary_lines = [
        f"Meetings processed: {len(meetings)}",
        f"Assigned: {assigned_count}",
        f"Unsatisfied: {unsatisfied_count}",
        f"COMLAB demand: {shortfall['demand_minutes']} min",
        f"COMLAB available: {shortfall['available_minutes']} min",
        f"COMLAB shortfall: {shortfall['shortfall_minutes']} min",
    ]

    conflicts_lines = [f"[{f.severity}] {f.category}: {f.message}" for f in report.findings] + unsatisfied_lines

    write_schedule_workbook(output_path, meetings, assignments, conflicts_lines, summary_lines)
    return report, assignments


def main():
    parser = argparse.ArgumentParser(
        description="CASS MVP: import real faculty schedules and allocate rooms.")
    parser.add_argument("--faculty-xlsx", nargs="+", required=True)
    parser.add_argument("--rooms", required=True)
    parser.add_argument("--sections", required=True)
    parser.add_argument("--course-profiles", required=True)
    parser.add_argument("--filter", default=None)
    parser.add_argument("--output", default="output/CASS_FINAL_SCHEDULE.xlsx")
    args = parser.parse_args()

    report, _ = run(
        args.faculty_xlsx, args.rooms, args.sections, args.course_profiles, args.filter, args.output,
    )
    if report.has_errors:
        print("Validation errors found -- see CONFLICTS sheet.", file=sys.stderr)
    print(f"Wrote {args.output}")


if __name__ == "__main__":
    main()
```

- [ ] **Step 4: Run test to verify it passes**

```bash
pytest tests/scenarios/test_end_to_end.py -v
```
Expected: 1 passed

- [ ] **Step 5: Run the full test suite**

```bash
pytest -v
```
Expected: all tests pass (this is the whole plan's test suite, ~50 tests across all tasks)

- [ ] **Step 6: Commit**

```bash
git add prototype/cli.py tests/scenarios/test_end_to_end.py
git commit -m "feat: CLI entry point and end-to-end scenario test"
```

**AMENDMENT (added after code review -- four fixes to the final integration layer):**

1. **`run()` now returns `(meetings, report, assignments)`, not `(report, assignments)`.** A caller other than `main()` (the declared purpose of returning a tuple at all) could not resolve `Assignment.meeting_index` back to an instructor/course/section without `meetings`, which `run()` computes internally but never returned.
2. **Export-time findings are folded back into `report`.** `write_schedule_workbook` (Task 16's fix) mutates `conflicts_lines` in place with any entry it had to skip (out-of-grid time, defensive overlap). Previously `report.has_errors`/`report.findings` were finalized before export ran and never saw these -- `run()` now snapshots `len(conflicts_lines)` before export, and after export adds every entry past that point to `report` as a `WARNING`/`EXPORT_SKIPPED_ENTRY` finding, so `report` stays a complete picture of everything that ended up on the CONFLICTS sheet.
3. **`main()` now catches `ValueError`/`ValidationError`/`FileNotFoundError`** from `run()`, prints `f"Error: {e}"` to stderr, and exits 1 -- instead of a raw Python traceback for an operator's hand-authored-input mistake (duplicate JSON keys from Task 10/11's validation, a malformed `rooms.json` entry failing Pydantic).
4. **`run()` now creates the output directory if missing** (`os.makedirs(os.path.dirname(output_path), exist_ok=True)`) before calling the exporter, rather than crashing after the entire import→solve pipeline has already run just because `output/` doesn't exist yet.

Four tests added/updated: the existing end-to-end test now asserts on the returned `meetings`; three new tests cover directory auto-creation, a malformed-`rooms.json` raising a real `ValidationError`, and `main()`'s clean (non-traceback) error output. Total test count for this task is 8, not 1. Independently re-verified against the real 718-meeting `COT DAY FACULTY SCHEDULE.xlsx` after these fixes: exit code 0, real output file produced.

---

## Self-Review Notes (completed during planning)

**Spec coverage check** — every numbered section of `docs/specs/2026-08-25-cass-mvp-design.md` maps to a task:
- §3 Architecture → Task 17 (`cli.py` wires the whole pipeline)
- §4 Real data structure → Tasks 3, 8, 9 (discovered and encoded as the anchor-based scanner)
- §5 Data model → Task 1
- §6 Hand-authored inputs → Tasks 10, 11
- §7 Solver → Tasks 13, 14
- §8 Import/Normalize/Validate → Tasks 4, 5, 7, 8, 9, 12
- §8b Friday guard → Task 6
- §9 Output → Task 16
- §10 Testing plan → Task 14's six tests map directly to the spec's six scenarios
- §11 Repo structure → Task 0 (extended with the source-mirrored test tree, noted at the top of this plan)

**Placeholder scan** — no TBD/TODO markers; every step has runnable code and a concrete expected-output line.

**Type consistency check** — `Meeting`, `Room`, `Section`, `CourseProfile` (Task 1) are used with identical field names in every later task (candidates.py, room_allocator.py, xlsx_writer.py, cli.py). `Assignment` (introduced in Task 14) is used identically in Tasks 16 and 17. `RawBlock` (Task 3) fields (`day`, `start_time`, `end_time`, `course_field`, `section_field`, `room_field`) match exactly what Tasks 8 and 9 read from it.

**Known limitations carried forward** (not blocking, documented where relevant): Excel sheet-name truncation/collision risk at real scale (Task 16); COMLAB shortfall capacity assumption is a coarse heuristic (Task 15); a real time-range cell with a typo won't be caught by the validator because the block scanner only creates a record when the pattern matches (documented as a known gap, not fixed in this slice — would need a secondary sweep for non-empty course cells lacking a parseable time-row nearby).

**Amendments made during execution (post-approval, review-driven):** Task 3's `scan_blocks` gained a near-top crash guard and a `suspect` flag after review found real variable block height in the room-utilization workbook (~2.5% of blocks silently misread). Task 7's `build_meeting` gained an explicit `suspect` rejection check. Tasks 8 and 9's importer code and tests were updated in this document to copy `block.suspect` into the raw record dict and to test both the copy-through and (for Task 9) that real production data actually contains suspect blocks. Test counts and `Expected: N passed` lines throughout Tasks 3/7/8/9 were updated to match. Nothing else in the plan changed as a result.
