# CASS MVP Design — Phase 0-4 Merged: Real-Data Room & Resource Allocator

> **Status:** Implemented and operational as a fixed-timetable room allocator
> **Date:** 2026-08-25
> **Scope:** First buildable slice of CASS. Corresponds to doc `cass-plan.txt` Phases 0-4, merged.
> **Parent doc:** `../../cass-plan.txt` (project plan v0.1)

## 1. Purpose

Prove the CASS scheduling-engine concept on real university data before any UI, backend, or
frontend work begins (per `cass-plan.txt` §54/71 — solver first, website later).

Given an existing faculty timetable (instructor, course, section, day, start, end — all fixed),
automatically allocate the best classroom/lab/resource to each meeting, respecting room
capacity, COMLAB/specialized-lab requirements, first-year priority, and no-conflict rules. Export
the result as a formatted Excel workbook.

This merges what the parent doc calls "Phase 3 — Basic Room Allocator" and "Phase 4 —
Resource-Aware Optimization" into one slice, because the intended first test scenario (COMLAB
contention across a handful of instructors/sections) requires resource-awareness and first-year
priority to be meaningful. A resource-blind allocator would not exercise the behavior being
tested.

## 2. Explicit Non-Goals (deferred to later phases)

- No UI, no web app, no database. Script + file based only (JSON/YAML/CSV in, `.xlsx` out).
- Day/start/end/instructor/section assignment is NOT solved — only room/resource allocation.
  (Full timetable generation is Phase 7 in the parent doc.)
- No general policy engine (Monday flag ceremony, holidays, reversible base+override
  architecture, toggle on/off, audit trail) — Phase 5. One exception: a hardcoded Friday-online
  guard (§8b) ships now because it reflects a real, currently-active university policy, not a
  hypothetical — see §8b for why this doesn't count as building the full Policy Engine early.
