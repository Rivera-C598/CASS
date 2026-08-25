from prototype.normalizers.modality import infer_modality


def test_plain_room_code_is_f2f():
    modality, room = infer_modality("Rm. 29")
    assert modality == "F2F"
    assert room == "Rm. 29"


def test_alm_text_is_online_with_no_room():
    modality, room = infer_modality("Alternative Learning Modality CME 5")
    assert modality == "ALM"
    assert room is None


def test_alm_text_case_insensitive():
    modality, room = infer_modality("alternative learning modality room 5")
    assert modality == "ALM"
    assert room is None


def test_missing_room_field_defaults_f2f_with_no_room():
    modality, room = infer_modality(None)
    assert modality == "F2F"
    assert room is None
