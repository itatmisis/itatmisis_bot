from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from io import BytesIO
from typing import overload
from zoneinfo import ZoneInfo

from fastapi import Response
from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from community.attendance import AttendanceExportRecord
from web.attendance_exports import ATTENDANCE_LABELS
from community.application_identity import application_identity_answer
from community.events import EventDetails, EventPlanView, OccurrenceView
from community.feedback import FeedbackView
from community.participation import Application, Team


MOSCOW_TIMEZONE = ZoneInfo("Europe/Moscow")
HEADER_FILL = PatternFill("solid", fgColor="2B2740")
SECTION_FILL = PatternFill("solid", fgColor="EEEAF7")
STATUS_LABELS = {
    "new": "Новый",
    "in_progress": "В работе",
    "resolved": "Решён",
    "closed": "Закрыт",
    "submitted": "Новая",
    "approved": "Принята",
    "waitlisted": "В листе ожидания",
    "rejected": "Отклонена администратором",
    "withdrawn": "Отозвана",
    "confirmed": "Подтверждено",
    "revoked": "Отозвано",
    "scheduled": "Запланировано",
    "moved": "Перенесено",
    "cancelled": "Отменено",
    "completed": "Завершено",
}
ACTIVE_REGISTRATION_STATUSES = {"submitted", "approved", "waitlisted"}
SOURCE_LABELS = {
    "self_qr": "QR участника",
    "manual": "Вручную",
    "import": "Импорт",
    "registration": "Регистрация",
    "mini_app": "Mini App",
    "bot": "Бот",
    "admin": "Администратор",
    "migration": "Миграция",
}
FEEDBACK_TYPE_LABELS = {
    "feedback": "Обратная связь",
    "bug_report": "Ошибка",
}


def _excel_text(value: object | None) -> str:
    text = ILLEGAL_CHARACTERS_RE.sub("", str(value or ""))
    if text.lstrip().startswith(("=", "+", "-", "@")) or text.startswith(
        ("\t", "\r", "\n")
    ):
        return "'" + text
    return text


@overload
def _excel_datetime(value: datetime) -> datetime: ...


@overload
def _excel_datetime(value: None) -> None: ...


