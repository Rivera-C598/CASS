import json
import pytest
from prototype.inputs.rooms import load_rooms


def test_load_rooms(tmp_path):
    path = tmp_path / "rooms.json"
    path.write_text(json.dumps([
        {"room_code": "COMLAB 1", "building": "COT", "capacity": 40,
         "room_type": "COMPUTER_LAB", "resources": {"computers": 40, "internet": True}},
        {"room_code": "RM 29", "building": "COT", "capacity": 45, "room_type": "CLASSROOM"},
    ]))
    rooms = load_rooms(str(path))
    assert len(rooms) == 2
    assert rooms[0].room_code == "COMLAB 1"
    assert rooms[0].resources["computers"] == 40
    assert rooms[1].resources == {}


def test_duplicate_room_code_raises(tmp_path):
    # Same guard as load_sections/load_course_profiles: a duplicate room_code
    # would silently collide inside room_allocator.py's assign_vars dict.
    path = tmp_path / "rooms.json"
    path.write_text(json.dumps([
        {"room_code": "RM 29", "building": "COT", "capacity": 45, "room_type": "CLASSROOM"},
        {"room_code": "RM 29", "building": "COT", "capacity": 30, "room_type": "CLASSROOM"},
    ]))
    with pytest.raises(ValueError, match="duplicate room_code"):
        load_rooms(str(path))
