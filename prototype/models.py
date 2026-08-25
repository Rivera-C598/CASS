from typing import Literal
import re

from pydantic import BaseModel, Field, field_validator, model_validator

Day = Literal["MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY"]
Modality = Literal["F2F", "ONLINE", "ALM", "HYBRID"]
RoomType = Literal["CLASSROOM", "COMPUTER_LAB", "SPECIALIZED_LAB"]
ResourceLevel = Literal["REQUIRED", "STRONGLY_PREFERRED", "PREFERRED", "NOT_NEEDED"]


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

    @field_validator("resources")
    @classmethod
    def _reject_negative_resources(cls, value: dict[str, int | bool]) -> dict[str, int | bool]:
        if any(not isinstance(quantity, bool) and quantity < 0 for quantity in value.values()):
            raise ValueError("resource quantities cannot be negative")
        return value


class Section(BaseModel):
    section_code: str
    headcount: int = Field(default=40, gt=0)

    @field_validator("section_code")
    @classmethod
    def _require_non_empty_code(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("must not be empty")
        return value


class CourseProfile(BaseModel):
    course_code: str
    comlab_requirement: ResourceLevel = "NOT_NEEDED"
    specialized_resource: str | None = None
    specialized_requirement: ResourceLevel = "NOT_NEEDED"
    min_resources: dict[str, int] = Field(default_factory=dict)

    @field_validator("course_code")
    @classmethod
    def _require_non_empty_code(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("must not be empty")
        return value

    @field_validator("min_resources")
    @classmethod
    def _reject_negative_minimums(cls, value: dict[str, int]) -> dict[str, int]:
        if any(quantity < 0 for quantity in value.values()):
            raise ValueError("minimum resource quantities cannot be negative")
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
