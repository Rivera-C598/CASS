# CASS CLI Manual (Windows + Git Bash)

This manual explains how to run the CASS MVP from VS Code using Git Bash,
what each input file contains, how to run a complete allocation, and how to
limit a run to selected instructors, sections, or rooms.

## 1. What the MVP does

CASS reads meetings that already have an instructor, section, day, start time,
and end time. Fixed mode preserves those values. Opt-in flexible mode keeps the
day and original outer time window but may shorten or slide a contiguous block
to improve weekly offering coverage.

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
  --corrections "sample-data/corrections.approved.json" \
  --scheduling-policy "sample-data/scheduling_policy.approved.json" \
  --room-utilization-xlsx \
    "CASS-context-xlsx-data/DAY and NIGHT CLASS ROOM UTILIZATION.xlsx"
```

The optional scheduling-policy file seeds approved ownership-compatible room
requests. The optional utilization workbook is copied into the session and
cross-matched against faculty meetings using course, section, day, and exact
original time. Trustworthy matches become soft offering-room preferences;
they preserve familiar placements when possible but never act as locks or
override coverage, ownership, explicit requests, or travel avoidance.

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
  "minimum_weekly_meetings_per_offering": 1,
  "num_search_workers": 8,
  "final_stage_reserve_seconds": 600,
  "instructor_room_preferences": {},
  "instructor_preferences": {
    "Rivera, Charlie Shane": {
      "preferred_room_codes": ["COMLAB 204"],
      "preferred_room_types": ["COMPUTER_LAB"],
      "preferred_zones": ["COT"]
    }
  }
}
```

Flexible mode keeps the original day and outer time window, but may trim or
slide a contiguous block within that window. Extra repetitions may be dropped
after the exact instructor/course/section has weekly coverage. Review the
generated `ADJUSTMENTS` worksheet before publishing.

`num_search_workers` controls CP-SAT's native parallel search. The approved
policy uses 8 workers for stable performance on a typical desktop. Increasing
it beyond the available CPU cores can make a large run slower rather than
faster.

`final_stage_reserve_seconds` prevents the teaching-minutes stage from
consuming the entire global time budget. CASS reserves up to this many seconds
(but never more than half of the time still available) for the final
convenience stage. If teaching minutes are not proven optimal before that
boundary, CASS freezes the best valid incumbent, optimizes convenience with
the reserved time, and honestly reports the overall run as `FEASIBLE`. Use `0`
to restore the old proof-first behavior.

`owner_minimum_meeting_minutes` is the minimum retained duration when an
owner's longer block is trimmed. An original owner meeting already shorter
than that value remains eligible and keeps its full original duration.

`instructor_room_preferences` is optional; use `{}` when nobody has requested
a room. Copy instructor names exactly from `extracted/instructors.list.json`
and room codes exactly from `config/rooms.catalog.json`. CASS first maximizes
how many requesting instructors receive their room at least once, then how many
of their meetings use it. The request is still soft and cannot override room
ownership, weekly coverage, or retained teaching minutes. If an instructor owns
a room, their requested room must be one of their owned rooms.

`instructor_preferences` is the expanded form. `preferred_room_types` can make
an instructor prefer any COMLAB even for a lecture, while genuine course-level
`REQUIRED` laboratory constraints still take priority. `preferred_zones` uses
the room catalog's optional `location_zone` value.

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
  "offerings": [],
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
  "offerings": [],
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

`offerings` can narrow a run to exact instructor/course/section tuples. Copy
objects from `extracted/offerings.list.json`. This is the correct way to select
one instructor's laboratory subject without also selecting that instructor's
lecture subjects.

### Course priority and room desirability

Edit the session snapshots when experimenting:

```text
config/course_profiles.catalog.json
config/rooms.catalog.json
config/sections.catalog.json
```

After rebuilding the master operational inputs, review
`sample-data/operational/course_classification.review.json`. It lists every
course with its current category, coverage tier, and laboratory requirements;
the build manifest reports how many remain `OTHER`/unclassified.

A major or critical course profile can include:

```json
{
  "course_code": "CC 112 L",
  "comlab_requirement": "REQUIRED",
  "specialized_resource": null,
  "specialized_requirement": "NOT_NEEDED",
  "min_resources": {},
  "subject_category": "MAJOR",
  "coverage_priority": "CRITICAL"
}
```

