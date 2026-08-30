# Scheduling Context and Two-Stage Continuation Design

> **Status:** Experimental implementation
> **Date:** 2026-08-26

## Purpose

CASS must distinguish requirements belonging to an exact course offering from preferences
belonging to an instructor or room. It must also support a second allocation pass without
moving meetings finalized in the first pass.

An offering is the exact tuple `(instructor, course_code, section)`. This prevents an instructor
who teaches both laboratory and lecture subjects from being included or excluded as one unit.

## Scheduling Context

Course profiles add:

- `subject_category`: `MAJOR`, `GENERAL_EDUCATION`, or `OTHER`;
- `coverage_priority`: `CRITICAL`, `HIGH`, or `NORMAL`.

If `coverage_priority` is omitted, a REQUIRED room/resource need defaults to
`CRITICAL`, a `MAJOR` subject defaults to `HIGH`, and everything else defaults
to `NORMAL`. Operators may override the derived value explicitly.

Rooms add:

- `location_zone`: optional operator-defined zone;
- `use_priority`: `NORMAL` or `LAST_RESORT`;
- `travel_penalty`: a non-negative soft cost;
- `unavailable_days`: days excluded as a hard constraint;
- `reserved_instructor_by_day`: an optional day-to-instructor mapping that lets
  the named instructor use an otherwise unavailable room while keeping every
  other instructor out that day.

Sections add an optional `program_code`. It is audit metadata for now and enables future
prospectus-driven defaults without parsing meaning from section-name strings.

Flexible scheduling policies add per-instructor lists of preferred room codes, room types, and
zones. These are soft preferences below offering coverage, ownership, and retained minutes.

## Objective Order

When configured, flexible mode solves lexicographically in this order:

1. maximize `CRITICAL` offering coverage;
2. maximize `HIGH`/major offering coverage;
3. maximize total weekly offering coverage;
4. maximize owner offering coverage;
5. preserve owner teaching minutes;
6. maximize requesting instructors receiving a specifically requested room at least once;
7. maximize total specifically requested-room assignments;
8. maximize offerings receiving their preferred room type at least once;
9. maximize total preferred-room-type assignments;
10. preserve total teaching minutes;
11. optimize compactness, start-time movement, zone preferences, ordinary resource
   preferences, capacity fit, and avoidance of last-resort rooms.

Stages with no applicable records are omitted. A higher completed stage is fixed before the next
stage begins.

## Exact Offering Selection

`config/selection.json` accepts an optional `offerings` array. Empty means no restriction on that
axis. Each object must exactly match `extracted/offerings.list.json`.

```json
{
  "instructors": [],
  "sections": [],
  "rooms": ["COMLAB 201", "COMLAB 202"],
  "offerings": [
    {
      "instructor": "Instructor, One",
      "course_code": "CC 112 L",
      "section": "BSIT 1A - 26"
    }
  ]
}
```

Instructor, section, and offering filters combine with AND semantics.

## Two-Stage Continuation

The first pass selects only offerings intended for its room group. Its report can then be imported
into a later run with `--lock-from-report`. Every scheduled physical assignment becomes immutable.

The continuation run:

- removes offerings already represented by locks from new decision variables;
- adds fixed no-overlap intervals to the locked instructor and section calendars;
- blocks the locked room too when that room is active in the continuation run;
- may use a different active room subset;
- exports locked and newly scheduled meetings together, marking locks as `LOCKED`.

Locks are copied to `config/locked_assignments.json` and snapshotted per run. Unknown offerings,
unknown rooms, duplicates, malformed times, and overlapping instructor/section/room locks are
rejected before solving.

## Non-goals

- Automatically inferring major/GEC status from course names.
- Treating historical room text as authoritative.
- Importing every university prospectus in this iteration.
- Modeling building-to-building travel feasibility; current zones and travel penalties are soft
  room desirability inputs only.
