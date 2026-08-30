import json

from prototype.build_operational_inputs import build_operational_inputs
from prototype.inputs.course_profiles import load_course_profiles
from prototype.inputs.rooms import load_rooms
from prototype.inputs.sections import load_sections


def test_build_operational_inputs_uses_utilization_roster_and_approved_defaults(tmp_path):
    extracted = tmp_path / "extracted"
    extracted.mkdir()
    (extracted / "rooms.review.json").write_text(json.dumps([
        {"room_code": "RM 29", "observed_in_room_utilization": True},
        {"room_code": "TBA COT 1", "observed_in_room_utilization": False},
    ]))
    (extracted / "sections.review.json").write_text(json.dumps([
        {"section_code": "BSIT 1A - 26"},
    ]))
    (extracted / "courses.review.json").write_text(json.dumps([
        {"course_code": "CC 112 L"},
    ]))
    assumptions = tmp_path / "assumptions.json"
    assumptions.write_text(json.dumps({
        "default_building": "UNSPECIFIED",
        "default_room_capacity": 30,
        "default_room_type": "CLASSROOM",
        "default_section_headcount": 30,
        "additional_rooms": [{
            "room_code": "COMLAB 203", "building": "UNSPECIFIED", "capacity": 30,
            "room_type": "COMPUTER_LAB", "resources": {},
        }],
        "room_owner_overrides": {"RM 29": "Instructor, One"},
        "room_attribute_overrides": {
            "RM 29": {
                "location_zone": "GRANDSTAND",
                "use_priority": "LAST_RESORT",
                "travel_penalty": 100,
            },
        },
        "course_profile_overrides": {
            "CC 112 L": {
                "comlab_requirement": "STRONGLY_PREFERRED",
                "subject_category": "MAJOR",
                "coverage_priority": "HIGH",
            },
        },
    }))

    output = tmp_path / "operational"
    manifest = build_operational_inputs(extracted, assumptions, output)
    rooms = load_rooms(str(output / "rooms.json"))
    sections = load_sections(str(output / "sections.json"))
    profiles = load_course_profiles(str(output / "course_profiles.json"))
    assert manifest["rooms"] == 2
    assert {room.room_code for room in rooms} == {"RM 29", "COMLAB 203"}
    assert next(room for room in rooms if room.room_code == "RM 29").owner_instructor == "Instructor, One"
    grandstand = next(room for room in rooms if room.room_code == "RM 29")
    assert grandstand.location_zone == "GRANDSTAND"
    assert grandstand.use_priority == "LAST_RESORT"
    assert grandstand.travel_penalty == 100
    assert manifest["owned_rooms"] == 1
    assert manifest["last_resort_rooms"] == 1
    assert manifest["course_priority_counts"] == {
        "CRITICAL": 0, "HIGH": 1, "NORMAL": 0,
    }
    assert manifest["unclassified_courses"] == 0
    assert sections["BSIT 1A - 26"].headcount == 30
    assert profiles["CC 112 L"].comlab_requirement == "STRONGLY_PREFERRED"
    assert profiles["CC 112 L"].subject_category == "MAJOR"
    assert profiles["CC 112 L"].coverage_priority == "HIGH"


def test_build_operational_inputs_rejects_unknown_owner_room(tmp_path):
    extracted = tmp_path / "extracted"
    extracted.mkdir()
    for filename in ("rooms.review.json", "sections.review.json", "courses.review.json"):
        (extracted / filename).write_text("[]")
    assumptions = tmp_path / "assumptions.json"
    assumptions.write_text(json.dumps({
        "default_building": "UNSPECIFIED",
        "default_room_capacity": 30,
        "default_room_type": "CLASSROOM",
        "default_section_headcount": 30,
        "room_owner_overrides": {"TYPO ROOM": "Instructor, One"},
    }))
    try:
        build_operational_inputs(extracted, assumptions, tmp_path / "output")
    except ValueError as error:
        assert "unknown room_code" in str(error)
    else:
        raise AssertionError("unknown room ownership override should fail")


def test_build_operational_inputs_rejects_whitespace_only_duplicate_room_codes(tmp_path):
    # Regression: the duplicate-room_code guard briefly ran on raw, unvalidated
    # room_code strings before Room's field validator stripped them, so two
    # room codes differing only by whitespace (e.g. "RM1" vs "RM1 ") both passed
    # the check and silently collapsed to one duplicate room_code after
    # validation -- reintroducing the exact bug fixed in commit 9c7ba12.
    extracted = tmp_path / "extracted"
    extracted.mkdir()
    for filename in ("rooms.review.json", "sections.review.json", "courses.review.json"):
        (extracted / filename).write_text("[]")
    assumptions = tmp_path / "assumptions.json"
    assumptions.write_text(json.dumps({
        "default_building": "UNSPECIFIED",
        "default_room_capacity": 30,
        "default_room_type": "CLASSROOM",
        "default_section_headcount": 30,
        "additional_rooms": [
            {"room_code": "RM1", "building": "COT", "capacity": 30, "room_type": "CLASSROOM"},
            {"room_code": "RM1 ", "building": "COT", "capacity": 30, "room_type": "CLASSROOM"},
        ],
    }))
    try:
        build_operational_inputs(extracted, assumptions, tmp_path / "output")
    except ValueError as error:
        assert "duplicate room_code" in str(error)
    else:
        raise AssertionError("whitespace-only-differing duplicate room codes should be rejected")


