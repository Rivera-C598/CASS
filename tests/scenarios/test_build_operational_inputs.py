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
    assert sections["BSIT 1A - 26"].headcount == 30
    assert profiles["CC 112 L"].comlab_requirement == "STRONGLY_PREFERRED"
