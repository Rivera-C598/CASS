import json
from prototype.inputs.sections import load_sections, get_section


def test_load_sections_and_default_missing(tmp_path):
    path = tmp_path / "sections.json"
    path.write_text(json.dumps([{"section_code": "BSIT 3A", "headcount": 35}]))
    sections = load_sections(str(path))
    assert sections["BSIT 3A"].headcount == 35
    missing = get_section(sections, "BSIT 9Z")
    assert missing.headcount == 40