def test_build_operational_inputs_raises_clean_error_for_malformed_room(tmp_path):
    # Regression: a malformed additional_rooms entry (missing room_code) briefly
    # raised a raw KeyError instead of a clear pydantic ValidationError, because
    # the duplicate-check's raw dict access ran before Room validation.
    extracted = tmp_path / "extracted"
    extracted.mkdir()
    for filename in ("rooms.review.json", "sections.review.json", "courses.review.json"):
        (extracted / filename).write_text("[]")
    assumptions = tmp_path / "assumptions.json"
    assumptions.write_text(json.dumps({
        "default_building": "UNSPECIFIED",
        "default_room_capacity": 30,
        "default_room_type": "CLASSROOM",
        "default_section_headcount": 30,
        "additional_rooms": [{"building": "COT", "capacity": 30, "room_type": "CLASSROOM"}],
    }))
    try:
        build_operational_inputs(extracted, assumptions, tmp_path / "output")
    except KeyError:
        raise AssertionError("malformed room entry should raise a pydantic ValidationError, not KeyError")
    except ValueError:
        pass  # pydantic's ValidationError is a ValueError subclass -- this is the clean path


def test_build_operational_inputs_rejects_conflicting_owner_instructor(tmp_path):
    # A room whose owner_instructor is set directly on an additional_rooms entry
    # AND also named in room_owner_overrides with a DIFFERENT instructor is
    # ambiguous -- must fail loudly rather than silently pick one.
    extracted = tmp_path / "extracted"
    extracted.mkdir()
    for filename in ("rooms.review.json", "sections.review.json", "courses.review.json"):
        (extracted / filename).write_text("[]")
    assumptions = tmp_path / "assumptions.json"
    assumptions.write_text(json.dumps({
        "default_building": "UNSPECIFIED",
        "default_room_capacity": 30,
        "default_room_type": "CLASSROOM",
        "default_section_headcount": 30,
        "additional_rooms": [{
            "room_code": "COMLAB 9", "building": "COT", "capacity": 30, "room_type": "COMPUTER_LAB",
            "owner_instructor": "Instructor A",
        }],
        "room_owner_overrides": {"COMLAB 9": "Instructor B"},
    }))
    try:
        build_operational_inputs(extracted, assumptions, tmp_path / "output")
    except ValueError as error:
        assert "Instructor A" in str(error) and "Instructor B" in str(error)
    else:
        raise AssertionError("conflicting owner_instructor sources should be rejected")


def test_build_operational_inputs_rejects_unknown_course_override(tmp_path):
    extracted = tmp_path / "extracted"
    extracted.mkdir()
    (extracted / "rooms.review.json").write_text("[]")
    (extracted / "sections.review.json").write_text("[]")
    (extracted / "courses.review.json").write_text(json.dumps([
        {"course_code": "KNOWN101"},
    ]))
    assumptions = tmp_path / "assumptions.json"
    assumptions.write_text(json.dumps({
        "default_building": "UNSPECIFIED",
        "default_room_capacity": 30,
        "default_room_type": "CLASSROOM",
        "default_section_headcount": 30,
        "course_profile_overrides": {
            "TYPO101": {"comlab_requirement": "REQUIRED"},
        },
    }))

    try:
        build_operational_inputs(extracted, assumptions, tmp_path / "output")
    except ValueError as error:
        assert "unknown course_code" in str(error)
        assert "TYPO101" in str(error)
    else:
        raise AssertionError("unknown course override should be rejected")


def test_build_operational_inputs_rejects_unknown_course_override_field(tmp_path):
    extracted = tmp_path / "extracted"
    extracted.mkdir()
    (extracted / "rooms.review.json").write_text("[]")
    (extracted / "sections.review.json").write_text("[]")
    (extracted / "courses.review.json").write_text(json.dumps([
        {"course_code": "KNOWN101"},
    ]))
    assumptions = tmp_path / "assumptions.json"
    assumptions.write_text(json.dumps({
        "default_building": "UNSPECIFIED",
        "default_room_capacity": 30,
        "default_room_type": "CLASSROOM",
        "default_section_headcount": 30,
        "course_profile_overrides": {
            "KNOWN101": {"comlab_requiremnt": "REQUIRED"},
        },
    }))

    try:
        build_operational_inputs(extracted, assumptions, tmp_path / "output")
    except ValueError as error:
        assert "unknown fields" in str(error)
        assert "comlab_requiremnt" in str(error)
    else:
        raise AssertionError("unknown course override field should be rejected")


