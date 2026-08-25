from prototype.normalizers.year_level import normalize_section_code, parse_year_level


def test_year_before_dash():
    assert parse_year_level("BIT COMP - 2C 26") == 2


def test_year_after_program_before_dash():
    assert parse_year_level("BSTM 2A - 26") == 2


def test_first_year_section():
    assert parse_year_level("BIT COMP - 1B 26") == 1


def test_unparseable_section_returns_none():
    assert parse_year_level("SOME WEIRD LABEL") is None


def test_letterless_day_section_defaults_to_a():
    assert normalize_section_code("BSEE 1 - 26") == "BSEE 1A - 26"
    assert parse_year_level("BSEE 1 - 26") == 1


def test_letterless_night_section_defaults_to_a():
    assert normalize_section_code("BSME 2 N - 26") == "BSME 2A N - 26"
    assert normalize_section_code("BSME 1- 26") == "BSME 1A - 26"
