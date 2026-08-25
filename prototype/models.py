from typing import Literal
from pydantic import BaseModel, Field, model_validator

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


class Room(BaseModel):
    room_code: str
    building: str
    capacity: int
    room_type: RoomType
    resources: dict[str, int | bool] = Field(default_factory=dict)


class Section(BaseModel):
    section_code: str
    headcount: int = 40


class CourseProfile(BaseModel):
    course_code: str
    comlab_requirement: ResourceLevel = "NOT_NEEDED"
    specialized_resource: str | None = None
    specialized_requirement: ResourceLevel = "NOT_NEEDED"
    min_resources: dict[str, int] = Field(default_factory=dict)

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
