from __future__ import annotations

import csv
from datetime import datetime
from io import BytesIO, StringIO
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import Response
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from pydantic import BaseModel, Field

from community.analyst import AnalystCounts, ApplicationCount, TeamCount
from community.access import has_permission
from community.application_identity import (
    CANONICAL_APPLICATION_FIELDS,
    application_identity_answer,
    canonical_application_field as _canonical_application_field,
)
from community.participation import (
    Application,
    ApplicationReview,
    OrganizerTeamCreate,
    ParticipationError,
    ParticipationService,
    Team,
)
from community.notifications import CommunityNotificationService
from repositories.community.registration_confirmations import PostgresRegistrationConfirmations
from repositories.community.analyst import AnalystReadRepository
from web.analyst import analyst_projection, event_scope, get_analyst_reads
from web.dependencies import (
    CurrentUser,
    get_notification_service,
    get_participation_service,
    get_registration_confirmations,
)
from web.routes.admin_analytics import csv_cell


router = APIRouter(prefix="/api/v1/admin", tags=["admin-participation"])
MOSCOW_TIMEZONE = ZoneInfo("Europe/Moscow")


def _application_answer(
    application: Application,
    prefill: str,
    fallback: str | None,
) -> str:
    return application_identity_answer(
        application.form_answers, application.form_snapshot, prefill, fallback
    )


def _application_display_name(application: Application) -> str:
    return _application_answer(
        application,
        "full_name",
        application.user_display_name,
    )


def _application_telegram(application: Application) -> str:
    fallback = f"@{application.user_username}" if application.user_username else ""
    return _application_answer(application, "telegram", fallback)


def _application_educational_group(application: Application) -> str:
    return _application_answer(
        application,
        "educational_group",
        application.user_educational_group,
    )


def _application_fields(
    applications: list[Application],
) -> list[tuple[str, str]]:
    fields: list[tuple[str, str]] = []
    seen_field_ids: set[str] = set()
    for application in applications:
        for field in application.form_snapshot:
            if any(
                _canonical_application_field(field, prefill)
                for prefill in CANONICAL_APPLICATION_FIELDS
            ):
                continue
            if field.id not in seen_field_ids:
                seen_field_ids.add(field.id)
                fields.append((field.id, field.label))
    return fields


def _excel_text(value: object) -> str:
    text = "" if value is None else str(value)
    return f"'{text}" if text.startswith(("=", "+", "-", "@")) else text


