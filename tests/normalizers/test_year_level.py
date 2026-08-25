from prototype.normalizers.year_level import parse_year_level


def test_year_before_dash():
    assert parse_year_level("BIT COMP - 2C 26") == 2


def test_year_after_program_before_dash():
    assert parse_year_level("BSTM 2A - 26") == 2


def test_first_year_section():
    assert parse_year_level("BIT COMP - 1B 26") == 1


def test_unparseable_section_returns_none():
    assert parse_year_level("SOME WEIRD LABEL") is None
