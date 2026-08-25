"""Generate and solve a small, fully reproducible CASS demonstration."""

import json
from pathlib import Path

import openpyxl

from prototype.cli import run


DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def _add_faculty_sheet(workbook, instructor: str, meetings: list[dict]) -> None:
    worksheet = workbook.create_sheet(instructor)
    worksheet["D15"] = instructor
    worksheet["B21"] = "TIME"
    for column, day in zip("CDEFGHI", DAYS):
        worksheet[f"{column}21"] = day

    next_row_by_day = {day.upper(): 22 for day in DAYS}
    column_by_day = {day.upper(): column for column, day in zip("CDEFGHI", DAYS)}
    for meeting in meetings:
        day = meeting["day"].upper()
        row = next_row_by_day[day]
        column = column_by_day[day]
        worksheet[f"{column}{row}"] = f"-{meeting['course_code']}"
        worksheet[f"{column}{row + 1}"] = meeting["section"]
        worksheet[f"{column}{row + 2}"] = meeting["room"]
        worksheet[f"{column}{row + 3}"] = f"{meeting['start']} - {meeting['end']}"
        next_row_by_day[day] += 4


def create_demo_workspace(destination: str | Path = "output/demo") -> Path:
    destination = Path(destination)
    input_dir = destination / "inputs"
    input_dir.mkdir(parents=True, exist_ok=True)

    faculty_path = input_dir / "DEMO_FACULTY_SCHEDULE.xlsx"
    workbook = openpyxl.Workbook()
    workbook.remove(workbook.active)
    _add_faculty_sheet(workbook, "Instructor Alpha", [
        {"course_code": "PROG101", "section": "BSIT 1A - 26", "day": "MONDAY",
         "start": "09:00", "end": "12:00", "room": "COMLAB 1"},
        {"course_code": "ENG101", "section": "BSIT 1A - 26", "day": "TUESDAY",
         "start": "09:00", "end": "11:00", "room": "RM 101"},
        {"course_code": "AP6", "section": "BSIT 1A - 26", "day": "FRIDAY",
         "start": "13:00", "end": "16:00", "room": "RM 101"},
    ])
    _add_faculty_sheet(workbook, "Instructor Beta", [
        {"course_code": "THEORY401", "section": "BSIT 4A - 26", "day": "MONDAY",
         "start": "09:00", "end": "12:00", "room": "RM 101"},
        {"course_code": "CAD401", "section": "BSIT 4A - 26", "day": "WEDNESDAY",
         "start": "13:00", "end": "16:00", "room": "DRAFT LAB"},
    ])
    workbook.save(faculty_path)

    rooms_path = input_dir / "rooms.json"
    rooms_path.write_text(json.dumps([
        {"room_code": "COMLAB 1", "building": "DEMO", "capacity": 40,
         "room_type": "COMPUTER_LAB", "resources": {"computers": 40, "internet": True}},
        {"room_code": "RM 101", "building": "DEMO", "capacity": 45,
         "room_type": "CLASSROOM", "resources": {"projector": True}},
        {"room_code": "DRAFT LAB", "building": "DEMO", "capacity": 30,
         "room_type": "SPECIALIZED_LAB", "resources": {"autocad_seats": 25}},
    ], indent=2), encoding="utf-8")

    sections_path = input_dir / "sections.json"
    sections_path.write_text(json.dumps([
        {"section_code": "BSIT 1A - 26", "headcount": 35},
        {"section_code": "BSIT 4A - 26", "headcount": 25},
    ], indent=2), encoding="utf-8")

    profiles_path = input_dir / "course_profiles.json"
    profiles_path.write_text(json.dumps([
        {"course_code": "PROG101", "comlab_requirement": "STRONGLY_PREFERRED"},
        {"course_code": "THEORY401", "comlab_requirement": "PREFERRED"},
        {"course_code": "CAD401", "specialized_requirement": "REQUIRED",
         "min_resources": {"autocad_seats": 20}},
    ], indent=2), encoding="utf-8")

    output_path = destination / "CASS_DEMO_SCHEDULE.xlsx"
    _, report, solver_result = run(
        faculty_xlsx_paths=[str(faculty_path)],
        rooms_path=str(rooms_path),
        sections_path=str(sections_path),
        course_profiles_path=str(profiles_path),
        filter_path=None,
        output_path=str(output_path),
        time_limit_seconds=30,
    )
    if report.has_errors or not solver_result.is_optimal:
        raise RuntimeError(
            f"Demo did not produce an optimal clean result: status={solver_result.status}, "
            f"findings={len(report.findings)}"
        )
    return output_path


def main() -> None:
    output_path = create_demo_workspace()
    print(f"Wrote verified demo schedule to {output_path}")


if __name__ == "__main__":
    main()
