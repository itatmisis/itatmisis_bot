from __future__ import annotations

import csv
from collections import Counter
from datetime import datetime
from io import BytesIO, StringIO
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import Response
from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from community.attendance import AttendanceExportRecord


ExportFormat = Literal["csv", "xlsx"]
MOSCOW = ZoneInfo("Europe/Moscow")
HEADERS = [
    "ФИО", "Учебная группа", "Telegram", "Telegram ID", "Мероприятие / занятие",
    "Дата занятия (МСК)", "Статус посещения", "Время отметки (МСК)", "ID даты",
]


ATTENDANCE_LABELS = {
    "confirmed": "Подтверждено",
    "revoked": "Отозвано",
    "no_checkin": "Зарегистрирован, нет отметки",
    "registered": "Зарегистрирован",
    "registered_late": "Регистрация после мероприятия",
    "submitted": "Заявка на рассмотрении",
    "waitlisted": "В листе ожидания",
}


def attendance_export(
    records: list[AttendanceExportRecord], *, file_format: ExportFormat, filename: str,
) -> Response:
    rows = [
        [
            record.display_name, record.educational_group or "",
            f"@{record.username}" if record.username else "", str(record.user_id),
            record.event_title, record.starts_at.astimezone(MOSCOW).replace(tzinfo=None),
            ATTENDANCE_LABELS.get(record.status, record.status),
            record.checked_in_at.astimezone(MOSCOW).replace(tzinfo=None) if record.checked_in_at else None, record.occurrence_id,
        ]
        for record in records
    ]
    if file_format == "csv":
        output = StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(HEADERS)
        for row in rows:
            values = []
            for value in row:
                text = value.strftime("%d.%m.%Y %H:%M:%S") if isinstance(value, datetime) else "" if value is None else str(value)
                if text.lstrip().startswith(("=", "+", "-", "@")) or text.startswith(("\t", "\r", "\n")):
                    text = "'" + text
                values.append(text)
            writer.writerow(values)
        content = ("\ufeff" + output.getvalue()).encode("utf-8")
        media_type = "text/csv; charset=utf-8"
    else:
        workbook = Workbook()
        sheet = workbook.active
        assert sheet is not None
        sheet.title = "Посещаемость"
        sheet.append(HEADERS)
        for index, row in enumerate(rows, start=2):
            for column, value in enumerate(row, start=1):
                cell = sheet.cell(index, column, ILLEGAL_CHARACTERS_RE.sub("", value) if isinstance(value, str) else value)
                if isinstance(value, str):
                    cell.data_type = "s"
                cell.alignment = Alignment(vertical="top", wrap_text=True)
            for column in (6, 8):
                sheet.cell(index, column).number_format = "dd.mm.yyyy hh:mm:ss"
        for cell in sheet[1]:
            cell.fill = PatternFill("solid", fgColor="2B2740")
            cell.font = Font(color="FFFFFF", bold=True)
            cell.alignment = Alignment(vertical="center", wrap_text=True)
        for index, width in enumerate((36, 20, 24, 22, 36, 24, 22, 24, 12), start=1):
            sheet.column_dimensions[get_column_letter(index)].width = width
        sheet.row_dimensions[1].height = 34
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        binary = BytesIO()
        workbook.save(binary)
        content = binary.getvalue()
        media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    return _download_response(content, filename=filename, media_type=media_type)


