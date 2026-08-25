# CASS CLI Manual (Windows + Git Bash)

This manual explains how to run the CASS MVP from VS Code using Git Bash,
what each input file contains, how to run a complete allocation, and how to
limit a run to selected instructors, sections, or rooms.

## 1. What the MVP does

CASS is currently a **fixed-timetable room allocator**. It reads meetings that
already have an instructor, section, day, start time, and end time. It preserves
those values and assigns physical rooms without double-booking a room.

It does not yet invent or rearrange meeting days and times.

## 2. Open the project and activate Python

Open Git Bash in VS Code and move to the repository:

```bash
cd /c/Users/user/Documents/me/Websites/CASS
```

Create the virtual environment once:

```bash
python -m venv .venv
```

Activate it whenever a new Git Bash terminal does not already show `(.venv)`:

```bash
source .venv/Scripts/activate
```

Install dependencies inside the activated environment:

```bash
python -m pip install -r requirements.txt
```

Confirm that CASS and its dependencies work:

```bash
python -m prototype.demo
```

The demo output is `output/demo/CASS_DEMO_SCHEDULE.xlsx`.

## Preferred workflow: create and run a session

A session keeps one scheduling job self-contained. It copies the supplied
faculty workbook(s), extracts their context, snapshots the current master
catalogs, stores your selections, and keeps timestamped outputs and reports.

### Create a session from one day workbook

```bash
python -m prototype.session create \
  --name "cot-day" \
  --faculty-xlsx "CASS-context-xlsx-data/COT DAY FACULTY SCHEDULE.xlsx" \
  --corrections "sample-data/corrections.approved.json"
```

### Create a session from day and night workbooks

```bash
python -m prototype.session create \
  --name "cot-complete" \
  --faculty-xlsx \
    "CASS-context-xlsx-data/COT DAY FACULTY SCHEDULE.xlsx" \
    "CASS-context-xlsx-data/COT NIGHT FACULTY SCHEDULE.xlsx" \
  --corrections "sample-data/corrections.approved.json"
```

By default, creation snapshots these existing master catalogs:

- `sample-data/operational/rooms.json`
- `sample-data/operational/sections.json`
- `sample-data/operational/course_profiles.json`

The command prints the new directory, for example:

```text
sessions/2026-08-25_14-30-00_cot-day
```

Inside it, review:

```text
config/selection.json
config/scheduling_policy.json
extracted/instructors.list.json
extracted/sections.list.json
extracted/courses.list.json
reports/extraction_report.json
```

Fixed-time mode is the default. To enable flexible weekly-coverage scheduling,
edit `config/scheduling_policy.json`:

```json
{
  "flexible_time": true,
  "slot_minutes": 30,
  "minimum_meeting_minutes": 60,
  "owner_minimum_meeting_minutes": 120,
  "minimum_weekly_meetings_per_offering": 1
}
```

Flexible mode keeps the original day and outer time window, but may trim or
slide a contiguous block within that window. Extra repetitions may be dropped
after the exact instructor/course/section has weekly coverage. Review the
generated `ADJUSTMENTS` worksheet before publishing.

During a run, CASS prints a live solver indicator such as:

```text
Solving [2/5] owner offering coverage | optimizing | elapsed 37s/300s | time budget used 12%
```

The stage counter shows which priority is being optimized. `time budget used`
is the percentage of `--time-limit-seconds` already consumed, not an estimated
completion percentage. Constraint solvers cannot reliably predict when they
will finish proving optimality. If the final status is `FEASIBLE`, CASS found a
valid schedule but ran out of time before completing all proofs; `OPTIMAL` is
the publish-ready result.

The default selection means everyone, every section, and every catalog room:

```json
{
  "instructors": [],
  "sections": [],
  "rooms": []
}
```

To choose instructors and rooms, edit only `config/selection.json`:

```json
{
  "instructors": [
    "Instructor, One",
    "Instructor, Two"
  ],
  "sections": [],
  "rooms": [
    "COMLAB 201",
    "COMLAB 202",
    "RM 29"
  ]
}
```

Copy exact instructor names from the session's
`extracted/instructors.list.json`. Copy exact room codes from
`config/rooms.catalog.json`. The session refuses unknown values instead of
silently creating an empty schedule.

Run the session using the directory printed by the create command:

```bash
python -m prototype.session run \
  "sessions/2026-08-25_14-30-00_cot-day"
```

Each run creates a new timestamped workbook under the session's `output/`
directory. It also snapshots that run's selection, resolved rooms, solver
status, counts, and validation findings under `reports/`. You may edit
`config/selection.json` and run the same session again without losing previous
results.

Show session command help:

```bash
python -m prototype.session --help
python -m prototype.session create --help
python -m prototype.session run --help
```

## 3. Data required for a real run

### Faculty schedule workbooks

`--faculty-xlsx` accepts one or more Excel workbooks. The current real-data run
uses both:

- `CASS-context-xlsx-data/COT DAY FACULTY SCHEDULE.xlsx`
- `CASS-context-xlsx-data/COT NIGHT FACULTY SCHEDULE.xlsx`

These workbooks supply the instructor, course, section, day, time, modality,
and original room text for each meeting. CASS treats the meeting day and time
as fixed.

The original COT room text is ignored by default because those values are
non-authoritative placeholders. Do not add `--validate-source-rooms` unless a
future workbook contains room fields known to be accurate.

### `rooms.json` — rooms the solver may use

Current file:
`sample-data/operational/rooms.json`

```json
[
  {
    "room_code": "RM 29",
    "building": "UNSPECIFIED",
    "capacity": 30,
    "room_type": "CLASSROOM",
    "resources": {},
    "owner_instructor": null
  },
  {
    "room_code": "COMLAB 201",
    "building": "UNSPECIFIED",
    "capacity": 30,
    "room_type": "COMPUTER_LAB",
    "resources": {"computers": 30},
    "owner_instructor": "Instructor, One"
  }
]
```

Rules:

- `room_code` must be unique and non-empty.
- `capacity` must be greater than zero.
- `room_type` must be `CLASSROOM`, `COMPUTER_LAB`, or `SPECIALIZED_LAB`.
- `resources` records installed resources or quantities; use `{}` when unknown.
- `owner_instructor` is optional and must exactly match a canonical name from
  `extracted/instructors.list.json`. Use `null` for no owner.
- Only rooms listed in the file passed to `--rooms` can be assigned.

An owner instructor's F2F/HYBRID meetings can only use rooms owned by that
instructor. Owner meetings take priority over visitors, including visitors with
REQUIRED resource needs. The room is still shared normally whenever the owner
has no overlapping meeting. In a session, do not select an owner instructor
while excluding all of that instructor's owned rooms; CASS rejects that setup
instead of silently moving the owner.

### `sections.json` — section enrollment/headcount

Current file:
`sample-data/operational/sections.json`

```json
[
  {
    "section_code": "BSIT 1A - 26",
    "headcount": 30
  }
]
```

The section code must match the normalized section code in the faculty
workbook. A room is excluded when its capacity is lower than the section
headcount. The current value of 30 is a temporary trial assumption.

### `course_profiles.json` — course room requirements

Current file:
`sample-data/operational/course_profiles.json`

```json
[
  {
    "course_code": "CC 112 L",
    "comlab_requirement": "STRONGLY_PREFERRED",
    "specialized_resource": null,
    "specialized_requirement": "NOT_NEEDED",
    "min_resources": {}
  }
]
```

Requirement levels:

- `REQUIRED`: ordinary rooms are not candidates.
- `STRONGLY_PREFERRED`: prefer the requested room type, but allow another room.
- `PREFERRED`: weaker preference.
- `NOT_NEEDED`: no preference or requirement.

Use `min_resources` for hard quantities, for example:

```json
"min_resources": {"computers": 30}
```

### `filter.json` — optional instructor and section selection

Current file:
`sample-data/operational/filter.json`

Process everyone:

```json
{
  "instructors": [],
  "sections": []
}
```

Process selected instructors:

```json
{
  "instructors": [
    "Instructor, One",
    "Instructor, Two"
  ],
  "sections": []
}
```

Process selected sections:

```json
{
  "instructors": [],
  "sections": [
    "BSIT 1A - 26",
    "BSIT 1B - 26"
  ]
}
```

When both lists contain values, a meeting must match both an instructor and a
section. Names and section codes should match the normalized data exactly.

Copy instructor names from `sample-data/extracted/instructors.list.json`.
Filtering is currently exact and case-sensitive, so punctuation, spacing, and
suffixes must match. `instructors.review.json` contains the same canonical
names plus aliases, source workbooks, and observation counts when deeper
review is needed.

### `corrections.approved.json` — approved source corrections

Current file:
`sample-data/corrections.approved.json`

This file applies reviewed corrections before normalization. For example:

```json
[
  {
    "match": {
      "source_workbook": "COT DAY FACULTY SCHEDULE.xlsx",
      "source_sheet": "Palencia, John",
      "source_cell": "G33"
    },
    "set": {
      "start_time": "08:00",
      "end_time": "10:00"
    },
    "expected_matches": 1,
    "note": "Confirmed source correction."
  }
]
```

`expected_matches` prevents a correction from silently changing the wrong
number of records.

## 4. Run the complete COT schedule

Run this from the repository root with `(.venv)` active:

```bash
python -m prototype.cli \
  --faculty-xlsx \
    "CASS-context-xlsx-data/COT DAY FACULTY SCHEDULE.xlsx" \
    "CASS-context-xlsx-data/COT NIGHT FACULTY SCHEDULE.xlsx" \
  --rooms "sample-data/operational/rooms.json" \
  --sections "sample-data/operational/sections.json" \
  --course-profiles "sample-data/operational/course_profiles.json" \
  --filter "sample-data/operational/filter.json" \
  --corrections "sample-data/corrections.approved.json" \
  --output "output/CASS_TRIAL_SCHEDULE.xlsx" \
  --time-limit-seconds 120
```

