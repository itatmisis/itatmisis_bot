from __future__ import annotations

import csv
from io import BytesIO, StringIO
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import Response
from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill

from community.events import EventDetails, EventPlanView


def event_plans_export(
    event: EventDetails,
    plans: list[EventPlanView],
    *,
    file_format: Literal["csv", "xlsx"],
    occurrence_id: int | None,
    query: str | None,
) -> Response:
    search = (query or "").strip().lower()
    selected = [
        plan for plan in plans
        if (occurrence_id is None or plan.occurrence_id == occurrence_id)
        and search in f"{plan.display_name} {plan.username or ''} {plan.educational_group or ''} {plan.user_id}".lower()
    ]
    headers = [
        "Мероприятие", "ФИО", "Telegram", "Telegram ID", "Учебная группа",
        "Дата мероприятия (МСК)", "Добавлено в планы (МСК)", "ID даты",
    ]
    moscow = ZoneInfo("Europe/Moscow")
    rows = [
        [event.title, plan.display_name, f"@{plan.username}" if plan.username else "",
         str(plan.user_id), plan.educational_group or "",
         plan.starts_at.astimezone(moscow).replace(tzinfo=None),
         plan.planned_at.astimezone(moscow).replace(tzinfo=None), plan.occurrence_id]
        for plan in selected
    ]
    if file_format == "csv":
        output = StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(headers)
        for row in rows:
            values = []
            for value in row:
                text = value.strftime("%d.%m.%Y %H:%M:%S") if hasattr(value, "strftime") else str(value)
                if text.lstrip().startswith(("=", "+", "-", "@")) or text.startswith(("\t", "\r", "\n")):
                    text = "'" + text
                values.append(text)
            writer.writerow(values)
        content = ("\ufeff" + output.getvalue()).encode("utf-8")
        media_type = "text/csv; charset=utf-8"
    else:
        workbook = Workbook()
        worksheet = workbook.active
        assert worksheet is not None
        worksheet.title = "Добавили в планы"
        worksheet.sheet_view.showGridLines = False
        worksheet.append(headers)
        for row in rows:
            worksheet.append([ILLEGAL_CHARACTERS_RE.sub("", value) if isinstance(value, str) else value for value in row])
            for cell in worksheet[worksheet.max_row]:
                # Preserve names, usernames and IDs as text, never executable formulas.
                if isinstance(cell.value, str):
                    cell.data_type = "s"
                cell.alignment = Alignment(vertical="top", wrap_text=True)
            for index in (6, 7):
                worksheet.cell(worksheet.max_row, index).number_format = "dd.mm.yyyy hh:mm:ss"
        for cell in worksheet[1]:
            cell.fill = PatternFill("solid", fgColor="2B2740")
            cell.font = Font(color="FFFFFF", bold=True)
            cell.alignment = Alignment(vertical="center", wrap_text=True)
        worksheet.row_dimensions[1].height = 34
        worksheet.freeze_panes = "A2"
        worksheet.auto_filter.ref = worksheet.dimensions
        for column, width in zip("ABCDEFGH", (32, 34, 24, 22, 20, 25, 25, 12)):
            worksheet.column_dimensions[column].width = width
        binary = BytesIO()
        workbook.save(binary)
        content = binary.getvalue()
        media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    return Response(content=content, media_type=media_type, headers={
        "Content-Disposition": f"attachment; filename=itam-event-{event.id}-plans.{file_format}",
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "no-store",
    })
