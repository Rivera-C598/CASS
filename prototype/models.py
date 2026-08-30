from typing import Literal
import re

from pydantic import BaseModel, Field, field_validator, model_validator

Day = Literal["MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY"]
Modality = Literal["F2F", "ONLINE", "ALM", "HYBRID"]
RoomType = Literal["CLASSROOM", "COMPUTER_LAB", "SPECIALIZED_LAB"]
ResourceLevel = Literal["REQUIRED", "STRONGLY_PREFERRED", "PREFERRED", "NOT_NEEDED"]
SubjectCategory = Literal["MAJOR", "GENERAL_EDUCATION", "OTHER"]
CoveragePriority = Literal["CRITICAL", "HIGH", "NORMAL"]
RoomUsePriority = Literal["NORMAL", "LAST_RESORT"]


class Meeting(BaseModel):
    instructor: str
    course_code: str
    section: str
    year_level: int
    day: Day
    start_time: str
    end_time: str
    modality: Modality
    room: str | None = None

    @field_validator("instructor", "course_code", "section")
    @classmethod
    def _require_non_empty_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("must not be empty")
        return value

    @field_validator("year_level")
    @classmethod
    def _require_positive_year_level(cls, value: int) -> int:
        if value < 1:
            raise ValueError("year_level must be positive")
        return value

    @field_validator("start_time", "end_time")
    @classmethod
    def _validate_hhmm(cls, value: str) -> str:
        match = re.fullmatch(r"(\d{1,2}):(\d{2})", value.strip())
        if not match:
            raise ValueError("time must use HH:MM format")
        hours, minutes = int(match.group(1)), int(match.group(2))
        if hours > 23 or minutes > 59:
            raise ValueError("time must be a valid 24-hour clock value")
        return f"{hours:02d}:{minutes:02d}"

    @model_validator(mode="after")
    def _validate_meeting_invariants(self) -> "Meeting":
        start_h, start_m = map(int, self.start_time.split(":"))
        end_h, end_m = map(int, self.end_time.split(":"))
        if (end_h, end_m) <= (start_h, start_m):
            raise ValueError("end_time must be later than start_time")
        if self.modality in {"ONLINE", "ALM"} and self.room is not None:
            raise ValueError(f"{self.modality} meetings cannot carry a physical room")
        return self