- No Repair Mode, no schedule versioning/locking/audit trail — Phases 5, 6, 28-31.
- No full minute-level fairness tracking (parent doc §14 — weekly min-F2F/preferred-access
  apportionment across a course's total contact hours). Not needed here because every meeting
  already has a fixed real duration from the imported data; the only open question is *which
  room*, not *how many minutes of physical access to grant*. Revisit when day/time becomes
  solver-controlled (Phase 7).
- No syllabus-intelligence subsystem (Phase 10).

## 3. Architecture

```
real xlsx (COT DAY FACULTY SCHEDULE.xlsx, COT NIGHT FACULTY SCHEDULE.xlsx,
           DAY and NIGHT CLASS ROOM UTILIZATION.xlsx)
        |
        v
   importers/        -- one parser per workbook format, all produce raw records
        |
        v
   normalizers/       -- raw records -> canonical Meeting / Room-observation records
        |
        v
   validators/        -- conflict detection, malformed-data detection -> validation report
        |
        v
   [ + hand-authored inputs: rooms.json, sections.json, course_profiles.json, filter config ]
        |
        v
   solver/ (OR-Tools CP-SAT)  -- room/resource allocation only
        |
        v
   solution validation + explanation (infeasibility reporting)
        |
        v
   exporters/ -> CASS_FINAL_SCHEDULE.xlsx
```

Pure Python package. No UI, no persistence layer. All three real workbooks are parsed in full
(proves the importer against real, messy data); a separate filter step then narrows the
normalized dataset down to a small test subset (e.g. 6 instructors, 4 COMLABs) before it reaches
the solver.

## 4. Real Data — Confirmed Structure

Inspected directly (`CASS-context-xlsx-data/`):

**COT DAY FACULTY SCHEDULE.xlsx** — one sheet per instructor (53 sheets). Header/metadata in
rows 1-20. Grid starts row 21 (`TIME` + Monday..Sunday columns). Each hour slot is a 4-row block
stepping by 4 from row 22: row 0 = course code (leading `-`), row 1 = section, row 2 = room, row
3 = actual `"HH:MM - HH:MM"` time range (the real duration — the hour-label in column B is only a
grid guide, not the true start/end). Rows 70+ contain a per-instructor subject-summary legend
table (course code / descriptive title / degree-year-section / MIS code) — informative, not
required for the canonical Meeting record.

**COT NIGHT FACULTY SCHEDULE.xlsx** — same shape, 62 sheets, different row offsets (grid starts
later, blocks are 88 rows deep vs 90). Needs its own parser function but identical canonical
output.

**DAY and NIGHT CLASS ROOM UTILIZATION.xlsx** — one sheet per room (31 sheets: RM 27-41, COMLABs,
specialized rooms, shared lecture rooms, grandstands used as makeshift venues, etc). Same 4-row
block pattern, but the room field sometimes contains modality text instead of a room code, e.g.
`"Alternative Learning Modality CME 5"` in place of `"Rm. 29"` — this is how ONLINE/ALM modality
is embedded inline in the real data (no separate modality column exists). A 5th row per block
carries the instructor's surname, reusing the row that also serves as the next block's hour
label.

**Confirmed gap:** none of the three workbooks contain room capacity, room type, installed
resources, or section headcount. These must be hand-authored (§6) regardless of how much real
data is imported — this is not a shortcut being taken for the test slice, it's a genuine gap in
the source data.

## 5. Canonical Data Model (Pydantic)

```python
class Meeting(BaseModel):
    instructor: str
    course_code: str
    section: str
    year_level: int              # parsed from section code, e.g. "BIT COMP-2C" -> 2
    day: Literal["MONDAY", ..., "SUNDAY"]
    start_time: str              # "HH:MM", from the block's actual-time row
    end_time: str
    modality: Literal["F2F", "ONLINE", "ALM", "HYBRID"]
    room: str | None             # None when modality is ONLINE/ALM

class Room(BaseModel):
    room_code: str
    building: str
    capacity: int
    room_type: Literal["CLASSROOM", "COMPUTER_LAB", "SPECIALIZED_LAB"]
    resources: dict[str, int | bool]   # e.g. {"computers": 40, "internet": True}

class Section(BaseModel):
    section_code: str
    headcount: int                # default 40 if not authored for a given section

class CourseProfile(BaseModel):
    course_code: str
    comlab_requirement: Literal["REQUIRED", "STRONGLY_PREFERRED", "PREFERRED", "NOT_NEEDED"] = "NOT_NEEDED"
    specialized_resource: str | None = None
    specialized_requirement: Literal["REQUIRED", "STRONGLY_PREFERRED", "PREFERRED", "NOT_NEEDED"] = "NOT_NEEDED"
    min_resources: dict[str, int] = {}
```

**Defaults for missing data** (both confirmed choices — safe-default, not strict-error):
- Course missing from `course_profiles.json` -> `CourseProfile(course_code=..., )` all defaults
  (general classroom, no special requirement, no priority boost).
- Section missing from `sections.json` -> `headcount = 40`.

## 6. Hand-Authored Inputs (test-scenario support)

Three plain files, independent of the real xlsx import, editable by hand for any test scenario
(e.g. "4 COMLABs and a handful of instructors"):

- `rooms.json` — the room roster the solver may assign into. For the test slice this is a small
  hand-written set (e.g. 4 COMLABs + 2 general rooms), matching the `Room` schema above. This is
  necessary infrastructure, not a workaround — the real workbooks have no room-capability data at
  all, so this file is required at any scale.
- `sections.json` — section_code -> headcount, for capacity checking (H004).
- `course_profiles.json` — course_code -> resource requirement levels, per §5.
- filter config — list of instructor names and/or section codes to include; narrows the fully
  normalized real dataset down to whatever subset the operator wants to work with. The operator
  freely decides the instructor roster and the room roster for any given run — any size, any
  composition, not tied to a fixed "test mode" — this is core solver behavior, not a special case.

## 7. Solver (OR-Tools CP-SAT)

**Decision variable:** for each `Meeting` requiring a physical room, a one-hot choice over valid
candidate `Room`s.

**Hard constraints:**
- H003 — no two meetings share a room during an overlapping day/time window (`NoOverlap` per
  room, built from `[start_time, end_time)` intervals).
- H004 — `room.capacity >= section.headcount`.
- H008 — if `comlab_requirement == REQUIRED` or `specialized_requirement == REQUIRED`, candidate
  rooms are restricted to matching `room_type` (and `min_resources`, when present). If no valid
  room exists, the meeting is reported `UNSATISFIED` with a reason — never a silent failure or a
  crash.
- H009 — meetings with `modality` in `{ONLINE, ALM}` are excluded from room assignment entirely
  (`room = None`).

**Soft objective** (single weighted-sum CP-SAT objective, priorities per parent doc §15, highest
weight first):
1. Satisfy `STRONGLY_PREFERRED` COMLAB/specialized-resource matches wherever a valid room exists.
2. First-year priority (S001): when two meetings contend for the same scarce COMLAB slot and
   neither has a `REQUIRED` resource claim, prefer the meeting whose `section.year_level == 1`.
   Required specialized resources always outrank this (S002) — enforced structurally, since
   REQUIRED meetings have their candidate room set restricted before this tie-break ever applies.
3. `PREFERRED`-level resource matches (projector, internet, etc.) — small weight.
4. Prefer capacity-appropriate rooms (S007) — avoid assigning a 40-capacity COMLAB to a
   15-student section when a smaller appropriate room is free — smallest weight.

One CP-SAT model, one solve. Not staged into multiple sequential solves — simplest correct
approach at this scale; revisit only if weight-tuning between tiers becomes unmanageable.

**Infeasibility explanation:** ~~use CP-SAT's assumption literals (`AddAssumption` /
`SufficientAssumptionsForInfeasibility`)~~ **(superseded during implementation, see below)**
so that when a meeting cannot be satisfied, CASS can report *why* (e.g. "COMLAB 1: occupied";
"COMLAB 2: capacity insufficient") rather than a bare "no solution" — directly satisfying parent
doc §40-41.

