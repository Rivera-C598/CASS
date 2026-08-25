import json
from prototype.models import Section

DEFAULT_HEADCOUNT = 40


def load_sections(path: str) -> dict[str, Section]:
    with open(path, "r", encoding="utf-8") as f:
        raw = json.load(f)
    sections: dict[str, Section] = {}
    for entry in raw:
        code = entry["section_code"]
        if code in sections:
            # sections.json is hand-authored (design doc §6) -- the exact class of
            # input most prone to copy-paste duplication. A silent last-write-wins
            # here would corrupt headcount data feeding the solver's H004 capacity
            # constraint with no trace for the operator to debug.
            raise ValueError(f"{path}: duplicate section_code {code!r}")
        sections[code] = Section(**entry)
    return sections


def get_section(sections: dict[str, Section], section_code: str) -> Section:
    """Missing section -> safe default headcount (design doc §5)."""
    return sections.get(section_code, Section(section_code=section_code, headcount=DEFAULT_HEADCOUNT))