def course_attendance_matrix_export(
    records: list[AttendanceExportRecord], *, filename: str,
) -> Response:
    """One row per Telegram user, one column per occurrence with a registration or attendance."""
    people: dict[int, AttendanceExportRecord] = {}
    occurrences: dict[int, AttendanceExportRecord] = {}
    marks: dict[tuple[int, int], AttendanceExportRecord] = {}
    for record in records:
        people[record.user_id] = record
        occurrences[record.occurrence_id] = record
        key = (record.user_id, record.occurrence_id)
        previous = marks.get(key)
        if previous is None or (record.checked_in_at is not None and (
            previous.checked_in_at is None or (record.checked_in_at, record.id or 0) > (previous.checked_in_at, previous.id or 0)
        )):
            marks[key] = record
    lessons = sorted(occurrences.values(), key=lambda item: (item.starts_at, item.occurrence_id))
    participants = sorted(people.values(), key=lambda item: (item.display_name.casefold(), item.user_id))
    lesson_headers = [
        f"{lesson.event_title}\n{lesson.starts_at.astimezone(MOSCOW):%d.%m.%Y %H:%M}"
        for lesson in lessons
    ]
    repeated_headers = Counter(lesson_headers)
    headers = [*HEADERS[:4], *[
        f"{label}\nЗанятие {index + 1}" if repeated_headers[label] > 1 else label
        for index, label in enumerate(lesson_headers)
    ], "Всего"]
    workbook = Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet.title = "Посещаемость по занятиям"
    sheet.sheet_view.showGridLines = False
    sheet.append(["Посещаемость по занятиям"])
    sheet.append([
        "1 — посещение. 0 — занятие закончилось, у зарегистрированного участника нет отметки. Пустая ячейка — нет данных."
        if records else "Отметок посещаемости пока нет."
    ])
    sheet.append([])
    sheet.append([ILLEGAL_CHARACTERS_RE.sub("", label) for label in headers])
    lesson_totals = [0] * len(lessons)
    for person in participants:
        values: list[int | str | None] = []
        for index, lesson in enumerate(lessons):
            mark = marks.get((person.user_id, lesson.occurrence_id))
            if mark is not None and mark.status == "confirmed":
                values.append(1)
                lesson_totals[index] += 1
            elif mark is not None:
                values.append(0 if mark.status == "no_checkin" else ATTENDANCE_LABELS.get(mark.status, mark.status))
            else:
                values.append(None)
        row_values = [
            person.display_name, person.educational_group or "",
            f"@{person.username}" if person.username else "", str(person.user_id),
            *values, sum(value == 1 for value in values),
        ]
        sheet.append([ILLEGAL_CHARACTERS_RE.sub("", value) if isinstance(value, str) else value for value in row_values])
    last_data_row = sheet.max_row
    if participants:
        sheet.append(["Всего посещений", None, None, None, *lesson_totals, sum(lesson_totals)])
    # Contact values and lesson titles are always literal text, including '='.
    for row in sheet:
        for cell in row:
            if isinstance(cell.value, str):
                cell.value = ILLEGAL_CHARACTERS_RE.sub("", cell.value)
                cell.data_type = "s"
            cell.font = Font(name="Arial", size=11, color="252334")
            cell.alignment = Alignment(vertical="center", wrap_text=True)
    for index, width in enumerate((36, 20, 24, 22, *([22] * len(lessons)), 12), start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    last_column = get_column_letter(len(headers))
    sheet.merge_cells(f"A1:{last_column}1")
    sheet.merge_cells(f"A2:{last_column}2")
    sheet["A1"].font = Font(name="Arial", size=15, bold=True, color="2B2740")
    sheet.row_dimensions[1].height = 28
    sheet.row_dimensions[2].height = 32
    sheet.row_dimensions[3].height = 8
    sheet.row_dimensions[4].height = min(409, max(
        48, 15 * max(sum(max(1, (len(line) + 19) // 20) for line in label.splitlines()) for label in headers) + 10,
    ))
    for cell in sheet[4]:
        cell.fill = PatternFill("solid", fgColor="2B2740")
        cell.font = Font(name="Arial", size=11, bold=True, color="FFFFFF")
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for row in sheet.iter_rows(min_row=5, max_row=last_data_row):
        sheet.row_dimensions[row[0].row].height = min(409, max(30, 15 * ((len(str(row[0].value or "")) + 31) // 32) + 10))
        for cell in row[4:]:
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            if cell.column < len(headers) and cell.value == 1:
                cell.fill = PatternFill("solid", fgColor="E4F3E9")
                cell.font = Font(name="Arial", size=11, color="206B3E")
    if participants:
        for cell in sheet[sheet.max_row]:
            cell.fill = PatternFill("solid", fgColor="EBE7F2")
            cell.font = Font(name="Arial", size=11, bold=True, color="2B2740")
    sheet.freeze_panes = "E5"
    sheet.auto_filter.ref = f"A4:{last_column}{last_data_row}"
    binary = BytesIO()
    workbook.save(binary)
    return _download_response(
        binary.getvalue(), filename=filename,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


def _download_response(content: bytes, *, filename: str, media_type: str) -> Response:
    return Response(content=content, media_type=media_type, headers={
        "Content-Disposition": f'attachment; filename="{filename}"',
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
        "Access-Control-Allow-Origin": "https://web.telegram.org",
    })
