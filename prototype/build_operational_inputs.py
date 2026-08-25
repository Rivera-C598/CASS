"""Build loadable solver JSON from reviewed extraction data and approved assumptions."""

import argparse
import json
from pathlib import Path

from prototype.models import CourseProfile, Room, Section


def _read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, value) -> None:
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def build_operational_inputs(
    extracted_dir: str | Path,
    assumptions_path: str | Path,
    output_dir: str | Path,
) -> dict:
    extracted_dir = Path(extracted_dir)
    assumptions = _read_json(Path(assumptions_path))
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    room_review = _read_json(extracted_dir / "rooms.review.json")
    section_review = _read_json(extracted_dir / "sections.review.json")
    course_review = _read_json(extracted_dir / "courses.review.json")

    rooms = []
    for room in room_review:
        if not room["observed_in_room_utilization"]:
            continue
        rooms.append({
            "room_code": room["room_code"],
            "building": assumptions["default_building"],
            "capacity": assumptions["default_room_capacity"],
            "room_type": assumptions["default_room_type"],
            "resources": {},
        })
    rooms.extend(assumptions.get("additional_rooms", []))

    # Validate BEFORE the duplicate-code/override checks below, not after -- a
    # regression found in code review moved these checks ahead of validation,
    # which (1) let a malformed additional_rooms entry (e.g. a typo'd key) raise
    # a bare KeyError instead of a clear pydantic ValidationError, and (2) let
    # two room_code values differing only by whitespace (e.g. "RM1" vs "RM1 ")
    # both pass the duplicate check, then silently collapse to the same
    # stripped room_code after Room's validator ran -- reintroducing exactly
    # the duplicate-room-code solver bug fixed in commit 9c7ba12.
    validated_rooms = [Room(**room) for room in rooms]

    room_codes = [room.room_code for room in validated_rooms]
    if len(room_codes) != len(set(room_codes)):
        raise ValueError("Operational room roster contains duplicate room_code values")

    owner_overrides = assumptions.get("room_owner_overrides", {})
    if not isinstance(owner_overrides, dict):
        raise ValueError("room_owner_overrides must be an object keyed by room_code")
    unknown_owner_rooms = sorted(set(owner_overrides) - set(room_codes), key=str.casefold)
    if unknown_owner_rooms:
        raise ValueError(
            f"room_owner_overrides contains unknown room_code values: {unknown_owner_rooms}"
        )

    resolved_rooms = []
    for room in validated_rooms:
        if room.room_code in owner_overrides:
            override_owner = owner_overrides[room.room_code]
            # A room whose owner_instructor was already set directly (e.g. on an
            # additional_rooms entry) AND is also named in room_owner_overrides
            # with a DIFFERENT instructor is an ambiguous, likely-accidental
            # config -- fail loudly rather than silently pick one (found in
            # review: the prior code clobbered the direct value with no warning).
            if room.owner_instructor is not None and room.owner_instructor != override_owner:
                raise ValueError(
                    f"{room.room_code}: owner_instructor is set to {room.owner_instructor!r} "
                    f"directly but room_owner_overrides sets it to {override_owner!r} -- "
                    "remove one so the intended owner is unambiguous"
                )
            room = room.model_copy(update={"owner_instructor": override_owner})
        resolved_rooms.append(room)
    validated_rooms = resolved_rooms

    sections = [
        {
            "section_code": section["section_code"],
            "headcount": assumptions["default_section_headcount"],
        }
        for section in section_review
    ]

    overrides = assumptions.get("course_profile_overrides", {})
    profiles = []
    for course in course_review:
        profile = {
            "course_code": course["course_code"],
            "comlab_requirement": "NOT_NEEDED",
            "specialized_resource": None,
            "specialized_requirement": "NOT_NEEDED",
            "min_resources": {},
        }
        profile.update(overrides.get(course["course_code"], {}))
        profiles.append(profile)

    # Rooms were already validated above (before the duplicate/override checks);
    # only sections/profiles still need validating before writing.
    validated_rooms = [room.model_dump() for room in validated_rooms]
    validated_sections = [Section(**section).model_dump() for section in sections]
    validated_profiles = [CourseProfile(**profile).model_dump() for profile in profiles]
    _write_json(output_dir / "rooms.json", validated_rooms)
    _write_json(output_dir / "sections.json", validated_sections)
    _write_json(output_dir / "course_profiles.json", validated_profiles)
    _write_json(output_dir / "filter.json", {"instructors": [], "sections": []})
    manifest = {
        "status": "TRIAL_ASSUMPTIONS_REQUIRE_REVIEW",
        "rooms": len(validated_rooms),
        "sections": len(validated_sections),
        "course_profiles": len(validated_profiles),
        "owned_rooms": sum(room["owner_instructor"] is not None for room in validated_rooms),
        "default_room_capacity": assumptions["default_room_capacity"],
        "default_section_headcount": assumptions["default_section_headcount"],
        "notes": assumptions.get("notes", []),
    }
    _write_json(output_dir / "manifest.json", manifest)
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Build reviewed CASS operational input JSON.")
    parser.add_argument("--extracted-dir", default="sample-data/extracted")
    parser.add_argument("--assumptions", default="sample-data/operational_assumptions.approved.json")
    parser.add_argument("--output-dir", default="sample-data/operational")
    args = parser.parse_args()
    manifest = build_operational_inputs(args.extracted_dir, args.assumptions, args.output_dir)
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
