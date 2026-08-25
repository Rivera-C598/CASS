# Room Ownership Design

> **Status:** Approved (brainstorming phase)
> **Date:** 2026-08-25
> **Scope:** Add faculty-owned-room preference to the existing CP-SAT room allocator.
> **Parent specs:** `2026-08-25-cass-mvp-design.md` (this MVP's original design);
> `../../cass-plan.txt` §15 (priority hierarchy), §64 (rule classification principle)

## 1. Purpose

Real university practice: many rooms are informally "owned" by a specific faculty member — most
of that instructor's own schedule sits in that room, but the room is not exclusively reserved. It
can still be assigned to other instructors who need it when the owner isn't using it that slot.

This is a real, currently-active institutional practice, not a hypothetical — same category as
the Friday-online policy already encoded in this project (`cass-plan.txt` §64: classify every
real behavior as HARD CONSTRAINT / SOFT PREFERENCE / TEMPORARY POLICY / etc. before
implementation). Room ownership classifies as a **SOFT PREFERENCE**, not a hard constraint and
not a policy toggle — unlike the Friday guard (a hard modality override with no exceptions), the
room stays fully assignable to non-owners; ownership only biases the solver's choice.

**Goal, stated plainly by the project owner:** the owner should keep their room. A rival
instructor's meeting — even one with a strong resource preference (STRONGLY_PREFERRED comlab,
first-year priority) — must not bump the owner out of their own room. Only a genuinely REQUIRED
resource need (which already hard-restricts the candidate room set today) can take the room from
its owner.

## 2. Explicit Non-Goals

- Not a hard reservation/lock. The room stays usable by anyone when the owner doesn't need it.
- Not modeled as a general Policy Engine feature (no toggle, no date-range, no reversibility) —
  same reasoning as the Friday guard: this is a real, active practice, encoded simply now, not an
  early build-out of Phase 5's full policy engine.
- Not inferred from historical room-utilization occupancy data. Heavy occupancy is not proof of
  ownership, and the room-utilization importer's own real-data comparison is already deferred
  (README §"Current boundary") for exactly this kind of reliability reason. Ownership is
  hand-authored and human-approved, same as every other operational fact this project refuses to
  guess (design doc §6, README "Do not use invented values for a production run").
- Multiple owners per room, or ownership strength that varies by time/day/context — out of scope
  for this slice. One room has at most one owner.

## 3. Data Model

One new optional field on the existing `Room` model (`prototype/models.py`), following the
project's existing validator conventions:

```python
class Room(BaseModel):
    room_code: str
    building: str
    capacity: int = Field(gt=0)
    room_type: RoomType
    resources: dict[str, int | bool] = Field(default_factory=dict)
    owner_instructor: str | None = None   # NEW

    # existing validators unchanged; add:
    @field_validator("owner_instructor")
    @classmethod
    def _strip_owner_or_none(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("owner_instructor must not be an empty string -- omit the field or use null")
        return value
```

`owner_instructor` must match `Meeting.instructor`'s exact string (the same instructor-name
convention already used everywhere else in this project — e.g. `filter.json`'s `"instructors"`
list). No new file, no new loader, no new CLI flag: `rooms.json` simply gains one optional key per
room, editable the same way capacity or room_type already are. Not permanent by design — an
operator updates it whenever ownership changes term to term.

## 4. Solver Change

New bonus function in `prototype/solver/room_allocator.py`, same family as the existing
`_resource_bonus`/`_first_year_bonus`:

```python
OWNERSHIP_BONUS = 100
# Deliberately larger than STRONGLY_PREFERRED_BONUS(50) + FIRST_YEAR_PRIORITY_BONUS(20) = 70
# combined, so the owner keeps their room against ANY non-owner rival's resource/first-year
# preference, no matter how it stacks. Still vastly smaller than UNASSIGNED_PENALTY(1,000,000),
# so a genuinely REQUIRED resource need still overrides ownership -- exactly the same domination
# logic already proven by the existing "required overrides first-year" solver test (Task 14).


def _ownership_bonus(meeting: Meeting, room: Room) -> int:
    if room.owner_instructor == meeting.instructor:
        return OWNERSHIP_BONUS
    return 0
```

Added into the existing per-candidate objective weight sum alongside `_resource_bonus` and
`_first_year_bonus`, in both the objective-construction loop and nowhere else (the
assignment-extraction loop doesn't need it — it only reads back which boolean the solver set to
1).