Use `HIGH` for ordinary major subjects and `NORMAL` for GEC/other subjects.
`REQUIRED` is a hard room-type constraint; `STRONGLY_PREFERRED` remains soft.
When `coverage_priority` is omitted, CASS derives `CRITICAL` from a REQUIRED
room/resource need and `HIGH` from `subject_category: "MAJOR"`; an explicit
value always wins.

`allowed_room_types` is a hard eligibility list. GEC profiles use
`["CLASSROOM"]` so they can never consume a COMLAB or specialized lab merely
because the global solver has an open slot there. PATHFit profiles allow
classrooms as a fallback but strongly prefer a specialized room carrying the
`gym` resource.

A room can also carry `allowed_course_codes`, which is a hard room-side
restriction. The operational Kadasig configuration represents the one large
gym as six concurrently bookable zones. Every zone allows only `PATHFit 1`,
`PATHFit 2`, and `PATHFit 3`; ordinary lectures can never be assigned there.
The unnumbered `Kadasig Gym` source value is treated as an unspecified zone,
not a seventh physical scheduling zone.

`unavailable_days` is another hard room-side constraint. For example,
`"unavailable_days": ["SATURDAY"]` removes that room from every Saturday
meeting's candidate set. Imported locked assignments are rejected if they try
to use the room on an unavailable day. A day can be reserved for one instructor
by pairing that constraint with, for example,
`"reserved_instructor_by_day": {"SATURDAY": "Mata, John Loie"}`. The named
instructor may use the room that day while every other instructor remains
excluded. The approved catalog uses this reservation for RM 41 on Saturday.

The approved room catalog also uses `travel_penalty` to encode the current
office-proximity order. Lower is nearer: ED 204 (`0`), ED 105-108 (`10`), CEAS
(`20`), RM 27 (`30`), RM 29 (`40`), fourth-floor rooms (`50`), COMLAB 202-204
(`60`), RM 34-43 (`70`), OLD ADMIN/TESDA (`80`), and COMLAB 201 (`90`).
Grandstands remain last-resort rooms at `100`; EN-CME 102 provisionally uses
`50` with zone `UNKNOWN` until its location is confirmed.

When Kadasig is reserved for an event, omit all six `KADASIG GYM` codes from
`config/selection.json`. Because a non-empty `rooms` list is an allowlist, list
only the rooms that are actually available for that session. PATHFit then
falls back to eligible classrooms instead of becoming structurally impossible.

A distant but viable room can remain available as a last resort:

```json
{
  "room_code": "GRANDSTAND 2",
  "building": "UNSPECIFIED",
  "capacity": 30,
  "room_type": "CLASSROOM",
  "resources": {},
  "owner_instructor": null,
  "location_zone": "GRANDSTAND",
  "use_priority": "LAST_RESORT",
  "travel_penalty": 100
}
```

### Experimental two-stage workflow

For the first pass, select only the exact COMLAB offerings in
`config/selection.json` and select only the COMLAB rooms. Run normally, then
copy the generated report path.

For the second pass, change the selected rooms to lecture/specialized rooms and
either clear `offerings` (all remaining offerings) or list the exact second-pass
offerings. Import the first result as immutable locks:

```bash
python -m prototype.session run \
  "sessions/YYYY-MM-DD_HH-MM-SS_session-name" \
  --lock-from-report \
  "sessions/YYYY-MM-DD_HH-MM-SS_session-name/reports/CASS_SCHEDULE_TIMESTAMP.report.json" \
  --time-limit-seconds 500
```

CASS stores the imported locks in `config/locked_assignments.json`, excludes
their complete offerings from the second solve, blocks the locked instructor
and section times, and exports old and new assignments together. Locked entries
are labeled `LOCKED`. Set that file back to `[]` to start an unlocked run.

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
and original room text for each meeting. Fixed mode preserves day and time;
flexible mode preserves the day and treats the original time as the outer
window in which CASS may slide or shorten the meeting.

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
    "drop": true,
    "expected_matches": 1,
    "note": "Confirmed duplicate source record."
  }
]
```

`expected_matches` prevents a correction from silently changing the wrong
number of records. Every correction must use exactly one action: a non-empty
`set` object to replace fields, or `"drop": true` to remove a confirmed
duplicate or invalid source record. Dropped records remain visible in the
correction audit with their original contents and approval note.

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
