# Flexible-Time Weekly Coverage Design

> **Status:** Approved for implementation
> **Date:** 2026-08-26
> **Scope:** Opt-in compression of physical meeting blocks to maximize weekly offering coverage.

## Purpose

The fixed-time allocator can optimally place individual source blocks while still leaving every
weekly block of an instructor/course/section offering without a room. Flexible mode instead makes
weekly offering coverage the primary goal.

An **offering** is the exact tuple `(instructor, course_code, section)`. Every offering with at
least one F2F/HYBRID source block should receive at least one physical meeting per week whenever
the selected rooms and source availability windows make that mathematically possible.

## Approved Rules

- The mode is opt-in. Fixed-time behavior remains the default.
- Days and outer availability windows remain fixed.
- A selected block is one contiguous sub-interval inside its original window.
- Boundaries use 30-minute increments.
- Ordinary active blocks have a 60-minute minimum.
- Owner active blocks have a 120-minute minimum and remain restricted to owned rooms.
- An owned room remains shareable outside the owner's selected sub-interval.
- Extra weekly repetitions may be shortened or dropped after an offering has one covered block.
- Instructor, section, and room intervals may never overlap.
- Impossible coverage uses an explicit escape variable and report; it never makes the model crash.
- An instructor may request one active room through `instructor_room_preferences`.
- Requested rooms are soft preferences: they may rearrange otherwise equivalent placements but
  may never reduce offering coverage, owner coverage, or retained teaching minutes.
- Room ownership remains a hard restriction. An owner's preference must name one of that
  instructor's owned rooms.

## Objective Order

1. Maximize covered offerings.
2. Among equal coverage, maximize covered owner offerings.
3. Preserve owner instructional minutes.
4. Preserve total instructional minutes.
5. Maximize the number of requesting instructors who receive their requested room at least once.
6. Maximize total meetings placed in requested rooms.
7. Minimize gaps and start-time movement while applying existing room-resource and capacity
   preferences.

Each completed higher stage is fixed before solving the next stage, avoiding hand-maintained
cross-tier coefficients.

## Session Policy

New sessions contain `config/scheduling_policy.json`:

```json
{
  "flexible_time": false,
  "slot_minutes": 30,
  "minimum_meeting_minutes": 60,
  "owner_minimum_meeting_minutes": 120,
  "minimum_weekly_meetings_per_offering": 1,
  "instructor_room_preferences": {
    "Rivera, Charlie Shane": "COMLAB 204"
  },
  "instructor_preferences": {}
}
```

Set `flexible_time` to `true` for this mode. Existing sessions without the file retain fixed mode.
Instructor and room values must exactly match `extracted/instructors.list.json` and the active
`config/rooms.catalog.json`. An empty object means no instructor-specific request.

The owner minimum constrains trimming of longer source blocks. It does not invalidate an owner
meeting whose original duration is already shorter; such a meeting remains eligible at its full
original duration.

## Output and Audit

The exported grids use adjusted times. An `ADJUSTMENTS` worksheet and JSON run report preserve:

- original and scheduled time;
- assigned room;
- minutes retained/removed;
- adjusted, unchanged, dropped-repeat, or uncovered outcome;
- human-readable reason.

Dropped repetitions do not count as uncovered offerings. SUMMARY reports both block-level results
and offering-level weekly coverage.
