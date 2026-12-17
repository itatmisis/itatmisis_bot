from __future__ import annotations

import csv
import hashlib
from datetime import datetime
from io import StringIO
from typing import Iterable, Literal
from zoneinfo import ZoneInfo

from fastapi import HTTPException, Response
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from community.access import ResourceScope, has_permission
from community.models import AuthenticatedUser
from community.showcase import AdminMentor, AdminMentorshipRequest, ShowcaseRepository


MOSCOW = ZoneInfo("Europe/Moscow")
MentorshipExportKind = Literal["requests", "mentors"]
EXPORT_TTL_SECONDS = 300


class MentorshipExportRequest(BaseModel):
    kind: MentorshipExportKind


class PreparedMentorshipExport(BaseModel):
    url: str
    filename: str
    expires_in: int = EXPORT_TTL_SECONDS


def export_key(token: str) -> str:
    return "mentorship-export:" + hashlib.sha256(token.encode()).hexdigest()


STATUS_LABELS = {
    "submitted": "Новая",
    "matching": "Подбор",
    "contacted": "Контакт передан",
    "accepted": "В работе",
    "completed": "Завершена",
    "rejected": "Отклонена",
    "withdrawn": "Отозвана",
}


def _time(value: datetime | None) -> str:
    return value.astimezone(MOSCOW).strftime("%d.%m.%Y %H:%M:%S") if value else ""


def _cell(value: object) -> str:
    text = "" if value is None else str(value)
    # Spreadsheet applications must treat user-supplied text as data.
    if text.lstrip().startswith(("=", "+", "-", "@")) or text.startswith(("\t", "\r", "\n")):
        return "'" + text
    return text


def _csv(headers: list[str], rows: Iterable[list[object]], filename: str) -> Response:
    output = StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(headers)
    for row in rows:
        writer.writerow([_cell(value) for value in row])
    return Response(
        content=("\ufeff" + output.getvalue()).encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


def mentorship_requests_csv(items: list[AdminMentorshipRequest]) -> Response:
    headers = [
        "ID заявки", "ID участника", "Участник", "Telegram участника",
        "ID ментора", "Ментор", "Telegram ID ментора", "Telegram ментора",
        "Запрос", "Контекст", "Предпочтительный формат", "Статус", "Код статуса",
        "Заметка координатора", "Комментарий менеджера", "ID ответственного",
        "Создана (МСК)", "Изменена (МСК)", "История стадий полная", "Число записанных стадий",
    ]
    visits = max((len(item.stage_history) for item in items), default=0)
    for index in range(1, visits + 1):
        headers.extend([
            f"Стадия {index}", f"Код стадии {index}", f"Вход в стадию {index} (МСК)",
            f"Выход из стадии {index} (МСК)", f"Длительность стадии {index} (сек)",
        ])
    rows: list[list[object]] = []
    for item in items:
        row: list[object] = [
            item.id, item.user_id, item.user_name, item.user_username,
            item.mentor_id, item.mentor_name, item.mentor_telegram_user_id,
            item.mentor_telegram_username, item.goal, item.context, item.preferred_format,
            STATUS_LABELS[item.status], item.status, item.admin_note, item.manager_comment,
            item.handled_by, _time(item.created_at), _time(item.updated_at),
            "Да" if item.stage_history_complete else "Нет: ранние переходы неизвестны",
            len(item.stage_history),
        ]
        for stage in item.stage_history:
            duration = (
                (stage.exited_at - stage.entered_at).total_seconds()
                if stage.exited_at is not None else None
            )
            row.extend([
                STATUS_LABELS[stage.to_status], stage.to_status, _time(stage.entered_at),
                _time(stage.exited_at), duration,
            ])
        row.extend([None] * ((visits - len(item.stage_history)) * 5))
        rows.append(row)
    return _csv(headers, rows, "itam-mentorship-requests.csv")


def mentors_csv(items: list[AdminMentor]) -> Response:
    # Use the same ordering as both the public catalogue and the admin list.
    # Drafts and archived cards are included, with no public card number.
    public_number = 0
    rows: list[list[object]] = []
    for index, item in enumerate(items, 1):
        if item.status == "published":
            public_number += 1
        rows.append([
            index, public_number if item.status == "published" else None,
            item.sort_order, item.id, item.community_id, item.slug, item.display_name,
            item.headline, item.bio, item.work_experience, item.help_topics,
            item.audiences, "\n".join(item.specialties), "\n".join(item.formats),
            "\n".join(f"{link.label}: {link.url}" for link in item.links),
            item.availability_status, item.status, item.photo_url, item.source_url,
            item.telegram_user_id, item.telegram_user_name, item.telegram_username,
        ])
    return _csv([
        "Номер в общем списке", "Номер карточки в опубликованном списке", "Порядок сортировки",
        "ID ментора", "ID сообщества", "Slug", "Имя", "Краткое описание", "Биография",
        "Опыт работы", "Темы помощи", "Аудитория", "Специализации", "Форматы", "Ссылки",
        "Доступность", "Статус публикации", "Фото", "Исходная страница", "Telegram ID",
        "Имя в привязанном профиле", "Telegram",
    ], rows, "itam-mentors.csv")


def require_export_access(user: AuthenticatedUser, kind: MentorshipExportKind) -> None:
    scope = ResourceScope(community_id=1)
    if has_permission(user, "mentorship.manage", scope):
        return
    if kind == "mentors" and has_permission(user, "content.write", scope):
        return
    raise HTTPException(status_code=403, detail="Forbidden")


async def build_mentorship_export(
    kind: MentorshipExportKind, repository: ShowcaseRepository,
) -> Response:
    if kind == "mentors":
        mentors = await repository.list_admin_mentors_for_export(community_id=1)
        return await run_in_threadpool(mentors_csv, mentors)
    requests = await repository.list_requests()
    return await run_in_threadpool(mentorship_requests_csv, requests)
