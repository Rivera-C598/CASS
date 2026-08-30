# CASS — Classroom Allocation & Scheduling System

CASS imports existing faculty meetings, allocates suitable physical rooms with OR-Tools CP-SAT,
and exports room, instructor, and section schedules to Excel. Fixed-time allocation is the
default. An opt-in flexible mode may shorten or slide a contiguous meeting inside its original
day/time window to maximize weekly instructor/course/section coverage; it never changes the day.

For a beginner-friendly walkthrough of every input file and complete Windows Git Bash commands,
see [CASS CLI Manual](docs/CLI_MANUAL.md).

The easiest operator workflow is now a reproducible session:

```bash
python -m prototype.session create \
  --name "cot-day" \
  --faculty-xlsx "CASS-context-xlsx-data/COT DAY FACULTY SCHEDULE.xlsx" \
  --corrections "sample-data/corrections.approved.json" \
  --scheduling-policy "sample-data/scheduling_policy.approved.json" \
  --room-utilization-xlsx "CASS-context-xlsx-data/DAY and NIGHT CLASS ROOM UTILIZATION.xlsx"
```

Edit the printed session's `config/selection.json`, then run:

```bash
python -m prototype.session run "sessions/YYYY-MM-DD_HH-MM-SS_cot-day"
```

For flexible weekly-coverage optimization, edit the new session's
`config/scheduling_policy.json` and set `"flexible_time": true`. Ordinary
active blocks remain at least 60 minutes, owner blocks at least 120 minutes,
and boundaries use 30-minute increments. Review the generated `ADJUSTMENTS`
worksheet before publishing. Use at least `--time-limit-seconds 120` and only
treat `OPTIMAL / YES` output as final.

Flexible sessions may also request a room for an instructor in the same file:

```json
"instructor_room_preferences": {
  "Rivera, Charlie Shane": "COMLAB 204"
}
```

Use exact values from `extracted/instructors.list.json` and
`config/rooms.catalog.json`. This preference can swap otherwise valid room
placements, but it never outranks weekly coverage, ownership, or retained
teaching minutes.

The expanded preference form can request any room of a type or zone, including
COMLAB convenience for lecture subjects:

```json
"instructor_preferences": {
  "Rivera, Charlie Shane": {
    "preferred_room_codes": [],
    "preferred_room_types": ["COMPUTER_LAB"],
    "preferred_zones": ["COT"]
  }
}
```

Flexible mode also supports `CRITICAL`/`HIGH`/`NORMAL` course coverage,
`LAST_RESORT` rooms, exact offering selection, and continuation runs that lock
an earlier schedule. See [Scheduling Context and Two-Stage Continuation Design](docs/specs/2026-08-26-scheduling-context-and-continuation-design.md).

While solving, the CLI displays the current optimization stage, elapsed time,
and `time budget used`. That percentage measures the configured solver time
limit; it is not a guessed completion percentage. CP-SAT cannot reliably predict
how close an unfinished search is to proving the best possible schedule.

## Quick operational test

Install Python 3.11+ and the project dependencies:

```powershell
python -m pip install -r requirements.txt
```

Generate a self-contained demonstration:

```powershell
python -m prototype.demo
```

The command creates:

```text
output/demo/
├── inputs/
│   ├── DEMO_FACULTY_SCHEDULE.xlsx
│   ├── rooms.json
│   ├── sections.json
│   └── course_profiles.json
└── CASS_DEMO_SCHEDULE.xlsx
```

Open `output/demo/CASS_DEMO_SCHEDULE.xlsx`. It contains per-room, per-instructor, and per-section
timetables plus `INSTRUCTOR COLORS`, `CONFLICTS`, and `SUMMARY` sheets. Assigned timetable blocks
use deterministic pastel instructor colors, with black or white text selected automatically for contrast.
Timetable sheets are configured to print on one portrait Folio (8.5 × 13 inch) page.
The demo intentionally includes a Friday class;
it is converted to ONLINE and receives no physical room.

Run the automated verification suite with:

```powershell
python -m pytest -q
```

Real-workbook integration tests run when `CASS-context-xlsx-data/` is present locally. The folder
is intentionally not committed because it contains real university scheduling data.

## Extract real workbook data for review

Generate a provenance-aware JSON package without inventing missing university facts:

```powershell
python -m prototype.extract_review_data `
  --data-dir "CASS-context-xlsx-data" `
  --output-dir "sample-data\extracted"
```

Start with `sample-data/extracted/review_questions.json`, then review `rooms.draft.json`,
`sections.draft.json`, and `course_profiles.draft.json`. Null capacities, buildings, and
headcounts are intentional: the supplied workbooks do not contain those facts, and CASS refuses
to disguise a fallback as authoritative production data. Every normalized meeting retains its
source workbook, worksheet, and time-cell coordinate in `meetings.normalized.json`.

