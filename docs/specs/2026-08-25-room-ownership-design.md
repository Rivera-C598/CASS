# Room Ownership Design

> **Status:** Implemented
> **Date:** 2026-08-25
> **Scope:** Add institutionally enforced instructor-owned rooms to the CP-SAT allocator.
> **Parent specs:** `2026-08-25-cass-mvp-design.md`; `../../cass-plan.txt`

## 1. Purpose

Some university rooms are assigned to a faculty member for the term. When that instructor has a
physical meeting, the instructor stays in a room they own and cannot be moved to an ordinary room.
The owned room is not permanently exclusive: another instructor may use it whenever no owner
meeting overlaps that time.

This rule is stronger than a soft preference. It has two parts:

1. **Hard placement restriction:** an owner instructor's F2F/HYBRID meeting may only use rooms
   whose `owner_instructor` exactly matches that instructor.
2. **Owner-first conflict priority:** assigning owner meetings outranks assigning any number of
   competing non-owner meetings, including meetings with REQUIRED resources.

The unassigned escape valve remains. Bad or impossible data must produce an explicit UNSATISFIED
result rather than make the whole CP-SAT model infeasible.

## 2. Explicit Non-Goals

- A permanently closed room. Non-owners can use the room while the owner is absent.
- Inferring ownership from historical utilization or old room labels.
- Multiple owners for one room.
- Time-varying, day-varying, or strength-based ownership.
- Moving an owner to a fallback classroom when the owned room is unsuitable or busy.
- A general policy-engine implementation.

An instructor may own more than one room. In that case, their physical meetings may use any of
their owned rooms, but no non-owned room.

## 3. Data Model

`Room` gains one optional field:

```python
class Room(BaseModel):
    room_code: str
    building: str
    capacity: int = Field(gt=0)
    room_type: RoomType
    resources: dict[str, int | bool] = Field(default_factory=dict)
    owner_instructor: str | None = None
```

`owner_instructor` is stripped, rejects an empty string, and must use the exact canonical
`Meeting.instructor` spelling after approved source corrections. A configured owner absent from
the imported pre-filter instructor roster produces a warning because a partial day/night input
may legitimately omit that instructor; it is not a fatal error.

Example:

```json
{
  "room_code": "COMLAB 201",
  "building": "COT",
  "capacity": 30,
  "room_type": "COMPUTER_LAB",
  "resources": {"computers": 30},
  "owner_instructor": "Instructor, One"
}
```

Use `null` or omit the field for an unowned room.

## 4. Operational Input Plumbing

Hand-authored `rooms.json` files may set `owner_instructor` directly. The generated operational
catalog uses an approved mapping in `operational_assumptions.approved.json`:

```json
{
  "room_owner_overrides": {
    "COMLAB 201": "Instructor, One"
  }
}
```

`build_operational_inputs.py` applies the mapping after combining extracted and additional rooms,
rejects override keys that do not match a room code, validates every generated `Room`, and records
the owned-room count in its manifest. This prevents ownership from disappearing whenever the
operational catalog is regenerated.

Session creation snapshots the ownership field through `Room.model_dump()`. A session run with a
restricted room selection must include at least one owned room for every selected instructor who
has a physical meeting. Excluding all of an instructor's owned rooms is an operator error.

## 5. Candidate Rules

The existing structural candidate checks still apply first: capacity, REQUIRED room type, and
minimum resources. Then:

- If the meeting's instructor owns no room in the active room catalog, all structural candidates
  remain available, including rooms owned by other instructors.
- If the instructor owns one or more active rooms, only structurally valid rooms owned by that
  instructor remain candidates.
- If none of the instructor's owned rooms satisfy structural requirements, the meeting is
  UNSATISFIED. It is not moved elsewhere.

`NoOverlap` makes an owned room unavailable to visitors during an assigned owner meeting and
automatically makes it shareable at every other time.

## 6. Objective Priority

The global objective uses dominance-safe, dataset-sized coefficients. A fixed bonus such as 100
is insufficient because several lower-priority meetings can add their bonuses together and move
one owner.

The priority order is:

1. Maximize assigned owner meetings.
2. Maximize total assigned physical meetings.
3. Among equally complete schedules, maximize assigned meetings with REQUIRED room/resource needs.
4. Apply STRONGLY_PREFERRED, first-year, and PREFERRED bonuses.
5. Apply capacity tightness as the final tie-breaker.

Every coefficient is greater than the maximum possible combined score movement of all tiers below
it. Therefore two, twenty, or hundreds of non-owner meetings cannot collectively displace one
otherwise-assignable owner meeting.

A FEASIBLE time-limited result has not proven the hierarchy optimal. Existing solver/report
caveats remain mandatory for such output.

## 7. Explainability

Unsatisfied explanations use the solved assignment map rather than assuming ownership caused every
loss involving an owned room:

- If the actual occupant is the owner: `ROOM: occupied by owner NAME at this time`.
- If another visitor occupies it: `ROOM: occupied by NAME at this time`.
- For an owner considering a non-owned room: state that owner instructors are restricted to their
  owned room codes.
- Capacity, room-type, and minimum-resource failures retain their existing specific reasons.
- If no conflicting occupant exists in the returned solution, say that explicitly rather than
  claiming the room was occupied.

## 8. Required Tests

- Owner names default to null, strip surrounding whitespace, and reject whitespace-only values.
- An owner is assigned only an owned room even when a non-owned room scores better.
- One owner meeting beats multiple consecutive rival meetings competing for the same room.
- An owner beats a REQUIRED-resource rival when no fallback exists.
- A visitor can use an owned room when no owner meeting overlaps.
- The ownership-aware reason names the actual owner occupant.
- Operational owner overrides are preserved; unknown room-code overrides fail.
- A session room selection cannot exclude every owned room of a selected physical instructor.
- Existing non-ownership allocation tests continue to pass unchanged.

## 9. Documentation

`README.md`, `docs/CLI_MANUAL.md`, and `sample-data/templates/rooms.example.json` document the
optional field, exact-name rule, owner placement restriction, sharing behavior, and operational
override mapping. JSON templates use `null`; explanatory comments remain in Markdown because JSON
does not support comments.