def _excel_datetime(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.astimezone(MOSCOW_TIMEZONE).replace(tzinfo=None)


def _application_team_name(application: Application) -> str:
    if application.team_name:
        return application.team_name
    for field in application.form_snapshot:
        if field.type != "team_select":
            continue
        value = application.form_answers.get(field.id, "").strip()
        if value and value not in {"__no_team__", "__custom_team__"}:
            return value
    return ""


async def require_event_permission(
    event_id: int,
    user: CurrentUser,
    service: Annotated[ParticipationService, Depends(get_participation_service)],
) -> None:
    scope = await event_scope(event_id, service.repository)
    if not has_permission(user, "applications.manage", scope):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")


@router.get("/events/{event_id}/applications", response_model=list[Application] | AnalystCounts[ApplicationCount])
async def event_applications(
    event_id: int,
    user: CurrentUser,
    service: Annotated[ParticipationService, Depends(get_participation_service)],
    confirmations: Annotated[PostgresRegistrationConfirmations, Depends(get_registration_confirmations)],
    reads: AnalystReadRepository = Depends(get_analyst_reads),
) -> list[Application] | AnalystCounts[ApplicationCount]:
    scope = await event_scope(event_id, service.repository)
    if analyst_projection(user, scope, "applications.manage"):
        return await reads.applications(event_id)
    applications = await service.repository.list_event_applications(event_id=event_id)
    if not applications:
        return applications
    pending = await confirmations.awaiting_response_user_ids(event_id)
    for application in applications:
        application.awaiting_confirmation_response = application.status == "approved" and application.user_id in pending
    return applications


@router.get(
    "/events/{event_id}/applications.csv",
    response_class=Response,
)
async def event_applications_csv(
    event_id: int,
    user: CurrentUser,
    service: Annotated[ParticipationService, Depends(get_participation_service)],
) -> Response:
    await require_event_permission(event_id, user, service)
    applications = await service.repository.list_event_applications(event_id=event_id)

    fields = _application_fields(applications)

    output = StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(
        [
            "application_id",
            "name",
            "telegram_username",
            "telegram_user_id",
            "educational_group",
            "application_type",
            "status",
            "team_id",
            "team_name",
            "note",
            "submitted_at",
            "reviewed_at",
            "review_message",
            *[csv_cell(label) for _, label in fields],
        ]
    )
    for application in applications:
        writer.writerow(
            [
                application.id,
                csv_cell(_application_display_name(application)),
                csv_cell(_application_telegram(application)),
                application.user_id,
                csv_cell(_application_educational_group(application)),
                application.application_type,
                "declined_by_participant" if application.declined_by_participant else application.status,
                application.team_id or "",
                csv_cell(_application_team_name(application)),
                csv_cell(application.note),
                application.created_at.isoformat(),
                application.reviewed_at.isoformat() if application.reviewed_at else "",
                csv_cell(application.review_message),
                *[
                    csv_cell(application.form_answers.get(field_id, ""))
                    for field_id, _ in fields
                ],
            ]
        )
    return Response(
        content="\ufeff" + output.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": (
                f"attachment; filename=itam-event-{event_id}-applications.csv"
            ),
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get(
    "/events/{event_id}/applications.xlsx",
    response_class=Response,
)
async def event_applications_xlsx(
    event_id: int,
    user: CurrentUser,
    service: Annotated[ParticipationService, Depends(get_participation_service)],
) -> Response:
    await require_event_permission(event_id, user, service)
    applications = await service.repository.list_event_applications(event_id=event_id)
    return application_workbook_response(applications,event_id)


def application_workbook_response(
    applications: list[Application], event_id: int, *, registrations: bool = False
) -> Response:
    fields = _application_fields(applications)

    headers = [
        "№ заявки",
        "ФИО",
        "Telegram",
        "Telegram ID",
        "Учебная группа",
        "Тип заявки",
        "Статус",
        "ID команды",
        "Команда",
        "Комментарий",
        "Подана (МСК)",
        "Рассмотрена (МСК)",
        "Сообщение решения",
        *[label for _, label in fields],
    ]
    status_labels = {
        "submitted": "Новая",
        "approved": "Принята",
        "waitlisted": "В листе ожидания",
        "rejected": "Отклонена администратором",
        "withdrawn": "Отозвана",
    }
    type_labels = {"individual": "Индивидуальная", "team": "Командная"}

    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "Регистрации" if registrations else "Заявки"
    worksheet.sheet_view.showGridLines = False
    worksheet.append(headers)
    for application in applications:
        worksheet.append(
            [
                application.id,
                _excel_text(_application_display_name(application)),
                _excel_text(_application_telegram(application)),
                application.user_id,
                _excel_text(_application_educational_group(application)),
                type_labels.get(
                    application.application_type, application.application_type
                ),
                "Отклонена самим участником" if application.declined_by_participant
                else status_labels.get(application.status, application.status),
                application.team_id,
                _excel_text(_application_team_name(application)),
                _excel_text(application.note),
                _excel_datetime(application.created_at),
                _excel_datetime(application.reviewed_at),
                _excel_text(application.review_message),
                *[
                    _excel_text(application.form_answers.get(field_id, ""))
                    for field_id, _ in fields
                ],
            ]
        )

    header_fill = PatternFill("solid", fgColor="2B2740")
    for cell in worksheet[1]:
        cell.fill = header_fill
        cell.font = Font(color="FFFFFF", bold=True)
        cell.alignment = Alignment(vertical="center", wrap_text=True)
    worksheet.row_dimensions[1].height = 34
    worksheet.freeze_panes = "A2"
    worksheet.auto_filter.ref = worksheet.dimensions
    for row in worksheet.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(vertical="top", wrap_text=True)
    for column in (11, 12):
        for cell in worksheet.iter_cols(
            min_col=column,
            max_col=column,
            min_row=2,
        ):
            for item in cell:
                item.number_format = "dd.mm.yyyy hh:mm:ss"
    for column_cells in worksheet.columns:
        letter = column_cells[0].column_letter
        longest = max(len(str(cell.value or "")) for cell in column_cells)
        worksheet.column_dimensions[letter].width = min(max(longest + 2, 12), 48)

    output = BytesIO()
    workbook.save(output)
    suffix = "registrations" if registrations else "applications"
    return Response(
        content=output.getvalue(),
        media_type=(
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        ),
        headers={
            "Content-Disposition": (
                f"attachment; filename=itam-event-{event_id}-{suffix}.xlsx"
            ),
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
            "Referrer-Policy": "no-referrer",
            "Access-Control-Allow-Origin": "https://web.telegram.org",
        },
    )


@router.patch("/applications/{application_id}", response_model=Application)
async def review_application(
    application_id: int,
    payload: ApplicationReview,
    user: CurrentUser,
    service: Annotated[ParticipationService, Depends(get_participation_service)],
    notifications: Annotated[
        CommunityNotificationService, Depends(get_notification_service)
    ],
) -> Application:
    event_id = await service.repository.get_application_event_id(application_id)
    if event_id is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Application not found"
        )
    await require_event_permission(event_id, user, service)
    try:
        application = await service.review(application_id, payload, actor_id=user.id)
    except ParticipationError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(error)
        ) from error
    await notifications.sync_application_reminders(
        application.id, application.event_id, actor_id=user.id
    )
    await notifications.notify_application_status(
        application.id,
        application.event_id,
        application.status,
        actor_id=user.id,
        decision_message=application.review_message or None,
    )
    return application


