import json
from prototype.models import Section

DEFAULT_HEADCOUNT = 40


def load_sections(path: str) -> dict[str, Section]:
    with open(path, "r", encoding="utf-8") as f:
        raw = json.load(f)
    return {entry["section_code"]: Section(**entry) for entry in raw}


def get_section(sections: dict[str, Section], section_code: str) -> Section:
    """Missing section -> safe default headcount (design doc §5)."""
    return sections.get(section_code, Section(section_code=section_code, headcount=DEFAULT_HEADCOUNT))
