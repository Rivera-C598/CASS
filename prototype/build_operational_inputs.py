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

    # Validate before writing so generated files are guaranteed loadable.
    validated_rooms = [Room(**room).model_dump() for room in rooms]
    validated_sections = [Section(**section).model_dump() for section in sections]
    validated_profiles = [CourseProfile(**profile).model_dump() for profile in profiles]
    room_codes = [room["room_code"] for room in validated_rooms]
    if len(room_codes) != len(set(room_codes)):
        raise ValueError("Operational room roster contains duplicate room_code values")

    _write_json(output_dir / "rooms.json", validated_rooms)
    _write_json(output_dir / "sections.json", validated_sections)
    _write_json(output_dir / "course_profiles.json", validated_profiles)
    _write_json(output_dir / "filter.json", {"instructors": [], "sections": []})
    manifest = {
        "status": "TRIAL_ASSUMPTIONS_REQUIRE_REVIEW",
        "rooms": len(validated_rooms),
        "sections": len(validated_sections),
        "course_profiles": len(validated_profiles),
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
