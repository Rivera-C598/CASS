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
        "course_profile_overrides": {
            "CC 112 L": {"comlab_requirement": "STRONGLY_PREFERRED"},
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
    assert manifest["owned_rooms"] == 1
    assert sections["BSIT 1A - 26"].headcount == 30
    assert profiles["CC 112 L"].comlab_requirement == "STRONGLY_PREFERRED"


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