def test_build_operational_inputs_rejects_empty_owner_override(tmp_path):
    extracted = tmp_path / "extracted"
    extracted.mkdir()
    (extracted / "rooms.review.json").write_text("[]")
    (extracted / "sections.review.json").write_text("[]")
    (extracted / "courses.review.json").write_text("[]")
    assumptions = tmp_path / "assumptions.json"
    assumptions.write_text(json.dumps({
        "default_building": "UNSPECIFIED",
        "default_room_capacity": 30,
        "default_room_type": "CLASSROOM",
        "default_section_headcount": 30,
        "additional_rooms": [{
            "room_code": "COMLAB 9", "building": "COT", "capacity": 30,
            "room_type": "COMPUTER_LAB",
        }],
        "room_owner_overrides": {"COMLAB 9": "   "},
    }))

    try:
        build_operational_inputs(extracted, assumptions, tmp_path / "output")
    except ValueError as error:
        assert "owner_instructor must not be empty" in str(error)
    else:
        raise AssertionError("empty owner override should fail during the build")


def test_build_operational_inputs_rejects_non_string_owner_override(tmp_path):
    extracted = tmp_path / "extracted"
    extracted.mkdir()
    (extracted / "rooms.review.json").write_text("[]")
    (extracted / "sections.review.json").write_text("[]")
    (extracted / "courses.review.json").write_text("[]")
    assumptions = tmp_path / "assumptions.json"
    assumptions.write_text(json.dumps({
        "default_building": "UNSPECIFIED",
        "default_room_capacity": 30,
        "default_room_type": "CLASSROOM",
        "default_section_headcount": 30,
        "additional_rooms": [{
            "room_code": "COMLAB 9", "building": "COT", "capacity": 30,
            "room_type": "COMPUTER_LAB",
        }],
        "room_owner_overrides": {"COMLAB 9": 123},
    }))

    try:
        build_operational_inputs(extracted, assumptions, tmp_path / "output")
    except ValueError as error:
        assert "owner_instructor" in str(error)
    else:
        raise AssertionError("non-string owner override should fail during the build")


def test_build_operational_inputs_normalizes_equivalent_owner_sources(tmp_path):
    extracted = tmp_path / "extracted"
    extracted.mkdir()
    (extracted / "rooms.review.json").write_text("[]")
    (extracted / "sections.review.json").write_text("[]")
    (extracted / "courses.review.json").write_text("[]")
    assumptions = tmp_path / "assumptions.json"
    assumptions.write_text(json.dumps({
        "default_building": "UNSPECIFIED",
        "default_room_capacity": 30,
        "default_room_type": "CLASSROOM",
        "default_section_headcount": 30,
        "additional_rooms": [{
            "room_code": "COMLAB 9", "building": "COT", "capacity": 30,
            "room_type": "COMPUTER_LAB", "owner_instructor": "Instructor, One",
        }],
        "room_owner_overrides": {"COMLAB 9": "  Instructor, One  "},
    }))

    build_operational_inputs(extracted, assumptions, tmp_path / "output")
    rooms = load_rooms(str(tmp_path / "output" / "rooms.json"))
    assert rooms[0].owner_instructor == "Instructor, One"


def test_build_operational_inputs_validates_only_review_course_code(tmp_path):
    extracted = tmp_path / "extracted"
    extracted.mkdir()
    (extracted / "rooms.review.json").write_text("[]")
    (extracted / "sections.review.json").write_text("[]")
    (extracted / "courses.review.json").write_text(json.dumps([{
        "course_code": "  KNOWN101  ",
        # Review metadata is evidence, not an operational CourseProfile. Even a
        # future colliding key must not be interpreted until explicitly copied
        # into course_profile_overrides.
        "min_resources": [],
    }]))
    assumptions = tmp_path / "assumptions.json"
    assumptions.write_text(json.dumps({
        "default_building": "UNSPECIFIED",
        "default_room_capacity": 30,
        "default_room_type": "CLASSROOM",
        "default_section_headcount": 30,
    }))

    build_operational_inputs(extracted, assumptions, tmp_path / "output")
    profiles = load_course_profiles(str(tmp_path / "output" / "course_profiles.json"))
    assert set(profiles) == {"KNOWN101"}
    assert profiles["KNOWN101"].min_resources == {}