**Behavior this gives for free, no new hard constraints:**
- `candidate_rooms()` is untouched — ownership never filters candidates, only weights them. A
  room stays assignable to a non-owner whenever the owner has no competing need that slot.
- REQUIRED-resource override continues to work exactly as it does today: a REQUIRED-needing
  meeting's candidate set is hard-restricted to the matching room type by `candidate_rooms()`
  regardless of ownership; if the owned room is that required type and both meetings compete, the
  escape-valve's `UNASSIGNED_PENALTY` asymmetry decides it in favor of whichever meeting has no
  other valid room — the same mechanism, unmodified, that already makes required-specialized
  resources outrank first-year preference (verified by construction, §6 below).
- First-year-COMLAB priority (S001, existing `_first_year_bonus`) is untouched and still
  independently decides ties **among non-owner contenders** for a non-owned room, or among
  non-owner contenders for an owned room on a slot the owner isn't using.

## 5. Explainability

`explain_unsatisfied` (same file) gains one more specific reason: when a losing candidate room
has an `owner_instructor` different from the instructor being explained, say so explicitly instead
of the generic catch-all:

```python
# inside the existing per-room reason loop, before the generic "occupied by a higher-priority
# assignment" fallback:
elif room.owner_instructor and room.owner_instructor != instructor_being_explained:
    reasons.append(f"{room.room_code}: owned by {room.owner_instructor}, occupied by a higher-priority assignment")
```

Matches the project's existing explainability standard (design doc §7, cass-plan.txt §40) — an
operator seeing "COMLAB 3: owned by Rivera, occupied by a higher-priority assignment" understands
*why* immediately, rather than a bare generic reason.

## 6. Testing Plan

New tests in `tests/solver/test_room_allocator.py`, following the existing scenario-test style:

- **Owner beats a STRONGLY_PREFERRED + first-year rival for their own room.** Two meetings
  contend for one owned COMLAB at the same time: the owner's meeting (no special resource claim)
  vs. a first-year section's STRONGLY_PREFERRED-comlab meeting (which would win against a *plain*
  non-owner rival per the existing `test_first_year_priority_wins_comlab` test). Expect: owner
  keeps the room; the first-year meeting is assigned elsewhere (not left unassigned, since a
  second general-purpose room exists in the fixture) or reported unsatisfied with an ownership-
  aware reason if no fallback room exists in the fixture.
- **REQUIRED resource still overrides ownership.** A different instructor's meeting requires a
  SPECIALIZED_LAB that only exists as the owner's room; the owner's own (non-required) meeting
  also contends for that slot. Expect: the REQUIRED meeting gets the room (mirrors
  `test_required_specialized_resource_overrides_first_year`'s structure, substituting an owner
  contender for a first-year contender).
- **Room stays shareable when the owner doesn't need it.** Owner has no meeting in that slot; a
  non-owner meeting is assigned the room normally, no penalty, no special-case reason.
- **`explain_unsatisfied` names the owner** when a losing room is owned by someone else and the
  meeting being explained isn't the owner.
- **`Room.owner_instructor` validator**: `None` (default, no owner) is valid; whitespace-only
  string raises; a real name strips surrounding whitespace, same pattern as `room_code`.

## 7. Documentation Updates

- `README.md`'s `rooms.json` example and field list gain `owner_instructor` (optional, default
  null, must match an instructor name used in the imported meetings).
- `sample-data/templates/` room template gains the field with a comment explaining it's optional
  and how strong the preference is.
- `docs/CLI_MANUAL.md` gets a short note under the rooms.json section.

## 8. Open Item Carried Forward

This project's real-data pipeline has grown since this MVP's original design (`extract_review_data.py`,
`build_operational_inputs.py`, `corrections.approved.json`, `operational_assumptions.approved.json`,
session-based workflow in `prototype/session.py`) — none of which were read in detail during this
design pass. Before implementation, verify whether `build_operational_inputs.py` needs to know how
to plumb an approved `owner_instructor` value through from `operational_assumptions.approved.json`
into the generated `rooms.json`, or whether operators are expected to hand-edit `rooms.json`
directly (as this design assumes). This is an implementation-time verification, not a design
decision — the data model and solver behavior above are unaffected either way.