class AddTeamMemberRequest(BaseModel):
    user_id: int = Field(gt=0)


class OrganizerTeamResponse(Team):
    application: Application


@router.get("/events/{event_id}/teams", response_model=list[Team] | AnalystCounts[TeamCount])
async def event_teams(
    event_id: int,
    user: CurrentUser,
    service: Annotated[ParticipationService, Depends(get_participation_service)],
    confirmations: Annotated[PostgresRegistrationConfirmations, Depends(get_registration_confirmations)],
    reads: AnalystReadRepository = Depends(get_analyst_reads),
) -> list[Team] | AnalystCounts[TeamCount]:
    scope = await event_scope(event_id, service.repository)
    if analyst_projection(user, scope, "applications.manage"):
        return await reads.teams(event_id)
    teams = await service.repository.list_event_teams(event_id=event_id)
    if not teams:
        return teams
    pending = await confirmations.awaiting_response_user_ids(event_id)
    for team in teams:
        if team.status == "approved":
            team.awaiting_confirmation_count = len(pending.intersection(team.member_user_ids))
    return teams


@router.post("/events/{event_id}/teams", response_model=OrganizerTeamResponse)
async def organizer_create_team(
    event_id: int,
    payload: OrganizerTeamCreate,
    user: CurrentUser,
    service: Annotated[ParticipationService, Depends(get_participation_service)],
    notifications: Annotated[
        CommunityNotificationService, Depends(get_notification_service)
    ],
) -> OrganizerTeamResponse:
    await require_event_permission(event_id, user, service)
    try:
        team, application = await service.organizer_create_team(
            event_id,
            payload,
            actor_id=user.id,
        )
    except ParticipationError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(error)
        ) from error
    if application.status == "approved":
        await notifications.schedule_event_reminders(event_id, actor_id=user.id)
    return OrganizerTeamResponse(**team.model_dump(), application=application)


@router.post("/teams/{team_id}/members", response_model=Team)
async def add_team_member(
    team_id: int,
    payload: AddTeamMemberRequest,
    user: CurrentUser,
    service: Annotated[ParticipationService, Depends(get_participation_service)],
    notifications: Annotated[
        CommunityNotificationService, Depends(get_notification_service)
    ],
) -> Team:
    event_id = await service.repository.get_team_event_id(team_id)
    if event_id is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Team not found"
        )
    await require_event_permission(event_id, user, service)
    team = await service.repository.add_team_member(
        team_id=team_id,
        user_id=payload.user_id,
        actor_id=user.id,
    )
    if team is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Team not found"
        )
    await notifications.schedule_event_reminders(event_id, actor_id=user.id)
    return team
