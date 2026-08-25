import re

# Matches a digit immediately followed by a section letter, e.g. "2C" in
# "BIT COMP - 2C 26" or "2A" in "BSTM 2A - 26". Real section codes use both
# orderings (dash-before-year and dash-after-year) so this deliberately does
# not anchor on the dash.
YEAR_LEVEL_PATTERN = re.compile(r"(\d)[A-Z]")


def parse_year_level(section_code: str) -> int | None:
    """Returns None when no digit-letter pattern is found at all (caller routes
    this to the rejected/CONFLICTS list, per build_meeting's contract). Note this
    is a lexical match only -- it cannot distinguish a genuine section suffix
    (e.g. "2C") from a course-code substring that happens to fit the same shape
    (e.g. "315L") if a misaligned block (block_scanner's `suspect` flag) ever
    hands it the wrong field. Callers that receive a `suspect=True` raw record
    should reject it independent of what this function returns."""
    match = YEAR_LEVEL_PATTERN.search(section_code)
    if match:
        return int(match.group(1))
    return None
