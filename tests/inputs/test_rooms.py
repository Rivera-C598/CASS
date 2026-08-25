import json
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
