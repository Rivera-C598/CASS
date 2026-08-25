from typing import Literal
from pydantic import BaseModel, Field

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