class Room(BaseModel):
    room_code: str
    building: str
    capacity: int = Field(gt=0)
    room_type: RoomType
    resources: dict[str, int | bool] = Field(default_factory=dict)
    owner_instructor: str | None = None
    location_zone: str | None = None
    use_priority: RoomUsePriority = "NORMAL"
    travel_penalty: int = Field(default=0, ge=0)
    allowed_course_codes: list[str] | None = None
    unavailable_days: list[Day] = Field(default_factory=list)
    reserved_instructor_by_day: dict[Day, str] = Field(default_factory=dict)

    @field_validator("room_code", "building")
    @classmethod
    def _require_non_empty_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("must not be empty")
        return value

    @field_validator("owner_instructor")
    @classmethod
    def _strip_owner_or_none(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError(
                "owner_instructor must not be empty; omit the field or use null"
            )
        return value

    @field_validator("location_zone")
    @classmethod
    def _strip_zone_or_none(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None

    @field_validator("resources")
    @classmethod
    def _reject_negative_resources(cls, value: dict[str, int | bool]) -> dict[str, int | bool]:
        if any(not isinstance(quantity, bool) and quantity < 0 for quantity in value.values()):
            raise ValueError("resource quantities cannot be negative")
        return value

    @field_validator("allowed_course_codes")
    @classmethod
    def _validate_allowed_course_codes(
        cls, value: list[str] | None,
    ) -> list[str] | None:
        if value is None:
            return None
        normalized = [course_code.strip() for course_code in value]
        if not normalized or any(not course_code for course_code in normalized):
            raise ValueError("allowed_course_codes must contain non-empty course codes")
        folded = [course_code.casefold() for course_code in normalized]
        if len(folded) != len(set(folded)):
            raise ValueError("allowed_course_codes cannot contain duplicates")
        return normalized

    @field_validator("unavailable_days")
    @classmethod
    def _reject_duplicate_unavailable_days(cls, value: list[Day]) -> list[Day]:
        if len(value) != len(set(value)):
            raise ValueError("unavailable_days cannot contain duplicates")
        return value

    @field_validator("reserved_instructor_by_day")
    @classmethod
    def _validate_day_reservations(cls, value: dict[Day, str]) -> dict[Day, str]:
        normalized = {day: instructor.strip() for day, instructor in value.items()}
        if any(not instructor for instructor in normalized.values()):
            raise ValueError("reserved instructors must not be empty")
        return normalized


class Section(BaseModel):
    section_code: str
    headcount: int = Field(default=40, gt=0)
    program_code: str | None = None

    @field_validator("section_code")
    @classmethod
    def _require_non_empty_code(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("must not be empty")
        return value

    @field_validator("program_code")
    @classmethod
    def _strip_program_or_none(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None


class CourseProfile(BaseModel):
    course_code: str
    comlab_requirement: ResourceLevel = "NOT_NEEDED"
    specialized_resource: str | None = None
    specialized_requirement: ResourceLevel = "NOT_NEEDED"
    min_resources: dict[str, int] = Field(default_factory=dict)
    allowed_room_types: list[RoomType] | None = None
    subject_category: SubjectCategory = "OTHER"
    coverage_priority: CoveragePriority = "NORMAL"

    @model_validator(mode="before")
    @classmethod
    def _derive_default_coverage_priority(cls, value):
        if not isinstance(value, dict) or "coverage_priority" in value:
            return value
        resolved = dict(value)
        if (
            resolved.get("comlab_requirement") == "REQUIRED"
            or resolved.get("specialized_requirement") == "REQUIRED"
            or resolved.get("min_resources")
        ):
            resolved["coverage_priority"] = "CRITICAL"
        elif resolved.get("subject_category") == "MAJOR":
            resolved["coverage_priority"] = "HIGH"
        return resolved

    @field_validator("course_code")
    @classmethod
    def _require_non_empty_code(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("must not be empty")
        return value

    @field_validator("specialized_resource")
    @classmethod
    def _strip_specialized_resource_or_none(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None

    @field_validator("min_resources")
    @classmethod
    def _reject_negative_minimums(cls, value: dict[str, int]) -> dict[str, int]:
        if any(quantity < 0 for quantity in value.values()):
            raise ValueError("minimum resource quantities cannot be negative")
        return value

    @field_validator("allowed_room_types")
    @classmethod
    def _validate_allowed_room_types(
        cls, value: list[RoomType] | None,
    ) -> list[RoomType] | None:
        if value is None:
            return None
        if not value:
            raise ValueError("allowed_room_types cannot be empty")
        if len(value) != len(set(value)):
            raise ValueError("allowed_room_types cannot contain duplicates")
        return value

    @model_validator(mode="after")
    def _reject_conflicting_required_room_types(self) -> "CourseProfile":
        # RoomType is single-valued (a room is COMPUTER_LAB *or* SPECIALIZED_LAB,
        # never both) -- so both fields REQUIRED simultaneously is structurally
        # unsatisfiable: candidate_rooms would always return [], silently
        # indistinguishable from a genuine room shortage. The correct pattern for
        # "a REQUIRED specialized room that also needs N computers" is
        # specialized_requirement="REQUIRED" + min_resources={"computers": N},
        # not both requirement fields set to REQUIRED.
        if self.comlab_requirement == "REQUIRED" and self.specialized_requirement == "REQUIRED":
            raise ValueError(
                f"{self.course_code}: comlab_requirement and specialized_requirement "
                "cannot both be REQUIRED -- a room can't be both COMPUTER_LAB and "
                "SPECIALIZED_LAB. Use min_resources for an additional quantity "
                "requirement on top of a single REQUIRED room type instead."
            )
        return self


class OfferingSelector(BaseModel):
    instructor: str
    course_code: str
    section: str

    @field_validator("instructor", "course_code", "section")
    @classmethod
    def _strip_non_empty(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("must not be empty")
        return value

    def key(self) -> tuple[str, str, str]:
        return self.instructor, self.course_code, self.section


class LockedAssignment(BaseModel):
    instructor: str
    course_code: str
    section: str
    day: Day
    start_time: str
    end_time: str
    room_code: str
    year_level: int = Field(default=1, gt=0)

    @field_validator("instructor", "course_code", "section", "room_code")
    @classmethod
    def _strip_non_empty(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("must not be empty")
        return value

    @field_validator("start_time", "end_time")
    @classmethod
    def _validate_hhmm(cls, value: str) -> str:
        return Meeting._validate_hhmm(value)

    @model_validator(mode="after")
    def _validate_time_order(self) -> "LockedAssignment":
        start_h, start_m = map(int, self.start_time.split(":"))
        end_h, end_m = map(int, self.end_time.split(":"))
        if (end_h, end_m) <= (start_h, start_m):
            raise ValueError("end_time must be later than start_time")
        return self

    def offering_key(self) -> tuple[str, str, str]:
        return self.instructor, self.course_code, self.section