In Git Bash, the backslash must be the last character on a continued line.
Do not add a space after it.

Open the result:

```bash
start "" "output/CASS_TRIAL_SCHEDULE.xlsx"
```

## 5. Schedule selected instructors using selected rooms

First edit `sample-data/operational/filter.json` and list the instructors.

Then make a separate room roster so the complete generated roster is preserved:

```bash
cp \
  "sample-data/operational/rooms.json" \
  "sample-data/operational/rooms.selected.json"
```

Open `rooms.selected.json` and keep only the rooms that CASS may assign. Run:

```bash
python -m prototype.cli \
  --faculty-xlsx \
    "CASS-context-xlsx-data/COT DAY FACULTY SCHEDULE.xlsx" \
    "CASS-context-xlsx-data/COT NIGHT FACULTY SCHEDULE.xlsx" \
  --rooms "sample-data/operational/rooms.selected.json" \
  --sections "sample-data/operational/sections.json" \
  --course-profiles "sample-data/operational/course_profiles.json" \
  --filter "sample-data/operational/filter.json" \
  --corrections "sample-data/corrections.approved.json" \
  --output "output/CASS_SELECTED_SCHEDULE.xlsx" \
  --time-limit-seconds 120
```

This allocates rooms only to the filtered meetings and only from the selected
room roster. It does not change the instructors' existing days or times.

## 6. Re-extract source data and rebuild trial JSON

You do not need to do this before every allocation. Run it when the source
workbooks, approved corrections, or operational assumptions change.

```bash
python -m prototype.extract_review_data \
  --data-dir "CASS-context-xlsx-data" \
  --output-dir "sample-data/extracted" \
  --corrections "sample-data/corrections.approved.json"

python -m prototype.build_operational_inputs \
  --extracted-dir "sample-data/extracted" \
  --assumptions "sample-data/operational_assumptions.approved.json" \
  --output-dir "sample-data/operational"
```

The build command regenerates `rooms.json`, `sections.json`,
`course_profiles.json`, and `filter.json` inside `sample-data/operational`.
Put durable ownership entries in the assumptions file so regeneration keeps
them:

```json
{
  "room_owner_overrides": {
    "COMLAB 201": "Instructor, One"
  }
}
```

Unknown room codes in `room_owner_overrides` are rejected as likely typos.
Keep one-off files such as `rooms.selected.json` separately named.

## 7. Read the generated workbook

Start with these worksheets:

- `SUMMARY`: total meetings, assigned rooms, unsatisfied meetings, solver
  status, runtime, COMLAB theoretical capacity, scheduled occupancy, residual
  capacity, unserved demand, and residual shortfall.
- `CONFLICTS`: source-data collisions, rejected records, solver warnings, and
  explanations for unassigned meetings.
- `ROOM - ...`: schedule for each assigned room.
- `INSTR - ...`: schedule for each instructor.
- `SEC - ...`: schedule for each section.
- `INSTRUCTOR COLORS`: instructor color legend with the exact fill and
  automatically selected black/white text hex values.

The same instructor uses the same soft pastel color across room, instructor, section, and
adjustments views in one export. CASS measures each generated fill's relative
luminance and chooses whichever of black or white provides stronger text
contrast. Instructor names remain printed inside blocks, so color is an aid
rather than the only identifier.

Room, instructor, and section timetables use portrait Folio paper (8.5 × 13
inches) and fit the complete weekly grid to one printed page. Supporting sheets
also use portrait Folio and fit to one page wide; long conflict, adjustment, or
legend lists may continue onto additional pages vertically.

`OPTIMAL / YES` means the solver proved the complete objective optimal.
`FEASIBLE / NO` means it produced a usable draft but reached its time limit
before proving the complete objective. Increase `--time-limit-seconds` if
needed.

COMLAB residual figures use the returned allocation, so time occupied by an
owner or by an ordinary class is subtracted. They are still coarse weekly
totals; they do not replace the allocator's exact day/time conflict checks.

## 8. Useful commands and troubleshooting

Show every CLI option:

```bash
python -m prototype.cli --help
```

Run automated tests:

```bash
python -m pytest -q
```

If `python` is not found, try `py -3` in place of `python`.

If the prompt does not show `(.venv)`, reactivate it:

```bash
source .venv/Scripts/activate
```

If JSON fails to load, check for missing commas, trailing commas, incorrect
quotes, or duplicate room codes. JSON requires double quotes.

If meetings are unexpectedly missing, verify the exact instructor and section
values in `sample-data/extracted/meetings.normalized.json` and compare them to
`filter.json`.