## Run against real schedules

Build the reviewed trial inputs from the extracted workbook data and approved
temporary assumptions:

```powershell
python -m prototype.extract_review_data `
  --data-dir "CASS-context-xlsx-data" `
  --output-dir "sample-data\extracted" `
  --corrections "sample-data\corrections.approved.json"

python -m prototype.build_operational_inputs `
  --extracted-dir "sample-data\extracted" `
  --assumptions "sample-data\operational_assumptions.approved.json" `
  --output-dir "sample-data\operational"
```

```powershell
python -m prototype.cli `
  --faculty-xlsx `
    "CASS-context-xlsx-data\COT DAY FACULTY SCHEDULE.xlsx" `
    "CASS-context-xlsx-data\COT NIGHT FACULTY SCHEDULE.xlsx" `
  --rooms "sample-data\operational\rooms.json" `
  --sections "sample-data\operational\sections.json" `
  --course-profiles "sample-data\operational\course_profiles.json" `
  --filter "sample-data\operational\filter.json" `
  --corrections "sample-data\corrections.approved.json" `
  --output "output\CASS_TRIAL_SCHEDULE.xlsx" `
  --time-limit-seconds 120
```

Edit the filter JSON to restrict a run to selected instructors and/or sections.
Original faculty-sheet room labels are ignored by default because they are
non-authoritative placeholders. Use `--validate-source-rooms` only when testing a
source whose room fields are known to be accurate.

Do not use invented values for a production run. Obtain authoritative room capacities,
room/resource types, section headcounts, and course requirements from the university. Editable
starting shapes are provided under `sample-data/templates/`.

## Required input files

### `rooms.json`

An array of rooms the solver may use:

```json
[
  {
    "room_code": "COMLAB 1",
    "building": "COT",
    "capacity": 40,
    "room_type": "COMPUTER_LAB",
    "resources": {"computers": 40, "internet": true},
    "owner_instructor": "Instructor, One"
  }
]
```

Room types are `CLASSROOM`, `COMPUTER_LAB`, or `SPECIALIZED_LAB`. Room codes must be unique.
`owner_instructor` is optional; use `null` or omit it for an unowned room. The name must exactly
match the canonical instructor name in the imported schedule. An owner's physical meetings stay
in rooms they own and take priority there, but non-owners may use the room when no owner meeting
overlaps.

When regenerating operational inputs, store ownership in the approved assumptions so it is not
overwritten:

```json
{
  "room_owner_overrides": {
    "COMLAB 1": "Instructor, One"
  }
}
```

### `sections.json`

```json
[
  {"section_code": "BSIT 1A - 26", "headcount": 35}
]
```

An omitted section receives the documented safe default headcount of 40.

### `course_profiles.json`

```json
[
  {
    "course_code": "PROG101",
    "comlab_requirement": "STRONGLY_PREFERRED",
    "specialized_requirement": "NOT_NEEDED",
    "min_resources": {"computers": 35}
  }
]
```

Requirement levels are `REQUIRED`, `STRONGLY_PREFERRED`, `PREFERRED`, and `NOT_NEEDED`. A course
omitted from this file defaults to no special room requirement.

### `filter.json` (optional)

```json
{
  "instructors": ["Instructor Name"],
  "sections": ["BSIT 1A - 26"]
}
```

When both lists are non-empty, they combine as AND.

## Reading the result

The `SUMMARY` sheet reports:

- processed, assigned, and unsatisfied meeting counts;
- solver status, runtime, objective value, and best bound;
- whether optimality was proven;
- coarse weekly COMLAB theoretical capacity plus post-allocation occupancy,
  residual capacity, unserved demand, and residual shortfall estimates.

The post-allocation figures subtract every meeting actually placed in a COMLAB,
including an owner's ordinary class. They remain weekly aggregate estimates,
not proof that capacity exists in the exact day/time slot where it is needed.

Only treat an output as final when `Solver status: OPTIMAL`, `Optimal: YES`, and the `CONFLICTS`
sheet contains no unresolved error. A `FEASIBLE` result is usable as a draft but means the time
limit expired before optimality was proven; increase `--time-limit-seconds` or rerun.

`HYBRID` meetings consume physical rooms. `ONLINE` and `ALM` meetings do not.

## Current boundary

Built now: real XLSX import, normalization, validation reporting, Friday-online enforcement,
room/resource allocation, COMLAB summary signal, Excel export, CLI, and reproducible demo.

Deferred: full day/time generation, reversible policy engine, repair/versioning workflow, UI,
database/backend, and syllabus intelligence. Room-utilization extraction is implemented, but
automatic comparison with faculty sheets remains deferred until authoritative room/course/section
alias and scope rules are available; the current real workbooks disagree too broadly for a raw
comparison to be operationally useful.
