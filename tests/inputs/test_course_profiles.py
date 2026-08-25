import json
import pytest
from prototype.inputs.course_profiles import load_course_profiles, get_course_profile
from prototype.models import CourseProfile


def test_load_course_profiles_and_default_missing(tmp_path):
    path = tmp_path / "course_profiles.json"
    path.write_text(json.dumps([
        {"course_code": "PC318", "comlab_requirement": "STRONGLY_PREFERRED"},
    ]))
    profiles = load_course_profiles(str(path))
    assert profiles["PC318"].comlab_requirement == "STRONGLY_PREFERRED"
    missing = get_course_profile(profiles, "UNKNOWN101")
    assert missing.comlab_requirement == "NOT_NEEDED"
    assert missing.specialized_requirement == "NOT_NEEDED"


def test_get_course_profile_returns_present_value_unmodified():
    profiles = {"PC318": CourseProfile(course_code="PC318", comlab_requirement="REQUIRED")}
    assert get_course_profile(profiles, "PC318").comlab_requirement == "REQUIRED"


def test_duplicate_course_code_raises(tmp_path):
    path = tmp_path / "course_profiles.json"
    path.write_text(json.dumps([
        {"course_code": "PC318", "comlab_requirement": "STRONGLY_PREFERRED"},
        {"course_code": "PC318", "comlab_requirement": "REQUIRED"},
    ]))
    with pytest.raises(ValueError, match="duplicate course_code"):
        load_course_profiles(str(path))