def _excel_datetime(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.astimezone(MOSCOW_TIMEZONE).replace(tzinfo=None)


def _application_answer(
    application: Application,
    prefill: str,
    fallback: str | None,
) -> str:
    return application_identity_answer(
        application.form_answers, application.form_snapshot, prefill, fallback
    )


def _application_name(application: Application) -> str:
    return _application_answer(
        application,
        "full_name",
        application.user_display_name,
    )


def _application_username(application: Application) -> str:
    fallback = f"@{application.user_username}" if application.user_username else ""
    return _application_answer(application, "telegram", fallback)


def _application_group(application: Application) -> str:
    return _application_answer(
        application,
        "educational_group",
        application.user_educational_group,
    )


def _style_title(worksheet, title: str, subtitle: str = "") -> int:
    worksheet.sheet_view.showGridLines = False
    worksheet.sheet_properties.tabColor = "8E82B4"
    worksheet["A2"] = title
    worksheet["A2"].font = Font(size=15, bold=True, color="211D2D")
    if subtitle:
        worksheet["A3"] = subtitle
        worksheet["A3"].font = Font(size=10, italic=True, color="6B6577")
    return 4


def _style_table(worksheet, header_row: int, widths: list[int]) -> None:
    for cell in worksheet[header_row]:
        cell.fill = HEADER_FILL
        cell.font = Font(color="FFFFFF", bold=True)
        cell.alignment = Alignment(
            horizontal="center", vertical="center", wrap_text=True
        )
    worksheet.row_dimensions[header_row].height = 34
    worksheet.freeze_panes = f"A{header_row + 1}"
    worksheet.auto_filter.ref = worksheet.dimensions
    for row in worksheet.iter_rows(min_row=header_row + 1):
        for cell in row:
            if isinstance(cell.value, str):
                cell.data_type = "s"
            cell.alignment = Alignment(vertical="top", wrap_text=True, indent=1)
    for index, width in enumerate(widths, start=1):
        worksheet.column_dimensions[get_column_letter(index)].width = width
    worksheet.sheet_properties.pageSetUpPr.fitToPage = True
    worksheet.page_setup.orientation = "landscape"
    worksheet.page_setup.paperSize = worksheet.PAPERSIZE_A4
    worksheet.page_setup.fitToWidth = 1
    worksheet.page_setup.fitToHeight = 0
    worksheet.print_title_rows = f"1:{header_row}"
    worksheet.sheet_properties.pageSetUpPr.autoPageBreaks = False


def _occurrence_map(event: EventDetails) -> dict[int, OccurrenceView]:
    return {occurrence.id: occurrence for occurrence in event.occurrences}


def event_report_export(
    event: EventDetails,
    applications: list[Application],
    teams: list[Team],
    plans: list[EventPlanView],
    attendance: list[AttendanceExportRecord],
    feedback: list[FeedbackView],
) -> Response:
    workbook = Workbook()
    summary = workbook.active
    assert summary is not None
    summary.title = "Сводка"
    summary.sheet_view.showGridLines = False
    summary.sheet_properties.tabColor = "2B2740"
    summary["A2"] = event.title
    summary["A2"].font = Font(size=16, bold=True, color="211D2D")
    summary["A3"] = "Отчёт по мероприятию"
    summary["A3"].font = Font(size=10, italic=True, color="6B6577")
    summary["A5"] = "Показатель"
    summary["B5"] = "Значение"
    occurrence_by_id = _occurrence_map(event)
    registered_ids = {
        application.user_id
        for application in applications
        if application.status in ACTIVE_REGISTRATION_STATUSES
    }
    registered_ids.update(record.user_id for record in attendance if record.registration_kind)
    for team in teams:
        if team.status in ACTIVE_REGISTRATION_STATUSES:
            registered_ids.update(team.member_user_ids)
    confirmed_ids = {
        record.user_id for record in attendance if record.status == "confirmed"
    }
    summary_rows = [
        ("Статус", STATUS_LABELS.get(event.status, event.status)),
        ("Видимость", "Скрыто" if event.hidden_from_public else "Видно участникам"),
        ("Регистрация", "Открыта" if event.registration_open else "Закрыта"),
        ("Дат", len(event.occurrences)),
        ("Зарегистрировано", len(registered_ids)),
        ("Пришли", len(confirmed_ids)),
        ("Пришли без регистрации", len(confirmed_ids - registered_ids)),
        ("Заявок", len(applications)),
        ("Добавили в планы", len({plan.user_id for plan in plans})),
        ("Ответов обратной связи", len(feedback)),
        ("Баллы за участие", event.base_points),
        ("Лимит ручных баллов", event.bonus_points_limit),
    ]
    for summary_row in summary_rows:
        summary.append(summary_row)
    summary["D5"] = "Дата и время (МСК)"
    summary["E5"] = "Площадка"
    summary["F5"] = "Статус"
    for index, occurrence in enumerate(event.occurrences, start=6):
        summary.cell(index, 4, _excel_datetime(occurrence.starts_at))
        summary.cell(index, 4).number_format = "dd.mm.yyyy hh:mm"
        summary.cell(index, 5, _excel_text(occurrence.place_name))
        summary.cell(index, 6, STATUS_LABELS.get(occurrence.status, occurrence.status))
    for cell in summary[5]:
        cell.fill = SECTION_FILL
        cell.font = Font(bold=True, color="211D2D")
        cell.alignment = Alignment(horizontal="center", vertical="center")
    summary.column_dimensions["A"].width = 30
    summary.column_dimensions["B"].width = 28
    summary.column_dimensions["C"].width = 3
    summary.column_dimensions["D"].width = 23
    summary.column_dimensions["E"].width = 32
    summary.column_dimensions["F"].width = 18
    summary.sheet_properties.pageSetUpPr.fitToPage = True
    summary.page_setup.orientation = "landscape"
    summary.page_setup.paperSize = summary.PAPERSIZE_A4
    summary.page_setup.fitToWidth = 1
    summary.page_setup.fitToHeight = 1

    applications_by_user = {
        application.user_id: application for application in applications
    }
    plans_by_user: dict[int, list[EventPlanView]] = defaultdict(list)
    attendance_by_user: dict[int, list[AttendanceExportRecord]] = defaultdict(list)
    team_names_by_user: dict[int, list[str]] = defaultdict(list)
    for plan in plans:
        plans_by_user[plan.user_id].append(plan)
    for record in attendance:
        attendance_by_user[record.user_id].append(record)
    for team in teams:
        if team.status not in ACTIVE_REGISTRATION_STATUSES:
            continue
        for user_id in team.member_user_ids:
            team_names_by_user[user_id].append(team.name)
    participant_ids = (
        set(applications_by_user)
        | set(plans_by_user)
        | set(attendance_by_user)
        | set(team_names_by_user)
    )
    participants = workbook.create_sheet("Участники")
    participant_header = _style_title(
        participants, event.title, "Регистрация и посещение"
    )
    participants.append(
        [
            "Telegram ID",
            "ФИО",
            "Telegram",
            "Учебная группа",
            "Регистрация",
            "Статус заявки",
            "Команда",
            "Добавленные даты",
            "Посещённые даты",
            "Пришёл без регистрации",
        ]
    )
    for user_id in sorted(participant_ids):
        application = applications_by_user.get(user_id)
        user_plans = plans_by_user.get(user_id, [])
        user_attendance = attendance_by_user.get(user_id, [])
        sample_plan = user_plans[0] if user_plans else None
        sample_attendance = user_attendance[0] if user_attendance else None
        name = (
            _application_name(application)
            if application
            else sample_plan.display_name
            if sample_plan
            else sample_attendance.display_name
            if sample_attendance
            else ""
        )
        username = (
            _application_username(application)
            if application
            else f"@{sample_plan.username}"
            if sample_plan and sample_plan.username
            else f"@{sample_attendance.username}"
            if sample_attendance and sample_attendance.username
            else ""
        )
        group = (
            _application_group(application)
            if application
            else sample_plan.educational_group
            if sample_plan
            else sample_attendance.educational_group
            if sample_attendance
            else ""
        )
        registration_sources = []
        if application and application.status in ACTIVE_REGISTRATION_STATUSES:
            registration_sources.append("Заявка")
        if any(item.registration_kind == "course" for item in user_attendance):
            registration_sources.append("Запись на курс")
        if team_names_by_user[user_id]:
            registration_sources.append("Команда")
        confirmed = [item for item in user_attendance if item.status == "confirmed"]
        participants.append(
            [
                user_id,
                _excel_text(name),
                _excel_text(username),
                _excel_text(group),
                ", ".join(registration_sources) or "Нет",
                ("Отклонена самим участником" if application.declined_by_participant
                 else STATUS_LABELS.get(application.status, application.status))
                if application
                else "",
                _excel_text(", ".join(sorted(set(team_names_by_user[user_id])))),
                "\n".join(
                    sorted(
                        _excel_datetime(plan.starts_at).strftime("%d.%m.%Y %H:%M")
                        for plan in user_plans
                    )
                ),
                "\n".join(
                    sorted(
                        _excel_datetime(
                            occurrence_by_id[item.occurrence_id].starts_at
                        ).strftime("%d.%m.%Y %H:%M")
                        for item in confirmed
                        if item.occurrence_id in occurrence_by_id
                    )
                ),
                "Да" if confirmed and not registration_sources else "Нет",
            ]
        )
    _style_table(
        participants, participant_header, [16, 32, 22, 20, 22, 20, 24, 24, 24, 22]
    )

    application_sheet = workbook.create_sheet("Заявки")
    application_header = _style_title(
        application_sheet, event.title, "Заявки участников"
    )
    form_fields: list[tuple[str, str]] = []
    seen_fields: set[str] = set()
    for application in applications:
        for field in application.form_snapshot:
            if field.id not in seen_fields:
                seen_fields.add(field.id)
                form_fields.append((field.id, field.label))
    application_sheet.append(
        [
            "№ заявки",
            "ФИО",
            "Telegram",
            "Telegram ID",
            "Учебная группа",
            "Тип",
            "Статус",
            "Команда",
            "Комментарий",
            "Подана (МСК)",
            "Рассмотрена (МСК)",
            "Сообщение решения",
            *[label for _, label in form_fields],
        ]
    )
    for application in applications:
        application_sheet.append(
            [
                application.id,
                _excel_text(_application_name(application)),
                _excel_text(_application_username(application)),
                application.user_id,
                _excel_text(_application_group(application)),
                "Командная"
                if application.application_type == "team"
                else "Индивидуальная",
                ("Отклонена самим участником" if application.declined_by_participant
                 else STATUS_LABELS.get(application.status, application.status)),
                _excel_text(application.team_name),
                _excel_text(application.note),
                _excel_datetime(application.created_at),
                _excel_datetime(application.reviewed_at),
                _excel_text(application.review_message),
                *[
                    _excel_text(application.form_answers.get(field_id, ""))
                    for field_id, _ in form_fields
                ],
            ]
        )
    _style_table(
        application_sheet,
        application_header,
        [14, 32, 22, 16, 20, 17, 20, 24, 32, 22, 22, 32] + [28] * len(form_fields),
    )
    for row in range(application_header + 1, application_sheet.max_row + 1):
        application_sheet.cell(row, 10).number_format = "dd.mm.yyyy hh:mm:ss"
        application_sheet.cell(row, 11).number_format = "dd.mm.yyyy hh:mm:ss"

    attendance_sheet = workbook.create_sheet("Посещения")
    attendance_header = _style_title(
        attendance_sheet, event.title, "Регистрации и отметки по датам"
    )
    attendance_sheet.append(
        [
            "ID отметки",
            "Дата мероприятия (МСК)",
            "Площадка",
            "Telegram ID",
            "ФИО",
            "Telegram",
            "Учебная группа",
            "Статус",
            "Источник",
            "Время чекина (МСК)",
            "Был зарегистрирован",
        ]
    )
    for record in attendance:
        record_occurrence = occurrence_by_id.get(record.occurrence_id)
        attendance_sheet.append(
            [
                record.id,
                _excel_datetime(record_occurrence.starts_at) if record_occurrence else None,
                _excel_text(record_occurrence.place_name if record_occurrence else ""),
                record.user_id,
                _excel_text(record.display_name),
                _excel_text(f"@{record.username}" if record.username else ""),
                _excel_text(record.educational_group),
                ATTENDANCE_LABELS.get(record.status, record.status),
                SOURCE_LABELS.get(record.source, record.source),
                _excel_datetime(record.checked_in_at),
                "Да" if record.registration_kind else "Нет",
            ]
        )
    _style_table(
        attendance_sheet,
        attendance_header,
        [14, 23, 30, 16, 32, 22, 20, 19, 18, 23, 21],
    )
    for row in range(attendance_header + 1, attendance_sheet.max_row + 1):
        attendance_sheet.cell(row, 2).number_format = "dd.mm.yyyy hh:mm"
        attendance_sheet.cell(row, 10).number_format = "dd.mm.yyyy hh:mm:ss"

    plan_sheet = workbook.create_sheet("Планы")
    plan_header = _style_title(plan_sheet, event.title, "Добавили мероприятие в планы")
    plan_sheet.append(
        [
            "Telegram ID",
            "ФИО",
            "Telegram",
            "Учебная группа",
            "Дата мероприятия (МСК)",
            "Добавлено в планы (МСК)",
        ]
    )
    for plan in plans:
        plan_sheet.append(
            [
                plan.user_id,
                _excel_text(plan.display_name),
                _excel_text(f"@{plan.username}" if plan.username else ""),
                _excel_text(plan.educational_group),
                _excel_datetime(plan.starts_at),
                _excel_datetime(plan.planned_at),
            ]
        )
    _style_table(plan_sheet, plan_header, [16, 32, 22, 20, 24, 24])
    for row in range(plan_header + 1, plan_sheet.max_row + 1):
        plan_sheet.cell(row, 5).number_format = "dd.mm.yyyy hh:mm:ss"
        plan_sheet.cell(row, 6).number_format = "dd.mm.yyyy hh:mm:ss"

    feedback_sheet = workbook.create_sheet("Отзывы")
    feedback_header = _style_title(
        feedback_sheet, event.title, "Ответы формы обратной связи"
    )
    feedback_sheet.append(
        [
            "№",
            "Telegram ID",
            "ФИО",
            "Telegram",
            "Тип",
            "Ответ",
            "Статус обработки",
            "Получено (МСК)",
            "Комментарий администратора",
        ]
    )
    for item in feedback:
        feedback_sheet.append(
            [
                item.id,
                item.user_id,
                _excel_text(item.user_name),
                _excel_text(f"@{item.username}" if item.username else ""),
                FEEDBACK_TYPE_LABELS.get(item.feedback_type, item.feedback_type),
                _excel_text(item.message),
                STATUS_LABELS.get(item.status, item.status),
                _excel_datetime(item.created_at),
                _excel_text(item.resolution_note),
            ]
        )
    _style_table(feedback_sheet, feedback_header, [10, 16, 32, 22, 20, 52, 22, 23, 42])
    for row in range(feedback_header + 1, feedback_sheet.max_row + 1):
        feedback_sheet.cell(row, 8).number_format = "dd.mm.yyyy hh:mm:ss"

    output = BytesIO()
    workbook.save(output)
    return Response(
        content=output.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f"attachment; filename=itam-event-{event.id}-report.xlsx",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )
