from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Literal
from uuid import UUID

import asyncpg
from fastapi import APIRouter, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.routing import APIRoute
from pydantic import ConfigDict, Field, SecretStr

from academic_credit.exports import ExportRequest, request_export
from academic_credit.files import MAX_FILE_BYTES, file_path, upload
from academic_credit.imports import (
    ImportCommit,
    commit as commit_import,
    preview as preview_import,
)
from academic_credit.login import create_login, poll_login
from academic_credit.password_login import (
    complete_password_setup, create_password_setup, password_login, password_setup_info,
)
from academic_credit.models import (
    Access,
    AchievementSave,
    CampaignSave,
    Catalog,
    ConditionCheck,
    CreditError,
    Gate,
    Input,
    Review,
    SubjectSave,
    TrialSubjectSave,
    VersionAction,
)
from academic_credit.service import rowdict
from academic_credit.acm import AcmCheckSave, AcmService
from web.dependencies import CurrentUser, CurrentToken
from web.rate_limit import increment, request_identity


class CreditRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def handle(request):
            try:
                response = await handler(request)
            except RequestValidationError:
                if "/login/password" not in request.url.path:
                    raise
                # Validation errors must never echo raw passwords or setup tokens.
                response = JSONResponse({"detail": "Проверьте данные для входа."}, status_code=422)
            except CreditError as error:
                response = JSONResponse({"detail": str(error)}, status_code=error.status)
            except asyncpg.UniqueViolationError:
                response = JSONResponse(
                    {
                        "detail": "Такая запись уже существует. Одно достижение можно использовать для одного предмета; повторные прибавки не суммируются."
                    },
                    status_code=409,
                )
            if "/login" in request.url.path or request.url.path.endswith("/password-setup"):
                response.headers["Cache-Control"] = "no-store"
            return response

        return handle


router = APIRouter(
    prefix="/api/v1/credit", tags=["academic-credit"], route_class=CreditRoute
)
log = logging.getLogger("uvicorn.error")


def svc(request):
    return request.app.state.credit_service


def root(request):
    return Path(request.app.state.settings.academic_credit_dir)


async def limited_body(request, limit):
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            raise CreditError("Файл слишком большой", 413)
        chunks.append(chunk)
    return b"".join(chunks)


