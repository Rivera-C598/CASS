import json
import pytest
from prototype.inputs.sections import load_sections, get_section
from prototype.models import Section


def test_load_sections_and_default_missing(tmp_path):
    path = tmp_path / "sections.json"
    path.write_text(json.dumps([{"section_code": "BSIT 3A", "headcount": 35}]))
    sections = load_sections(str(path))
    assert sections["BSIT 3A"].headcount == 35
    missing = get_section(sections, "BSIT 9Z")
    assert missing.headcount == 40


def test_get_section_returns_present_value_unmodified():
    sections = {"BSIT 3A": Section(section_code="BSIT 3A", headcount=35)}
    assert get_section(sections, "BSIT 3A").headcount == 35


def test_duplicate_section_code_raises(tmp_path):
    path = tmp_path / "sections.json"
    path.write_text(json.dumps([
        {"section_code": "BSIT 3A", "headcount": 35},
        {"section_code": "BSIT 3A", "headcount": 50},
    ]))
    with pytest.raises(ValueError, match="duplicate section_code"):
        load_sections(str(path))
