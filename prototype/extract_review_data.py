"""Extract reviewable JSON facts and cautious suggestions from the real CASS workbooks."""

import argparse
from collections import Counter, defaultdict
from datetime import datetime
import json
from pathlib import Path
import re
from typing import Any

import openpyxl

from prototype.importers.faculty_importer import parse_faculty_workbook
from prototype.importers.room_utilization_importer import parse_room_utilization_workbook
from prototype.inputs.corrections import apply_raw_corrections, load_corrections
from prototype.normalizers.build_meetings import build_meeting
from prototype.normalizers.year_level import parse_year_level


DAY_FILENAME = "COT DAY FACULTY SCHEDULE.xlsx"
NIGHT_FILENAME = "COT NIGHT FACULTY SCHEDULE.xlsx"
UTILIZATION_FILENAME = "DAY and NIGHT CLASS ROOM UTILIZATION.xlsx"


def normalized_key(value: str | None) -> str:
    """Conservative alias key: case/punctuation/spacing only, no semantic rewrites."""
    return re.sub(r"[^A-Z0-9]", "", (value or "").upper())


def _write_json(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _preferred_alias(counts: Counter[str], preferred: set[str] | None = None) -> str:
    preferred = preferred or set()
    return sorted(counts, key=lambda item: (-int(item in preferred), -counts[item], item.casefold()))[0]


def _room_type_suggestion(room_code: str) -> tuple[str, str]:
    key = normalized_key(room_code)
    if "COMLAB" in key or "COMPLAB" in key or "COMPUTERLAB" in key:
        return "COMPUTER_LAB", "HIGH_NAME_BASED"
    specialized_tokens = ("LAB", "LABORATORY", "CME", "SIMULATION", "DRAFT")
    if any(token in key for token in specialized_tokens):
        return "SPECIALIZED_LAB", "MEDIUM_NAME_BASED"
    return "CLASSROOM", "LOW_NAME_BASED"


def _building_suggestion(room_code: str) -> str | None:
    key = normalized_key(room_code)
    for token, building in (
        ("CEAS", "CEAS"), ("COT", "COT"), ("KADASIG", "KADASIG"),
        ("GRANDSTAND", "GRANDSTAND"), ("OLDADMIN", "OLD ADMIN"),
        ("ENCME", "EN-CME"), ("ED", "ED"),
    ):
        if token in key:
            return building
    return None


def _rejection_reason(raw: dict) -> str:
    if raw.get("suspect"):
        return "SCANNER_SUSPECT_ALIGNMENT_OR_TIME"
    section = raw.get("section")
    if not section:
        return "MISSING_SECTION"
    if not isinstance(section, str) or parse_year_level(section) is None:
        return "UNPARSEABLE_YEAR_LEVEL"
    return "CANONICAL_VALIDATION_FAILED"


def _source(raw: dict) -> dict:
    return {
        "workbook": raw.get("source_workbook"),
        "sheet": raw.get("source_sheet"),
        "cell": raw.get("source_cell"),
    }


def extract_review_package(
    data_dir: str | Path,
    output_dir: str | Path,
    corrections_path: str | Path | None = None,
) -> dict:
    data_dir = Path(data_dir)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    source_paths = [data_dir / DAY_FILENAME, data_dir / NIGHT_FILENAME]
    utilization_path = data_dir / UTILIZATION_FILENAME
    missing = [path.name for path in [*source_paths, utilization_path] if not path.exists()]
    if missing:
        raise FileNotFoundError(f"Missing required workbook(s) in {data_dir}: {missing}")

    faculty_raw: list[dict] = []
    raw_counts: dict[str, int] = {}
    for path in source_paths:
        records = parse_faculty_workbook(str(path))
        raw_counts[path.name] = len(records)
        faculty_raw.extend(records)
    correction_audit = []
    if corrections_path:
        faculty_raw, correction_audit = apply_raw_corrections(
            faculty_raw, load_corrections(str(corrections_path)),
        )
    utilization_raw = parse_room_utilization_workbook(str(utilization_path))
    raw_counts[utilization_path.name] = len(utilization_raw)
    utilization_workbook = openpyxl.load_workbook(utilization_path, read_only=True, data_only=True)
    utilization_sheet_names = [name.strip() for name in utilization_workbook.sheetnames]

    meetings: list[dict] = []
    rejected: list[dict] = []
    canonical_objects = []
    for raw in faculty_raw:
        meeting = build_meeting(raw)
        if meeting is None:
            rejected.append({"reason": _rejection_reason(raw), "raw_record": raw})
            continue
        canonical_objects.append(meeting)
        meetings.append({
            "meeting_id": f"M{len(meetings) + 1:04d}",
            **meeting.model_dump(),
            "original_room_field": raw.get("room_field"),
            "source": _source(raw),
        })

    # Rooms: merge aliases only when they differ by case, punctuation, or spacing.
    room_alias_counts: dict[str, Counter[str]] = defaultdict(Counter)
    faculty_room_counts: Counter[str] = Counter()
    utilization_room_counts: Counter[str] = Counter()
    utilization_aliases: dict[str, set[str]] = defaultdict(set)
    for meeting in canonical_objects:
        if meeting.modality not in {"F2F", "HYBRID"} or not meeting.room:
            continue
        key = normalized_key(meeting.room)
        room_alias_counts[key][meeting.room] += 1
        faculty_room_counts[key] += 1
    for record in utilization_raw:
        room_code = record["room_code"].strip()
        key = normalized_key(room_code)
        room_alias_counts[key][room_code] += 1
        utilization_room_counts[key] += 1
        utilization_aliases[key].add(room_code)
    # Empty room sheets are still room-roster evidence and must not disappear
    # merely because they currently contain no utilization records.
    for room_code in utilization_sheet_names:
        key = normalized_key(room_code)
        room_alias_counts[key][room_code] += 0
        utilization_aliases[key].add(room_code)

    rooms_review = []
    room_type_by_key: dict[str, str] = {}
    for key in sorted(room_alias_counts):
        alias_counts = room_alias_counts[key]
        room_code = _preferred_alias(alias_counts, utilization_aliases.get(key))
        suggested_type, confidence = _room_type_suggestion(room_code)
        room_type_by_key[key] = suggested_type
        is_placeholder = any(token in key for token in ("TBA", "TOBEASSIGNED", "TOBEANNOUNCED"))
        rooms_review.append({
            "room_code": room_code,
            "normalized_key": key,
            "aliases": [
                {"value": alias, "observations": alias_counts[alias]}
                for alias in sorted(alias_counts, key=lambda item: (-alias_counts[item], item.casefold()))
            ],
            "observed_in_faculty_schedules": faculty_room_counts[key] > 0,
            "observed_in_room_utilization": key in utilization_aliases,
            "room_utilization_sheet_has_records": utilization_room_counts[key] > 0,
            "faculty_meeting_observations": faculty_room_counts[key],
            "utilization_record_observations": utilization_room_counts[key],
            "is_placeholder_or_unassigned_label": is_placeholder,
            "building": None,
            "building_suggestion": _building_suggestion(room_code),
            "capacity": None,
            "room_type": None,
            "room_type_suggestion": suggested_type,
            "room_type_suggestion_confidence": confidence,
            "resources": {},
            "review_status": "EXCLUDE_PLACEHOLDER" if is_placeholder else "NEEDS_CAPACITY_TYPE_RESOURCE_REVIEW",
        })

    def grouped_review(values: list[tuple[str, dict]]) -> dict[str, dict]:
        groups: dict[str, dict] = {}
        for value, metadata in values:
            key = normalized_key(value)
            group = groups.setdefault(key, {"aliases": Counter(), "metadata": []})
            group["aliases"][value] += 1
            group["metadata"].append(metadata)
        return groups

    section_values = [
        (meeting.section, {"year_level": meeting.year_level, "source": item["source"]})
        for meeting, item in zip(canonical_objects, meetings)
    ]
    section_groups = grouped_review(section_values)
    sections_review = []
    sections_draft = []
    for key in sorted(section_groups):
        group = section_groups[key]
        code = _preferred_alias(group["aliases"])
        sections_review.append({
            "section_code": code,
            "normalized_key": key,
            "aliases": [
                {"value": alias, "observations": group["aliases"][alias]}
                for alias in sorted(group["aliases"], key=lambda item: (-group["aliases"][item], item.casefold()))
            ],
            "meeting_observations": len(group["metadata"]),
            "year_levels": sorted({item["year_level"] for item in group["metadata"]}),
            "headcount": None,
            "documented_fallback_if_omitted": 40,
            "review_status": "NEEDS_AUTHORITATIVE_HEADCOUNT",
        })
        sections_draft.append({
            "section_code": code,
            "headcount": None,
            "_review_status": "REPLACE_NULL_WITH_AUTHORITATIVE_HEADCOUNT",
        })

    course_values = [
        (meeting.course_code, {"meeting": meeting, "source": item["source"]})
        for meeting, item in zip(canonical_objects, meetings)
    ]
    course_groups = grouped_review(course_values)
    courses_review = []
    course_profiles_draft = []
    for key in sorted(course_groups):
        group = course_groups[key]
        code = _preferred_alias(group["aliases"])
        room_type_counts: Counter[str] = Counter()
        physical_count = 0
        for metadata in group["metadata"]:
            meeting = metadata["meeting"]
            if meeting.modality in {"F2F", "HYBRID"} and meeting.room:
                physical_count += 1
                room_type_counts[room_type_by_key.get(normalized_key(meeting.room), "UNKNOWN")] += 1
        comlab_ratio = room_type_counts["COMPUTER_LAB"] / physical_count if physical_count else 0
        specialized_ratio = room_type_counts["SPECIALIZED_LAB"] / physical_count if physical_count else 0
        suggested_comlab = "STRONGLY_PREFERRED" if physical_count >= 2 and comlab_ratio >= 0.6 else "NOT_NEEDED"
        suggested_specialized = (
            "STRONGLY_PREFERRED" if physical_count >= 2 and specialized_ratio >= 0.6 else "NOT_NEEDED"
        )
        courses_review.append({
            "course_code": code,
            "normalized_key": key,
            "aliases": [
                {"value": alias, "observations": group["aliases"][alias]}
                for alias in sorted(group["aliases"], key=lambda item: (-group["aliases"][item], item.casefold()))
            ],
            "meeting_observations": len(group["metadata"]),
            "physical_meeting_observations": physical_count,
            "observed_room_type_distribution": dict(sorted(room_type_counts.items())),
            "suggested_comlab_requirement": suggested_comlab,
            "suggested_specialized_requirement": suggested_specialized,
            "suggestion_warning": "Historical room usage is evidence only; it does not prove a course requirement.",
            "review_status": "NEEDS_ACADEMIC_APPROVAL",
        })
        course_profiles_draft.append({
            "course_code": code,
            "comlab_requirement": "NOT_NEEDED",
            "specialized_resource": None,
            "specialized_requirement": "NOT_NEEDED",
            "min_resources": {},
        })

    instructor_values = [
        (meeting.instructor, {"source": item["source"]})
        for meeting, item in zip(canonical_objects, meetings)
    ]
    instructor_groups = grouped_review(instructor_values)
    instructors_review = []
    for key in sorted(instructor_groups):
        group = instructor_groups[key]
        name = _preferred_alias(group["aliases"])
        instructors_review.append({
            "instructor": name,
            "normalized_key": key,
            "aliases": [
                {"value": alias, "observations": group["aliases"][alias]}
                for alias in sorted(group["aliases"], key=lambda item: (-group["aliases"][item], item.casefold()))
            ],
            "meeting_observations": len(group["metadata"]),
            "source_workbooks": sorted({item["source"]["workbook"] for item in group["metadata"]}),
            "source_sheet_names": sorted({item["source"]["sheet"] for item in group["metadata"]}),
            "review_status": "REVIEW_NAME_AND_DUPLICATES",
        })

    instructor_mismatch_counts = Counter(
        (raw.get("instructor"), raw.get("source_sheet"), raw.get("source_workbook"))
        for raw in faculty_raw
        if normalized_key(raw.get("instructor")) != normalized_key(raw.get("source_sheet"))
    )
    instructor_mismatches = [
        {
            "instructor_name_from_D15": instructor,
            "worksheet_tab_name": sheet,
            "workbook": workbook,
            "meeting_records_affected": count,
            "review_status": "CONFIRM_PREFERRED_CANONICAL_NAME",
        }
        for (instructor, sheet, workbook), count in sorted(instructor_mismatch_counts.items())
    ]

    utilization_records = [
        {"utilization_record_id": f"U{index:04d}", **record}
        for index, record in enumerate(utilization_raw, start=1)
    ]

    faculty_slots: dict[tuple, list[dict]] = defaultdict(list)
    utilization_slots: dict[tuple, list[dict]] = defaultdict(list)
    for item in meetings:
        if item["modality"] not in {"F2F", "HYBRID"} or not item["room"]:
            continue
        slot = (normalized_key(item["room"]), item["day"], item["start_time"], item["end_time"])
        faculty_slots[slot].append(item)
    for item in utilization_records:
        if item["suspect"]:
            continue
        slot = (normalized_key(item["room_code"]), item["day"], item["start_time"], item["end_time"])
        utilization_slots[slot].append(item)

    overlap_items = []
    exact_content_matches = 0
    for slot in sorted(set(faculty_slots) & set(utilization_slots)):
        faculty_items = faculty_slots[slot]
        utilization_items = utilization_slots[slot]
        exact = any(
            normalized_key(faculty["course_code"]) == normalized_key(utilization["course_code"])
            and normalized_key(faculty["section"]) == normalized_key(utilization["section"])
            for faculty in faculty_items for utilization in utilization_items
        )
        exact_content_matches += int(exact)
        overlap_items.append({
            "room_key": slot[0], "day": slot[1], "start_time": slot[2], "end_time": slot[3],
            "course_and_section_match": exact,
            "faculty_meetings": [item["meeting_id"] for item in faculty_items],
            "utilization_records": [item["utilization_record_id"] for item in utilization_items],
        })
    comparison = {
        "warning": (
            "This is evidence for human review, not an enforced validation gate. Faculty schedules "
            "contain many TBA room labels and the utilization workbook has broader/different scope."
        ),
        "faculty_physical_slots": len(faculty_slots),
        "non_suspect_utilization_slots": len(utilization_slots),
        "overlapping_room_time_slots": len(overlap_items),
        "overlaps_with_matching_course_and_section": exact_content_matches,
        "faculty_only_slot_count": len(set(faculty_slots) - set(utilization_slots)),
        "utilization_only_slot_count": len(set(utilization_slots) - set(faculty_slots)),
        "overlap_details": overlap_items,
    }

    source_manifest = []
    for path in [*source_paths, utilization_path]:
        stat = path.stat()
        source_manifest.append({
            "filename": path.name,
            "size_bytes": stat.st_size,
            "modified_local": datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds"),
            "extracted_raw_records": raw_counts[path.name],
        })
    manifest = {
        "package_purpose": "Human review before producing authoritative CASS solver inputs",
        "facts_vs_suggestions": (
            "Observed values and provenance come from Excel. Fields ending in _suggestion and all "
            "fallbacks are non-authoritative and require review. Null capacity/headcount values mean "
            "the source workbooks do not contain those facts."
        ),
        "source_workbooks": source_manifest,
        "counts": {
            "faculty_raw_records": len(faculty_raw),
            "canonical_meetings": len(meetings),
            "rejected_faculty_records": len(rejected),
            "room_utilization_records": len(utilization_records),
            "suspect_room_utilization_records": sum(bool(item["suspect"]) for item in utilization_records),
            "room_utilization_sheets": len(utilization_sheet_names),
            "empty_room_utilization_sheets": sum(
                normalized_key(name) not in utilization_room_counts for name in utilization_sheet_names
            ),
            "instructors": len(instructors_review),
            "sections": len(sections_review),
            "courses": len(courses_review),
            "room_alias_groups": len(rooms_review),
            "physical_meetings": sum(
                item["modality"] in {"F2F", "HYBRID"} for item in meetings
            ),
            "modality_counts": dict(sorted(Counter(item["modality"] for item in meetings).items())),
            "rejection_reason_counts": dict(sorted(Counter(item["reason"] for item in rejected).items())),
            "instructor_name_vs_sheet_name_disagreements": sum(
                normalized_key(raw.get("instructor")) != normalized_key(raw.get("source_sheet"))
                for raw in faculty_raw
            ),
            "unique_instructor_name_vs_sheet_name_pairs": len(instructor_mismatches),
            "applied_source_corrections": len(correction_audit),
        },
    }

    unparseable_sections = Counter(
        item["raw_record"].get("section") for item in rejected
        if item["reason"] == "UNPARSEABLE_YEAR_LEVEL"
    )
    invalid_canonical_records = [
        item for item in rejected if item["reason"] == "CANONICAL_VALIDATION_FAILED"
    ]
    review_questions = [
        {
            "question_id": "Q1_SECTION_CODES_WITHOUT_LETTER",
            "question": (
                "Are these valid section codes, and should the standalone digit be treated as year level "
                "even though no section letter follows it?"
            ),
            "affected_records": sum(unparseable_sections.values()),
            "observed_values": [
                {"section": section, "records": count}
                for section, count in sorted(unparseable_sections.items(), key=lambda item: str(item[0]))
            ],
        },
        {
            "question_id": "Q2_ZERO_DURATION_MEETING",
            "question": "Is this 09:00-09:00 Friday AST 315 record a typo, and what should its end time be?",
            "records": invalid_canonical_records,
        },
        {
            "question_id": "Q3_INSTRUCTOR_NAME_VARIANTS",
            "question": "Which value is the preferred canonical instructor name for each D15/tab mismatch?",
            "pairs": instructor_mismatches,
        },
        {
            "question_id": "Q4_TBA_ROOM_LABELS",
            "question": (
                "Should all TBA COT labels be excluded from the available-room roster, or do their numbers "
                "identify real rooms that should be mapped to another canonical code?"
            ),
            "placeholder_room_groups": [
                {"room_code": room["room_code"], "faculty_meeting_observations": room["faculty_meeting_observations"]}
                for room in rooms_review if room["is_placeholder_or_unassigned_label"]
            ],
        },
        {
            "question_id": "Q5_EMPTY_UTILIZATION_SHEETS",
            "question": "Are these rooms real and available even though their utilization sheets are empty?",
            "rooms": [
                room["room_code"] for room in rooms_review
                if room["observed_in_room_utilization"] and not room["room_utilization_sheet_has_records"]
            ],
        },
        {
            "question_id": "Q6_ROOM_CAPACITY_AND_RESOURCES",
            "question": (
                "Please supply or confirm building, capacity, room type, and installed resources for every "
                "non-placeholder entry in rooms.draft.json. These facts are absent from the workbooks."
            ),
            "rooms_needing_review": sum(not room["is_placeholder_or_unassigned_label"] for room in rooms_review),
        },
        {
            "question_id": "Q7_COURSE_REQUIREMENT_SUGGESTION",
            "question": (
                "Should any of these history-based course resource suggestions become approved requirements "
                "or preferences? Historical usage alone cannot decide."
            ),
            "suggestions": [
                {
                    "course_code": course["course_code"],
                    "physical_meeting_observations": course["physical_meeting_observations"],
                    "observed_room_type_distribution": course["observed_room_type_distribution"],
                    "suggested_comlab_requirement": course["suggested_comlab_requirement"],
                    "suggested_specialized_requirement": course["suggested_specialized_requirement"],
                }
                for course in courses_review
                if course["suggested_comlab_requirement"] != "NOT_NEEDED"
                or course["suggested_specialized_requirement"] != "NOT_NEEDED"
            ],
        },
    ]

    outputs = {
        "manifest.json": manifest,
        "corrections.applied.json": correction_audit,
        "meetings.normalized.json": meetings,
        "faculty_records.rejected.json": rejected,
        "room_utilization.normalized.json": utilization_records,
        "rooms.review.json": rooms_review,
        "rooms.draft.json": [
            {
                "room_code": room["room_code"],
                "building": room["building_suggestion"],
                "capacity": None,
                "room_type": room["room_type_suggestion"],
                "resources": {},
                "_review_status": "CONFIRM_BUILDING_TYPE_AND_RESOURCES; REPLACE_NULL_CAPACITY",
            }
            for room in rooms_review if not room["is_placeholder_or_unassigned_label"]
        ],
        "sections.review.json": sections_review,
        "courses.review.json": courses_review,
        "instructors.review.json": instructors_review,
        "instructors.list.json": [item["instructor"] for item in instructors_review],
        "instructor_name_mismatches.review.json": instructor_mismatches,
        "cross_validation.review.json": comparison,
        "review_questions.json": review_questions,
        "sections.draft.json": sections_draft,
        "course_profiles.draft.json": course_profiles_draft,
        "filter.all.json": {"instructors": [], "sections": []},
    }
    for filename, value in outputs.items():
        _write_json(output_dir / filename, value)
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract reviewable CASS JSON from real workbooks.")
    parser.add_argument("--data-dir", default="CASS-context-xlsx-data")
    parser.add_argument("--output-dir", default="sample-data/extracted")
    parser.add_argument("--corrections", default=None)
    args = parser.parse_args()
    manifest = extract_review_package(args.data_dir, args.output_dir, args.corrections)
    print(json.dumps(manifest["counts"], indent=2))
    print(f"Wrote review package to {args.output_dir}")


if __name__ == "__main__":
    main()