@router.post("/login")
async def login(request: Request):
    # No authentication is possible yet; bound challenge creation per address.
    settings = request.app.state.settings
    trusted_proxies_fn = getattr(settings, "trusted_proxies", None)
    address = (
        request_identity(request, trusted_proxies_fn())
        if callable(trusted_proxies_fn)
        else (request.client.host if request.client else "unknown")
    )
    rate_key = "credit-login:" + address
    window_seconds = 300
    effective_limit = 20
    try:
        count = await increment(
            request.app.state.redis,
            rate_key,
            window_seconds,
        )
    except Exception as error:
        log.warning(
            "credit_login_rate_limit_unavailable error_type=%s",
            type(error).__name__,
        )
        workers = max(1, int(getattr(settings, "api_workers", 1)) * 2)
        effective_limit = max(1, effective_limit // workers)
        count = await request.app.state.local_rate_limiter.increment(
            rate_key,
            window_seconds,
        )
    if count > effective_limit:
        raise CreditError("Слишком много попыток. Попробуйте через пять минут.", 429)
    return await create_login(
        svc(request), settings.bot_name.lstrip("@")
    )


class Poll(Input):
    poll_token: str = Field(min_length=32, max_length=100)


@router.post("/login/poll")
async def login_poll(request: Request, payload: Poll):
    return await poll_login(svc(request), payload.poll_token)


async def password_limit(request: Request, subject: str):
    from community.auth import hash_session_token
    identity = request_identity(request, request.app.state.settings.trusted_proxies())
    # Redis shares limits between both API copies. Fail closed if it is unavailable.
    try:
        ip_count = await increment(request.app.state.redis, "credit-password:ip:" + identity, 900)
        subject_count = await increment(request.app.state.redis, "credit-password:subject:" + hash_session_token(subject), 900)
    except Exception:
        raise CreditError("Вход временно недоступен. Попробуйте через минуту.", 503) from None
    if ip_count > 40 or subject_count > 12:
        raise CreditError("Слишком много попыток входа. Попробуйте через 15 минут.", 429)


class PasswordLogin(Input):
    model_config = ConfigDict(str_strip_whitespace=False)
    login: str = Field(max_length=100)
    password: SecretStr


class PasswordSetupToken(Input):
    setup_token: str = Field(min_length=43, max_length=43, pattern=r"^[A-Za-z0-9_-]+$")


class PasswordSetup(PasswordSetupToken):
    model_config = ConfigDict(str_strip_whitespace=False)
    password: SecretStr


class PasswordSetupCreate(Input):
    login: str = Field(min_length=3, max_length=64)


@router.post("/login/password")
async def login_password(request: Request, payload: PasswordLogin):
    await password_limit(request, "login:" + payload.login.strip().removeprefix("@").lower())
    return await password_login(svc(request), payload.login, payload.password.get_secret_value())


@router.post("/login/password/setup-info")
async def login_password_setup_info(request: Request, payload: PasswordSetupToken):
    await password_limit(request, "setup-info:" + payload.setup_token)
    return await password_setup_info(svc(request), payload.setup_token)


@router.post("/login/password/setup")
async def login_password_setup(request: Request, payload: PasswordSetup):
    await password_limit(request, "setup:" + payload.setup_token)
    return await complete_password_setup(svc(request), payload.setup_token, payload.password.get_secret_value())


@router.post("/access/{user_id}/password-setup")
async def staff_password_setup(request: Request, user: CurrentUser, user_id: int, payload: PasswordSetupCreate):
    return await create_password_setup(svc(request), user, user_id, payload.login)


@router.get("/bootstrap")
async def bootstrap(request: Request, user: CurrentUser):
    return await svc(request).bootstrap(user)


def selection_service(request):
    from academic_credit.selection import SelectionService
    return SelectionService(svc(request))


@router.get("/selection-summary")
async def selection_summary(request: Request, user: CurrentUser):
    return await selection_service(request).summary(user)


@router.get("/campaigns/{campaign_id}/acm")
async def acm_entries(request: Request, user: CurrentUser, campaign_id: int):
    return await AcmService(svc(request)).entries(user, campaign_id)


@router.post("/campaigns/{campaign_id}/acm/{student_id}")
async def acm_check(request: Request, user: CurrentUser, campaign_id: int, student_id: UUID, payload: AcmCheckSave):
    return await AcmService(svc(request)).save(user, campaign_id, student_id, payload)


@router.get("/campaigns/{campaign_id}/selection-preview")
async def selection_preview(request: Request, user: CurrentUser, campaign_id: int):
    return await selection_service(request).readiness(user, campaign_id)


@router.post("/campaigns/{campaign_id}/selection-trial")
async def selection_trial(request: Request, user: CurrentUser, campaign_id: int):
    return await selection_service(request).start_trial(user, campaign_id)


@router.get("/selection/trial")
async def selection_trial_view(request: Request, user: CurrentUser):
    return await selection_service(request).trial_view(user)


@router.post("/selection/trial/subjects")
async def selection_trial_subject(request: Request, user: CurrentUser, payload: TrialSubjectSave):
    return await selection_service(request).save_trial_subject(user, payload)


@router.post("/logout")
async def logout(request: Request, user: CurrentUser, token: CurrentToken):
    await request.app.state.auth_service.revoke(token)
    return {"ok": True}


@router.get("/records")
async def records(
    request: Request,
    user: CurrentUser,
    staff: bool = False,
    campaign_id: int | None = None,
    student_id: UUID | None = None,
    kind: Literal["achievement", "subject"] | None = None,
):
    return await svc(request).list_records(
        user, staff=staff, campaign_id=campaign_id, student_id=student_id, kind=kind
    )


@router.get("/records/{record_id}")
async def details(
    request: Request,
    user: CurrentUser,
    record_id: UUID,
    staff: bool = False,
    version: int | None = None,
):
    return await svc(request).details(user, record_id, staff=staff, version=version)


@router.post("/achievements")
async def achievement(request: Request, user: CurrentUser, payload: AchievementSave):
    return await svc(request).save_achievement(user, payload)


@router.post("/subjects")
async def subject(
    request: Request, user: CurrentUser, payload: SubjectSave, imported: bool = False
):
    return await svc(request).save_subject(user, payload, imported=imported)


@router.post("/records/{record_id}/review")
async def review(request: Request, user: CurrentUser, record_id: UUID, payload: Review):
    return await svc(request).review(user, record_id, payload)


@router.post("/records/{record_id}/check")
async def check(
    request: Request, user: CurrentUser, record_id: UUID, payload: ConditionCheck
):
    return await svc(request).check(user, record_id, payload)


@router.post("/records/{record_id}/preliminary")
async def preliminary(
    request: Request, user: CurrentUser, record_id: UUID, payload: VersionAction
):
    await svc(request).preliminary(user, record_id, payload.version)
    return {"ok": True}


class Reopen(VersionAction):
    reason: str = Field(min_length=3, max_length=5000)


@router.post("/records/{record_id}/reopen")
async def reopen(request: Request, user: CurrentUser, record_id: UUID, payload: Reopen):
    await svc(request).reopen(user, record_id, payload.version, payload.reason)
    return {"ok": True}


@router.post("/records/{record_id}/files")
async def material(
    request: Request, user: CurrentUser, record_id: UUID, category: str, filename: str
):
    content = await limited_body(request, MAX_FILE_BYTES)
    return await upload(
        svc(request), user, record_id, content, filename, category, root(request)
    )


@router.get("/files/{file_id}")
async def download_material(request: Request, user: CurrentUser, file_id: UUID):
    service = svc(request)
    file = rowdict(
        await service.pool.fetchrow("SELECT * FROM ac_files WHERE id=$1", file_id)
    )
    record = await service.record(file["record_id"])
    await service.authorize(user, record, download=True)
    if record["user_id"] != user.id and not await service.pool.fetchval(
        """SELECT 1 FROM ac_versions v WHERE record_id=$1 AND data->'file_ids' ? $2
        AND EXISTS(SELECT 1 FROM ac_reviews r WHERE r.record_id=v.record_id AND r.version=v.version)""",
        record["id"],
        str(file_id),
    ):
        raise CreditError("Файл не был отправлен на рассмотрение", 404)
    path = file_path(root(request), file)
    if not path.is_file():
        raise CreditError("Материал временно недоступен. Сообщите администратору.", 404)
    return FileResponse(
        path,
        media_type=file["content_type"],
        filename=file["name"],
        content_disposition_type="inline",
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/catalog/{kind}")
async def catalog(
    request: Request,
    user: CurrentUser,
    kind: Literal["competition", "course"],
    campaign_id: int,
):
    return await svc(request).list_catalog(user, campaign_id, kind)


@router.get("/catalog/{kind}/similar")
async def catalog_similar(
    request: Request,
    user: CurrentUser,
    kind: Literal["competition", "course"],
    campaign_id: int,
    name: str = "",
    teacher: str = "",
    limit: int = 5,
):
    return await svc(request).find_similar_catalog(
        user, campaign_id, kind, name=name, teacher=teacher, limit=limit
    )


@router.post("/catalog/{kind}")
async def catalog_save(
    request: Request,
    user: CurrentUser,
    kind: Literal["competition", "course"],
    payload: Catalog,
    campaign_id: int,
    catalog_id: UUID | None = None,
    verified: bool = False,
):
    return await svc(request).save_catalog(
        user, campaign_id, kind, payload, catalog_id, verified
    )


class MergeCatalog(Input):
    target_id: UUID


@router.post("/catalog/{kind}/{catalog_id}/merge")
async def catalog_merge(
    request: Request,
    user: CurrentUser,
    kind: Literal["competition", "course"],
    catalog_id: UUID,
    campaign_id: int,
    payload: MergeCatalog,
):
    return await svc(request).merge_catalog(
        user, campaign_id, kind, catalog_id, payload.target_id
    )


@router.post("/campaigns")
async def campaign_save(
    request: Request,
    user: CurrentUser,
    payload: CampaignSave,
    campaign_id: int | None = None,
):
    return await svc(request).save_campaign(user, payload, campaign_id)


@router.post("/campaigns/{campaign_id}/gate")
async def gate(request: Request, user: CurrentUser, campaign_id: int, payload: Gate):
    return await svc(request).gate(user, campaign_id, payload)


@router.get("/access")
async def access_list(request: Request, user: CurrentUser):
    service = svc(request)
    await service.require_staff(user, admin=True)
    return [
        dict(r)
        for r in await service.pool.fetch(
            """SELECT a.*,COALESCE(NULLIF(p.fio,''),u.first_name) AS name,u.username
        FROM ac_access a JOIN telegram_users u ON u.id=a.user_id LEFT JOIN profiles p ON p.user_id=u.id ORDER BY name"""
        )
    ]


@router.get("/staff-users")
async def staff_users(
    request: Request,
    user: CurrentUser,
    query: str = Query(default="", max_length=128),
    user_id: int | None = Query(default=None, gt=0),
):
    return await svc(request).staff_users(user, query, user_id)


@router.post("/access")
async def access_save(request: Request, user: CurrentUser, payload: Access):
    await svc(request).save_access(user, payload)
    return {"ok": True}


@router.get("/students")
async def students(request: Request, user: CurrentUser, query: str = ""):
    return await svc(request).students(user, query[:200])


class StudentUpdate(Input):
    user_id: int | None = Field(default=None, gt=0)
    educational_group: str = Field(min_length=2, max_length=100)
    department: str = Field(default="", max_length=200)


@router.post("/students/{student_id}")
async def student_update(
    request: Request, user: CurrentUser, student_id: UUID, payload: StudentUpdate
):
    await svc(request).update_student(user, student_id, payload.model_dump())
    return {"ok": True}


class MergeStudent(Input):
    target_id: UUID


@router.post("/students/{student_id}/merge")
async def student_merge(
    request: Request, user: CurrentUser, student_id: UUID, payload: MergeStudent
):
    await svc(request).merge_student(user, student_id, payload.target_id)
    return {"ok": True}


@router.post("/imports/preview")
async def import_preview(request: Request, user: CurrentUser, filename: str):
    await svc(request).require_staff(user, admin=True)
    return await preview_import(
        svc(request), user, await limited_body(request, 10 * 1024 * 1024), filename
    )


@router.post("/imports")
async def import_commit(request: Request, user: CurrentUser, payload: ImportCommit):
    return await commit_import(svc(request), user, payload)


@router.get("/imports/source/{sha256}")
async def import_source(request: Request, user: CurrentUser, sha256: str):
    from urllib.parse import quote

    service = svc(request)
    await service.require_staff(user, admin=True)
    source = await service.pool.fetchrow(
        "SELECT filename,content FROM ac_import_sources WHERE sha256=$1", sha256
    )
    if not source:
        raise CreditError("Исходный список не найден", 404)
    return Response(
        bytes(source["content"]),
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": "attachment; filename*=UTF-8''"
            + quote(source["filename"]),
            "Cache-Control": "private, no-store",
        },
    )


@router.post("/exports")
async def export(request: Request, user: CurrentUser, payload: ExportRequest):
    return await request_export(svc(request), user, payload)


@router.get("/exports")
async def exports(request: Request, user: CurrentUser, campaign_id: int):
    service = svc(request)
    access = await service.require_staff(user)
    return [
        dict(r)
        for r in await service.pool.fetch(
            """SELECT id,format,state,error,created_at,actor_id,
        jsonb_array_length(snapshot->'records') AS count FROM ac_exports WHERE campaign_id=$1
        AND ($2::boolean OR actor_id=$3) ORDER BY created_at DESC LIMIT 100""",
            campaign_id,
            access["role"] == "administrator",
            user.id,
        )
    ]


async def authorize_export(service, user, export_id):
    access = await service.require_staff(user)
    job = rowdict(
        await service.pool.fetchrow("SELECT * FROM ac_exports WHERE id=$1", export_id)
    )
    if job["actor_id"] != user.id and access["role"] != "administrator":
        raise CreditError("Выгрузка не найдена", 404)
    if job["format"] == "docx" and access["role"] != "administrator":
        raise CreditError("Нет доступа к распоряжению", 403)
    record_ids = list(
        dict.fromkeys(
            UUID(str(frozen["id"])) for frozen in job["snapshot"]["records"]
        )
    )
    if record_ids:
        rows = await service.pool.fetch(
            """SELECT r.id, r.student_id, r.status, s.user_id, s.name,
                      s.educational_group, s.department
            FROM ac_records r
            JOIN ac_students s ON s.id = r.student_id
            WHERE r.id = ANY($1::uuid[])""",
            record_ids,
        )
        records_by_id = {str(row["id"]): dict(row) for row in rows}
        download = job["format"] == "zip"
        for record_id in record_ids:
            record = records_by_id.get(str(record_id))
            if record is None:
                raise CreditError("Запись не найдена", 404)
            if not service.in_scope(access, record) or record["status"] == "draft":
                raise CreditError("Запись не найдена", 404)
            if (
                access["role"] == "reader"
                and not access.get("all_submissions", False)
                and record["status"] not in ("approved", "finalized")
            ):
                raise CreditError("Запись не найдена", 404)
            if download and access["role"] == "reader" and not access["can_download"]:
                raise CreditError("Нет доступа к материалам", 403)
    return job


@router.get("/exports/{export_id}/download")
async def export_download(request: Request, user: CurrentUser, export_id: UUID):
    job = await authorize_export(svc(request), user, export_id)
    path = root(request) / "exports" / f"{job['id']}.{job['format']}"
    if job["state"] != "ready" or not path.is_file():
        raise CreditError("Выгрузка ещё не готова")
    return FileResponse(
        path,
        filename=f"itam-{job['campaign_id']}-{job['id']}.{job['format']}",
        headers={"Cache-Control": "private, no-store"},
    )


@router.post("/exports/{export_id}/retry")
async def export_retry(request: Request, user: CurrentUser, export_id: UUID):
    job = await authorize_export(svc(request), user, export_id)
    await svc(request).pool.execute(
        "UPDATE ac_exports SET state='pending',error='' WHERE id=$1 AND state='failed'",
        job["id"],
    )
    return {"ok": True}


@router.get("/notifications")
async def notifications(request: Request, user: CurrentUser):
    service = svc(request)
    await service.require_staff(user, admin=True)
    return [
        dict(r)
        for r in await service.pool.fetch(
            """SELECT id,user_id,record_id,state,attempts,last_error,created_at
        FROM ac_outbox WHERE state IN ('failed','pending','sending') ORDER BY id DESC LIMIT 200"""
        )
    ]


@router.post("/notifications/{notification_id}/retry")
async def notification_retry(request: Request, user: CurrentUser, notification_id: int):
    service = svc(request)
    await service.require_staff(user, admin=True)
    await service.pool.execute(
        "UPDATE ac_outbox SET state='pending',attempts=0,available_at=now() WHERE id=$1 AND state='failed'",
        notification_id,
    )
    return {"ok": True}
