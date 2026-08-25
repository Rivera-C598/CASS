import re

# Matches a digit immediately followed by a section letter, e.g. "2C" in
# "BIT COMP - 2C 26" or "2A" in "BSTM 2A - 26". Real section codes use both
# orderings (dash-before-year and dash-after-year) so this deliberately does
# not anchor on the dash.
YEAR_LEVEL_PATTERN = re.compile(r"(\d)[A-Z]")


def parse_year_level(section_code: str) -> int | None:
    match = YEAR_LEVEL_PATTERN.search(section_code)
    if match:
        return int(match.group(1))
    return None