**Implementation update (Task 14):** the escape-valve design actually used (every meeting gets an
"unassigned" boolean with a huge negative objective weight, rather than a hard must-assign
constraint) keeps the model provably always feasible — CP-SAT's assumption-based infeasibility
API is for explaining a genuinely *infeasible* model, which this design deliberately never
produces. Explanations are instead generated post-solve by a plain heuristic
(`explain_unsatisfied`, `prototype/solver/room_allocator.py`): for each candidate room, report
why it was structurally excluded (capacity, required type, missing resource) or, if it was a
valid candidate but simply not chosen, report it as lost to a higher-priority assignment. This is
simpler than the assumption-literal approach and satisfies the same requirement (§40-41) without
needing the model to ever go infeasible.

## 8. Import / Normalize / Validate

- Day-faculty importer and night-faculty importer are separate functions (different row
  offsets/block depths) producing the same canonical `Meeting` shape.
- Room-utilization importer is used for cross-validation only in this slice (does its
  "who's using this room, when" agree with the faculty-sheet version?) — it is explicitly NOT the
  source of room capability data (§4 confirms that data doesn't exist in any workbook).
  **Implementation note (found in final review):** the importer itself is built and tested
  (`prototype/importers/room_utilization_importer.py`) and parses the real workbook correctly,
  but the actual comparison logic — checking its output against faculty-derived `Meeting`s and
  reporting disagreements — was never wired into the pipeline (`cli.py`/`validators/`) in this
  MVP slice. The importer exists so the parser is proven against a third real file shape and the
  records are ready; the cross-validation comparison itself is descoped, not silently dropped —
  a real follow-up task, not a bug in this slice.
- Modality inference: if a block's room-field text matches `"Alternative Learning Modality"`
  (case-insensitive substring), set `modality = ALM` (or `ONLINE`, if a later real example
  distinguishes them) and `room = None`; otherwise treat the text as a literal room code and
  `modality = F2F`.
- Year-level inference: parse the leading digit following the program/major code in `section`
  (e.g. `"BIT COMP - 2C 26"` -> `year_level = 2`). Flag any section code that doesn't match the
  expected pattern in the validation report rather than guessing silently.
- Validator produces a report (list of findings), not an exception, covering: instructor/section/
  room double-booking, malformed time ranges, room codes referenced in the real data but absent
  from `rooms.json`, duplicate meetings, missing required fields.

### 8b. Friday-Online Guard

A currently-active real university policy: Friday classes are online-only, no physical room
needed. Confirmed already present in the real data itself (e.g. `RM 29`'s Friday column shows
`"Alternative Learning Modality CME 5"` instead of a room code — picked up automatically by the
modality-inference rule in §8).

To make this hold regardless of data source (real import AND hand-authored test meetings), one
explicit normalization-time rule ships in this slice:

```python
if meeting.day == "FRIDAY":
    meeting.modality = "ONLINE"
    meeting.room = None
```

Applied after modality inference, before validation/solving — so the solver never attempts to
allocate a room for a Friday meeting, however that meeting's data originated. This is a single
hardcoded guard, not the general Policy Engine: no toggle, no reversibility, no base+override
layering, no scope/date-range targeting (doc §23-27). It exists because the policy is real and
active today, not because Phase 5 is being pulled forward. When the real Policy Engine is built,
this guard is replaced by an equivalent `ONLINE_ONLY` policy record scoped to Friday — swapping
it out should be a small, isolated change precisely because it's kept this simple now.

## 9. Output — `CASS_FINAL_SCHEDULE.xlsx`

Built with `xlsxwriter` (parent doc's pick — supports the merged-cell spans needed for a visual
timetable grid). Sheets in this slice:

- **ROOM - <room_code>** — one sheet per room (mirroring the real
  `DAY and NIGHT CLASS ROOM UTILIZATION.xlsx` shape exactly), MON-SUN x time grid, showing
  instructor/course/section per occupied cell.
- **INSTRUCTOR - <name>** — one sheet per instructor, MON-SUN x time grid, classes spanning their
  true duration visually (parent doc §48).
- **SECTION SCHEDULES** — same grid style, one sheet per section.
- **CONFLICTS** — the validator's findings, plus any meetings the solver reported `UNSATISFIED`.
- **SUMMARY** — counts (meetings solved / unsatisfied) and resource-shortfall bottlenecks in the
  parent doc's style, e.g. "COMLAB demand: 540 min, available: 360 min, shortfall: 180 min/week."

Deferred to later phases: schedule versioning, comparison, audit trail, unassigned-classes sheet,
solver-summary sheet (parent doc §49).

## 10. Testing Plan

pytest, adapting parent doc §61 scenarios A-I to this slice's merged Phase 3+4 scope:

- **Sufficient rooms** — all meetings receive a valid room.
- **Room conflict** — two meetings compete for one room; exactly one gets it, the other is
  reported `UNSATISFIED` (not a crash, not silently dropped).
- **First-year priority** — BSIT-1A Programming vs. a 4th-year theory-heavy class contending for
  one COMLAB, neither with a `REQUIRED` claim: first-year wins.
- **Required overrides first-year** — same contention, but the 4th-year class has a `REQUIRED`
  specialized resource unavailable elsewhere: required resource wins (S002).
- **Capacity violation** — section headcount exceeds every candidate room's capacity: rejected,
  not silently placed.
- **COMLAB oversubscription** — total COMLAB demand exceeds available COMLAB capacity: solver
  reports the shortfall with real numbers (parent doc §41 style), not just "failed."

Plus importer-level tests: each real workbook parses into the expected canonical record count,
spot-checked against a handful of manually-verified meetings; block-parsing survives blank
hour-slots and multi-hour spans without misaligning columns.

## 11. Repository Structure

```
CASS/
├── cass-plan.txt                                    (existing parent doc)
├── CASS-context-xlsx-data/                          (existing real data)
├── docs/
│   └── specs/
│       └── 2026-08-25-cass-mvp-design.md            (this document)
├── sample-data/
│   ├── original/
│   └── normalized/
├── prototype/
│   ├── importers/
│   ├── normalizers/
│   ├── validators/
│   ├── solver/
│   └── exporters/
├── tests/
│   ├── importers/
│   ├── constraints/
│   ├── scenarios/
│   └── solver/
└── output/
```

## 12. Technology Stack (confirmed, no changes from parent doc)

- **OR-Tools CP-SAT** — confirmed correct choice. Provides `NoOverlap`/`Cumulative`/
  `OptionalInterval` (room-conflict and resource-quantity constraints natively) and
  assumption-based infeasibility explanation, which maps directly onto this project's
  explainability requirement (§40-41). Preferred over Timefold (heuristic, weaker infeasibility
  proofs) and MiniZinc (adds a second toolchain for no real gain at this scale).
- pandas, openpyxl (import), xlsxwriter (export), Pydantic (schemas), pytest (tests) — all
  confirmed as-is.
- Django/DRF/PostgreSQL/React/TypeScript/Celery/Redis/Docker — correctly deferred, no work in
  this slice.

## 13. Open Items Carried Forward (not blocking this slice)

- Exact modality-text patterns beyond `"Alternative Learning Modality"` may surface once more of
  the room-utilization workbook is inspected — importer should treat this as a configurable
  pattern list, not a single hardcoded string.
- Section-code year-level parsing pattern is inferred from one example
  (`"BIT COMP - 2C 26"`); should be re-verified against a broader sample during implementation.
