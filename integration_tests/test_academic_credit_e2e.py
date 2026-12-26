from __future__ import annotations

import hashlib
import hmac
import io
import json
import os
import secrets
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock
from urllib.parse import urlencode
from uuid import uuid4
from zipfile import ZipFile
from zoneinfo import ZoneInfo

from docx import Document
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from PIL import Image

from academic_credit.worker import CreditWorker
from bot.settings import Settings
from web.app import create_app


BOT_TOKEN = "123456:INTEGRATION_TOKEN"
MOSCOW_TZ = ZoneInfo("Europe/Moscow")

AC_TRUNCATE_SQL = """
TRUNCATE TABLE
    ac_password_accounts,
    ac_acm_checks,
    ac_ai_recommendations,
    ac_selection_trials,
    ac_import_sources,
    ac_logins,
    ac_exports,
    ac_outbox,
    ac_audit,
    ac_files,
    ac_checks,
    ac_reviews,
    ac_versions,
    ac_records,
    ac_catalog,
    ac_students,
    ac_campaigns,
    ac_access
RESTART IDENTITY CASCADE
"""


def telegram_init_data(
    user_id: int,
    *,
    first_name: str = "Credit Test",
    username: str | None = None,
) -> str:
    values = {
        "auth_date": str(int(datetime.now(UTC).timestamp())),
        "query_id": "credit-integration",
        "user": json.dumps(
            {
                "id": user_id,
                "first_name": first_name,
                "username": username or f"credit_{user_id}",
            },
            separators=(",", ":"),
        ),
    }
    check_string = "\n".join(f"{key}={value}" for key, value in sorted(values.items()))
    secret = hmac.new(b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
    values["hash"] = hmac.new(secret, check_string.encode(), hashlib.sha256).hexdigest()
    return urlencode(values)


def make_png_bytes(color: tuple[int, int, int] = (32, 96, 180)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (24, 24), color).save(buffer, format="PNG")
    return buffer.getvalue()


@unittest.skipUnless(
    os.getenv("ITAM_WEB_TEST") == "1",
    "web integration dependencies are not explicitly enabled",
)
class AcademicCreditE2EIntegrationTests(unittest.TestCase):
    def _build_settings(self, *, owner_id: int, credit_dir: str) -> Settings:
        return Settings(
            _env_file=None,
            bot_token=BOT_TOKEN,
            bot_name="itam_test_bot",
            postgres_host=os.environ["POSTGRES_HOST"],
            postgres_port=int(os.environ["POSTGRES_PORT"]),
            postgres_db=os.environ["POSTGRES_DB"],
            postgres_user=os.environ["POSTGRES_USER"],
            postgres_password=os.environ["POSTGRES_PASSWORD"],
            redis_host=os.environ["REDIS_HOST"],
            redis_port=int(os.environ["REDIS_PORT"]),
            secret="integration-web-secret-32-bytes-long",
            community_owner_ids=str(owner_id),
            mini_app_url="https://community.example/app/",
            academic_credit_dir=credit_dir,
        )

    def _login(
        self,
        client: TestClient,
        user_id: int,
        *,
        first_name: str = "Credit Test",
    ) -> dict[str, str]:
        response = client.post(
            "/api/v1/auth/telegram",
            json={
                "init_data": telegram_init_data(user_id, first_name=first_name),
                "personal_data_consent": True,
            },
        )
        self.assertEqual(response.status_code, 200, response.text)
        return {"Authorization": f"Bearer {response.json()['token']}"}

    def test_staff_password_is_one_time_scoped_and_revocable(self) -> None:
        uid = 1_540_000_000 + secrets.randbelow(10_000_000)
        root = "/api/v1/credit"
        login = f"credit_{uid}"
        password = secrets.token_urlsafe(24)
        with tempfile.TemporaryDirectory() as tmpdir:
            app = create_app(settings=self._build_settings(owner_id=uid, credit_dir=tmpdir))
            with TestClient(app) as client:
                assert client.portal is not None
                call, pool = client.portal.call, app.state.pool
                owner, outsider = self._login(client, uid), self._login(client, uid + 1)
                setup_url = f"{root}/access/{uid}/password-setup"
                auth_url = root + "/login/password"

                def issue_password(value):
                    grant = client.post(setup_url, headers=owner, json={"login": login})
                    self.assertEqual(grant.status_code, 200)
                    link = {"setup_token": grant.json()["setup_token"]}
                    info = client.post(auth_url + "/setup-info", json=link)
                    self.assertEqual(info.json()["login"], login)
                    payload = {**link, "password": value}
                    result = client.post(auth_url + "/setup", json=payload)
                    self.assertEqual(result.status_code, 200)
                    self.assertEqual(result.headers["cache-control"], "no-store")
                    self.assertEqual(client.post(auth_url + "/setup", json=payload).status_code, 410)
                    return {"Authorization": "Bearer " + result.json()["token"]}

                try:
                    self.assertEqual(client.post(setup_url, headers=outsider, json={"login": login}).status_code, 403)
                    invalid = client.post(auth_url + "/setup", json={"setup_token": password, "password": 0})
                    self.assertEqual(invalid.status_code, 422)
                    self.assertNotIn(password, invalid.text)
                    first = issue_password(password)
                    self.assertEqual(client.get(root + "/bootstrap", headers=first).status_code, 200)
                    self.assertEqual(client.get("/api/v1/admin/analytics/usage", headers=first).status_code, 403)
                    credentials = {"login": login, "password": password}
                    response = client.post(auth_url, json=credentials)
                    self.assertEqual(response.status_code, 200)
                    session = {"Authorization": "Bearer " + response.json()["token"]}
                    self.assertEqual(client.get(root + "/bootstrap", headers=session).status_code, 200)
                    issue_password(secrets.token_urlsafe(24))
                    self.assertEqual(client.post(auth_url, json=credentials).status_code, 401)
                    for old in (first, session):
                        self.assertEqual(client.get(root + "/bootstrap", headers=old).status_code, 401)
                    self.assertEqual(client.get(root + "/bootstrap", headers=owner).status_code, 200)
                finally:
                    call(pool.execute, AC_TRUNCATE_SQL)
                    call(pool.execute, "DELETE FROM personal_data_consents WHERE user_id=ANY($1::bigint[])", [uid, uid + 1])
                    call(pool.execute, "DELETE FROM telegram_users WHERE id=ANY($1::bigint[])", [uid, uid + 1])

    def test_full_academic_credit_lifecycle_exports_and_scope_isolation(self) -> None:
        base_id = 1_300_000_000 + secrets.randbelow(50_000_000)
        owner_id = base_id
        reviewer_id = base_id + 1
        reader_id = base_id + 2
        student_id = base_id + 3
        other_student_id = base_id + 4
        outsider_id = base_id + 5
        created_users = [
            owner_id,
            reviewer_id,
            reader_id,
            student_id,
            other_student_id,
            outsider_id,
        ]

        today = datetime.now(MOSCOW_TZ).date()
        starts_on = (today - timedelta(days=30)).isoformat()
        ends_on = (today + timedelta(days=30)).isoformat()
        won_on = (today - timedelta(days=2)).isoformat()
        png_bytes = make_png_bytes((20, 120, 210))
        other_png_bytes = make_png_bytes((180, 50, 60))

        with tempfile.TemporaryDirectory(prefix="itam_ac_e2e_") as tmpdir:
            settings = self._build_settings(owner_id=owner_id, credit_dir=tmpdir)
            app = create_app(settings=settings)
            with TestClient(app) as client:
                assert client.portal is not None

                async def cleanup() -> None:
                    await app.state.pool.execute(AC_TRUNCATE_SQL)
                    await app.state.pool.execute(
                        "DELETE FROM personal_data_consents WHERE user_id = ANY($1::bigint[])",
                        created_users,
                    )
                    await app.state.pool.execute(
                        "DELETE FROM telegram_users WHERE id = ANY($1::bigint[])",
                        created_users,
                    )

                try:
                    owner = self._login(client, owner_id, first_name="Owner")
                    reviewer = self._login(client, reviewer_id, first_name="Reviewer")
                    reader = self._login(client, reader_id, first_name="Reader")
                    student = self._login(client, student_id, first_name="Иван")
                    other_student = self._login(
                        client, other_student_id, first_name="Пётр"
                    )
                    outsider = self._login(client, outsider_id, first_name="Outsider")

                    # Non-admin cannot grant access or create campaigns.
                    self.assertEqual(
                        client.post(
                            "/api/v1/credit/access",
                            headers=outsider,
                            json={"user_id": reviewer_id, "role": "reviewer"},
                        ).status_code,
                        403,
                    )
                    self.assertEqual(
                        client.get("/api/v1/credit/access", headers=outsider).status_code,
                        403,
                    )

                    # Owner grants group-scoped reviewer and restricted reader roles.
                    grant_reviewer = client.post(
                        "/api/v1/credit/access",
                        headers=owner,
                        json={
                            "user_id": reviewer_id,
                            "role": "reviewer",
                            "all_students": False,
                            "groups": ["ББИ-26-6-2"],
                            "can_download": True,
                        },
                    )
                    self.assertEqual(grant_reviewer.status_code, 200, grant_reviewer.text)
                    grant_reader = client.post(
                        "/api/v1/credit/access",
                        headers=owner,
                        json={
                            "user_id": reader_id,
                            "role": "reader",
                            "all_students": False,
                            "groups": ["ББИ-26-6-2"],
                            "can_download": False,
                            "all_submissions": False,
                        },
                    )
                    self.assertEqual(grant_reader.status_code, 200, grant_reader.text)
                    access_list = client.get("/api/v1/credit/access", headers=owner)
                    self.assertEqual(access_list.status_code, 200, access_list.text)
                    self.assertEqual(
                        {row["user_id"]: row["role"] for row in access_list.json()},
                        {reviewer_id: "reviewer", reader_id: "reader"},
                    )

                    # Owner creates an active campaign with order metadata.
                    campaign_resp = client.post(
                        "/api/v1/credit/campaigns",
                        headers=owner,
                        json={
                            "version": 0,
                            "campaign": {
                                "title": "Осень 2026 E2E",
                                "starts_on": starts_on,
                                "ends_on": ends_on,
                                "accepting": True,
                                "rules": "Официальные правила перезачёта достижений за семестр.",
                                "members": [
                                    {
                                        "user_id": reviewer_id,
                                        "achievements": True,
                                        "subjects": True,
                                        "notify_uploads": True,
                                    }
                                ],
                                "artifact_required": True,
                                "order_date": "20.12.2026",
                                "order_number": "42-П",
                                "signatory": "С.В. Солодов",
                                "session_label": "зимней сессии 2026/2027",
                            },
                        },
                    )
                    self.assertEqual(campaign_resp.status_code, 200, campaign_resp.text)
                    campaign = campaign_resp.json()
                    campaign_id = campaign["id"]
                    self.assertEqual(campaign["version"], 1)
                    self.assertFalse(campaign["selection_open"])

                    # Student bootstrap hides commission members list.
                    student_boot = client.get("/api/v1/credit/bootstrap", headers=student)
                    self.assertEqual(student_boot.status_code, 200, student_boot.text)
                    self.assertIsNone(student_boot.json()["access"])
                    boot_campaign = next(
                        c for c in student_boot.json()["campaigns"] if c["id"] == campaign_id
                    )
                    self.assertNotIn("members", boot_campaign["config"])

                    # Catalog: verified competition & course by owner + website stripping for student.
                    competition_resp = client.post(
                        f"/api/v1/credit/catalog/competition?campaign_id={campaign_id}&verified=true",
                        headers=owner,
                        json={
                            "name": "ITAM Hackathon 2026",
                            "event_type": "hackathon",
                            "held_on": won_on,
                            "website": "https://itam.example.org/hackathon",
                        },
                    )
                    self.assertEqual(
                        competition_resp.status_code, 200, competition_resp.text
                    )
                    competition_id = competition_resp.json()["id"]
                    self.assertTrue(competition_resp.json()["verified"])

                    student_catalog = client.post(
                        f"/api/v1/credit/catalog/competition?campaign_id={campaign_id}",
                        headers=student,
                        json={
                            "name": "Student Proposed Cup",
                            "event_type": "hackathon",
                            "held_on": won_on,
                            "website": "https://phishing.example.org/login",
                        },
                    )
                    self.assertEqual(
                        student_catalog.status_code, 200, student_catalog.text
                    )
                    self.assertFalse(student_catalog.json()["verified"])
                    self.assertEqual(student_catalog.json()["data"]["website"], "")

                    course_resp = client.post(
                        f"/api/v1/credit/catalog/course?campaign_id={campaign_id}&verified=true",
                        headers=owner,
                        json={
                            "name": "Алгоритмы и структуры данных",
                            "teacher": "И.И. Иванов",
                            "benefit": "Отлично / зачтено",
                            "restricted": False,
                            "groups": ["ББИ-26-6-2"],
                        },
                    )
                    self.assertEqual(course_resp.status_code, 200, course_resp.text)
                    course_id = course_resp.json()["id"]
                    course_version = course_resp.json()["version"]

                    # Student saves achievement draft.
                    record_id = str(uuid4())
                    base_achievement = {
                        "achievement_type": "victory",
                        "name": "Иванов Иван Иванович",
                        "educational_group": "ББИ-26-6-2",
                        "email": "ivanov@edu.misis.ru",
                        "competition_id": competition_id,
                        "won_on": won_on,
                        "result": "1 место",
                        "description": "Разработали ML-сервис маршрутизации заявок",
                        "role": "Backend-разработчик",
                        "artifacts": ["https://github.com/itam/demo-repo"],
                        "accepted_rules_version": 1,
                    }
                    draft_resp = client.post(
                        "/api/v1/credit/achievements",
                        headers=student,
                        json={
                            "id": record_id,
                            "campaign_id": campaign_id,
                            "version": 0,
                            "submit": False,
                            "data": base_achievement,
                        },
                    )
                    self.assertEqual(draft_resp.status_code, 200, draft_resp.text)
                    self.assertEqual(draft_resp.json()["status"], "draft")
                    self.assertEqual(draft_resp.json()["version"], 1)

                    # Staff cannot see student drafts.
                    self.assertEqual(
                        client.get(
                            f"/api/v1/credit/records?staff=true&campaign_id={campaign_id}",
                            headers=reviewer,
                        ).json(),
                        [],
                    )
                    self.assertEqual(
                        client.get(
                            f"/api/v1/credit/records/{record_id}?staff=true",
                            headers=reviewer,
                        ).status_code,
                        404,
                    )

                    # File upload validation: bad category, empty, corrupted, wrong owner, then valid PNG + dedup.
                    self.assertEqual(
                        client.post(
                            f"/api/v1/credit/records/{record_id}/files?category=unknown&filename=a.png",
                            headers=student,
                            content=png_bytes,
                        ).status_code,
                        422,
                    )
                    self.assertEqual(
                        client.post(
                            f"/api/v1/credit/records/{record_id}/files?category=diploma&filename=empty.png",
                            headers=student,
                            content=b"",
                        ).status_code,
                        413,
                    )
                    self.assertEqual(
                        client.post(
                            f"/api/v1/credit/records/{record_id}/files?category=diploma&filename=corrupt.png",
                            headers=student,
                            content=b"definitely-not-a-valid-image-or-pdf",
                        ).status_code,
                        422,
                    )
                    self.assertEqual(
                        client.post(
                            f"/api/v1/credit/records/{record_id}/files?category=diploma&filename=diploma.png",
                            headers=outsider,
                            content=png_bytes,
                        ).status_code,
                        404,
                    )

                    upload_resp = client.post(
                        f"/api/v1/credit/records/{record_id}/files?category=diploma&filename=diploma.png",
                        headers=student,
                        content=png_bytes,
                    )
                    self.assertEqual(upload_resp.status_code, 200, upload_resp.text)
                    file_info = upload_resp.json()
                    file_id = file_info["id"]
                    self.assertEqual(file_info["content_type"], "image/png")
                    self.assertEqual(file_info["size_bytes"], len(png_bytes))

                    # Retrying the same file bytes deduplicates to the exact same file ID.
                    retry_upload = client.post(
                        f"/api/v1/credit/records/{record_id}/files?category=diploma&filename=diploma.png",
                        headers=student,
                        content=png_bytes,
                    )
                    self.assertEqual(retry_upload.status_code, 200, retry_upload.text)
                    self.assertEqual(retry_upload.json()["id"], file_id)

                    # Owner of draft can download their file; reviewer cannot before submission.
                    own_download = client.get(
                        f"/api/v1/credit/files/{file_id}", headers=student
                    )
                    self.assertEqual(own_download.status_code, 200)
                    self.assertEqual(own_download.content, png_bytes)
                    self.assertIn(
                        "no-store", own_download.headers["cache-control"]
                    )
                    self.assertEqual(
                        own_download.headers["x-content-type-options"], "nosniff"
                    )
                    self.assertEqual(
                        client.get(
                            f"/api/v1/credit/files/{file_id}", headers=reviewer
                        ).status_code,
                        404,
                    )

                    # Submitting without an attached evidence file is rejected.
                    missing_file_submit = client.post(
                        "/api/v1/credit/achievements",
                        headers=student,
                        json={
                            "id": record_id,
                            "campaign_id": campaign_id,
                            "version": 1,
                            "submit": True,
                            "data": base_achievement,
                        },
                    )
                    self.assertEqual(
                        missing_file_submit.status_code, 422, missing_file_submit.text
                    )

                    # Submit achievement with uploaded diploma.
                    submitted_data = {
                        **base_achievement,
                        "file_ids": [file_id],
                        "primary_file_id": file_id,
                    }
                    submit_resp = client.post(
                        "/api/v1/credit/achievements",
                        headers=student,
                        json={
                            "id": record_id,
                            "campaign_id": campaign_id,
                            "version": 1,
                            "submit": True,
                            "data": submitted_data,
                        },
                    )
                    self.assertEqual(submit_resp.status_code, 200, submit_resp.text)
                    self.assertEqual(submit_resp.json()["status"], "review")
                    self.assertEqual(submit_resp.json()["version"], 2)

                    # Out-of-scope student submits in another group (БПМ-25-1).
                    other_record_id = str(uuid4())
                    other_base = {
                        **base_achievement,
                        "name": "Петров Пётр Петрович",
                        "educational_group": "БПМ-25-1",
                        "email": "petrov@edu.misis.ru",
                    }
                    self.assertEqual(
                        client.post(
                            "/api/v1/credit/achievements",
                            headers=other_student,
                            json={
                                "id": other_record_id,
                                "campaign_id": campaign_id,
                                "version": 0,
                                "submit": False,
                                "data": other_base,
                            },
                        ).status_code,
                        200,
                    )
                    other_file = client.post(
                        f"/api/v1/credit/records/{other_record_id}/files?category=diploma&filename=other.png",
                        headers=other_student,
                        content=other_png_bytes,
                    )
                    self.assertEqual(other_file.status_code, 200, other_file.text)
                    other_file_id = other_file.json()["id"]
                    self.assertEqual(
                        client.post(
                            "/api/v1/credit/achievements",
                            headers=other_student,
                            json={
                                "id": other_record_id,
                                "campaign_id": campaign_id,
                                "version": 1,
                                "submit": True,
                                "data": {
                                    **other_base,
                                    "file_ids": [other_file_id],
                                    "primary_file_id": other_file_id,
                                },
                            },
                        ).status_code,
                        200,
                    )

                    # Scope isolation: reviewer (ББИ-26-6-2) only sees student's record, not БПМ-25-1.
                    reviewer_list = client.get(
                        f"/api/v1/credit/records?staff=true&campaign_id={campaign_id}",
                        headers=reviewer,
                    )
                    self.assertEqual(reviewer_list.status_code, 200, reviewer_list.text)
                    self.assertEqual(
                        [row["id"] for row in reviewer_list.json()], [record_id]
                    )
                    self.assertEqual(
                        client.get(
                            f"/api/v1/credit/records/{other_record_id}?staff=true",
                            headers=reviewer,
                        ).status_code,
                        404,
                    )
                    # Reader without all_submissions sees nothing while record is still in review.
                    self.assertEqual(
                        client.get(
                            f"/api/v1/credit/records?staff=true&campaign_id={campaign_id}",
                            headers=reader,
                        ).json(),
                        [],
                    )
                    # Reviewer can download submitted diploma file.
                    reviewer_dl = client.get(
                        f"/api/v1/credit/files/{file_id}", headers=reviewer
                    )
                    self.assertEqual(reviewer_dl.status_code, 200)
                    self.assertEqual(reviewer_dl.content, png_bytes)

                    # Verify outbox notifications were queued on submit.
                    async def check_outbox() -> list[tuple[str, str]]:
                        rows = await app.state.pool.fetch(
                            "SELECT target, event_key FROM ac_outbox WHERE record_id = $1::uuid",
                            record_id,
                        )
                        return [(row["target"], row["event_key"]) for row in rows]

                    outbox_entries = client.portal.call(check_outbox)
                    self.assertTrue(
                        any(target == "staff" for target, _ in outbox_entries)
                    )
                    self.assertTrue(
                        any(
                            target == "student" and key.startswith("receipt:")
                            for target, key in outbox_entries
                        )
                    )

                    # Reviewer requests revision -> student resubmits -> reviewer approves.
                    rev_resp = client.post(
                        f"/api/v1/credit/records/{record_id}/review",
                        headers=reviewer,
                        json={
                            "version": 2,
                            "decision": "revision",
                            "reason": "Нужно уточнить роль",
                            "changes": "Распишите личный вклад в архитектуру",
                        },
                    )
                    self.assertEqual(rev_resp.status_code, 200, rev_resp.text)
                    self.assertEqual(rev_resp.json()["status"], "revision")

                    resubmit_resp = client.post(
                        "/api/v1/credit/achievements",
                        headers=student,
                        json={
                            "id": record_id,
                            "campaign_id": campaign_id,
                            "version": 2,
                            "submit": True,
                            "data": {
                                **submitted_data,
                                "role": "Спроектировал API, очереди и ML-инференс",
                            },
                        },
                    )
                    self.assertEqual(resubmit_resp.status_code, 200, resubmit_resp.text)
                    self.assertEqual(resubmit_resp.json()["status"], "review")
                    self.assertEqual(resubmit_resp.json()["version"], 3)

                    approve_resp = client.post(
                        f"/api/v1/credit/records/{record_id}/review",
                        headers=reviewer,
                        json={"version": 3, "decision": "approve"},
                    )
                    self.assertEqual(approve_resp.status_code, 200, approve_resp.text)
                    self.assertEqual(approve_resp.json()["status"], "approved")

                    # Reader now sees approved record with redacted reviews/files/audit and cannot download files.
                    reader_list = client.get(
                        f"/api/v1/credit/records?staff=true&campaign_id={campaign_id}",
                        headers=reader,
                    )
                    self.assertEqual(
                        [row["id"] for row in reader_list.json()], [record_id]
                    )
                    reader_details = client.get(
                        f"/api/v1/credit/records/{record_id}?staff=true",
                        headers=reader,
                    )
                    self.assertEqual(
                        reader_details.status_code, 200, reader_details.text
                    )
                    self.assertEqual(reader_details.json()["reviews"], [])
                    self.assertEqual(reader_details.json()["files"], [])
                    self.assertEqual(reader_details.json()["audit"], [])
                    self.assertEqual(
                        client.get(
                            f"/api/v1/credit/files/{file_id}", headers=reader
                        ).status_code,
                        403,
                    )

                    # Selection: closed gate rejects subject submission.
                    subject_id = str(uuid4())
                    closed_subject = client.post(
                        "/api/v1/credit/subjects",
                        headers=student,
                        json={
                            "id": subject_id,
                            "parent_id": record_id,
                            "version": 0,
                            "course_id": course_id,
                            "course_version": course_version,
                            "accepted_rules_version": 1,
                            "accepted_conditions": True,
                        },
                    )
                    self.assertEqual(closed_subject.status_code, 409, closed_subject.text)

                    # Owner inspects selection readiness and opens gate.
                    preview = client.get(
                        f"/api/v1/credit/campaigns/{campaign_id}/selection-preview",
                        headers=owner,
                    )
                    self.assertEqual(preview.status_code, 200, preview.text)
                    self.assertEqual(preview.json()["recipients"], 1)
                    self.assertEqual(preview.json()["blockers"], [])

                    open_gate = client.post(
                        f"/api/v1/credit/campaigns/{campaign_id}/gate",
                        headers=owner,
                        json={"version": 1, "action": "open"},
                    )
                    self.assertEqual(open_gate.status_code, 200, open_gate.text)
                    self.assertTrue(open_gate.json()["selection_open"])

                    summary = client.get(
                        "/api/v1/credit/selection-summary", headers=student
                    )
                    self.assertEqual(summary.status_code, 200, summary.text)
                    self.assertEqual(summary.json()["available"], 1)

                    # Student submits subject choice; second choice for same achievement hits 409 unique constraint.
                    subject_resp = client.post(
                        "/api/v1/credit/subjects",
                        headers=student,
                        json={
                            "id": subject_id,
                            "parent_id": record_id,
                            "version": 0,
                            "course_id": course_id,
                            "course_version": course_version,
                            "accepted_rules_version": 1,
                            "accepted_conditions": True,
                        },
                    )
                    self.assertEqual(subject_resp.status_code, 200, subject_resp.text)
                    self.assertEqual(subject_resp.json()["kind"], "subject")
                    self.assertEqual(subject_resp.json()["status"], "review")

                    duplicate_subject = client.post(
                        "/api/v1/credit/subjects",
                        headers=student,
                        json={
                            "id": str(uuid4()),
                            "parent_id": record_id,
                            "version": 0,
                            "course_id": course_id,
                            "course_version": course_version,
                            "accepted_rules_version": 1,
                            "accepted_conditions": True,
                        },
                    )
                    self.assertEqual(
                        duplicate_subject.status_code, 409, duplicate_subject.text
                    )

                    # Reviewer approves subject.
                    approve_subject = client.post(
                        f"/api/v1/credit/records/{subject_id}/review",
                        headers=reviewer,
                        json={"version": 1, "decision": "approve"},
                    )
                    self.assertEqual(
                        approve_subject.status_code, 200, approve_subject.text
                    )
                    self.assertEqual(approve_subject.json()["status"], "approved")

                    # Export authorization checks.
                    self.assertEqual(
                        client.post(
                            "/api/v1/credit/exports",
                            headers=reader,
                            json={"campaign_id": campaign_id, "format": "zip"},
                        ).status_code,
                        403,
                    )
                    self.assertEqual(
                        client.post(
                            "/api/v1/credit/exports",
                            headers=reviewer,
                            json={"campaign_id": campaign_id, "format": "docx"},
                        ).status_code,
                        403,
                    )

                    # Request XLSX (reviewer), DOCX (owner -> finalizes subject), and ZIP (owner).
                    xlsx_req = client.post(
                        "/api/v1/credit/exports",
                        headers=reviewer,
                        json={"campaign_id": campaign_id, "format": "xlsx"},
                    )
                    self.assertEqual(xlsx_req.status_code, 200, xlsx_req.text)
                    xlsx_id = xlsx_req.json()["id"]
                    self.assertEqual(xlsx_req.json()["count"], 1)

                    docx_req = client.post(
                        "/api/v1/credit/exports",
                        headers=owner,
                        json={"campaign_id": campaign_id, "format": "docx"},
                    )
                    self.assertEqual(docx_req.status_code, 200, docx_req.text)
                    docx_id = docx_req.json()["id"]
                    self.assertEqual(docx_req.json()["count"], 1)

                    zip_req = client.post(
                        "/api/v1/credit/exports",
                        headers=owner,
                        json={"campaign_id": campaign_id, "format": "zip"},
                    )
                    self.assertEqual(zip_req.status_code, 200, zip_req.text)
                    zip_id = zip_req.json()["id"]

                    # Export cannot be downloaded before worker finishes building it.
                    self.assertEqual(
                        client.get(
                            f"/api/v1/credit/exports/{docx_id}/download",
                            headers=owner,
                        ).status_code,
                        409,
                    )

                    # Run CreditWorker.process_export() for all three queued exports.
                    async def build_all_exports() -> None:
                        worker = CreditWorker(
                            app.state.credit_service,
                            AsyncMock(),
                            Path(tmpdir),
                            settings.mini_app_url,
                        )
                        for _ in range(3):
                            await worker.process_export()

                    client.portal.call(build_all_exports)

                    # Export listing respects actor/admin isolation.
                    owner_exports = client.get(
                        f"/api/v1/credit/exports?campaign_id={campaign_id}",
                        headers=owner,
                    )
                    self.assertEqual(owner_exports.status_code, 200, owner_exports.text)
                    self.assertEqual(
                        {row["id"]: row["state"] for row in owner_exports.json()},
                        {xlsx_id: "ready", docx_id: "ready", zip_id: "ready"},
                    )
                    reviewer_exports = client.get(
                        f"/api/v1/credit/exports?campaign_id={campaign_id}",
                        headers=reviewer,
                    )
                    self.assertEqual(
                        [row["id"] for row in reviewer_exports.json()], [xlsx_id]
                    )
                    self.assertEqual(
                        client.get(
                            f"/api/v1/credit/exports/{docx_id}/download",
                            headers=reviewer,
                        ).status_code,
                        404,
                    )

                    # Download and inspect DOCX, XLSX, and ZIP payloads.
                    docx_dl = client.get(
                        f"/api/v1/credit/exports/{docx_id}/download", headers=owner
                    )
                    self.assertEqual(docx_dl.status_code, 200, docx_dl.text)
                    doc = Document(io.BytesIO(docx_dl.content))
                    table_text = "\n".join(
                        cell.text
                        for table in doc.tables
                        for row in table.rows
                        for cell in row.cells
                    )
                    self.assertIn("Иванов Иван Иванович", table_text)
                    self.assertIn("Алгоритмы и структуры данных", table_text)

                    xlsx_dl = client.get(
                        f"/api/v1/credit/exports/{xlsx_id}/download", headers=reviewer
                    )
                    self.assertEqual(xlsx_dl.status_code, 200, xlsx_dl.text)
                    book = load_workbook(io.BytesIO(xlsx_dl.content), data_only=True)
                    sheet = book["Достижения"]
                    sheet_rows = list(sheet.iter_rows(values_only=True))
                    self.assertEqual(len(sheet_rows), 2)
                    self.assertIn("Иванов Иван Иванович", sheet_rows[1])
                    self.assertIn("ITAM Hackathon 2026", sheet_rows[1])
                    book.close()

                    zip_dl = client.get(
                        f"/api/v1/credit/exports/{zip_id}/download", headers=owner
                    )
                    self.assertEqual(zip_dl.status_code, 200, zip_dl.text)
                    with ZipFile(io.BytesIO(zip_dl.content)) as archive:
                        names = archive.namelist()
                        self.assertIn("Реестр.xlsx", names)
                        self.assertTrue(
                            any(name.endswith("01_diploma.png") for name in names),
                            names,
                        )

                    # Finalized subject cannot be reopened.
                    reopen_finalized = client.post(
                        f"/api/v1/credit/records/{subject_id}/reopen",
                        headers=owner,
                        json={"version": 1, "reason": "Попытка переоткрыть приказ"},
                    )
                    self.assertEqual(
                        reopen_finalized.status_code, 409, reopen_finalized.text
                    )
                finally:
                    client.portal.call(cleanup)

    def test_restricted_course_requires_condition_check_before_finalization_and_appendix3_docx(
        self,
    ) -> None:
        self._check_restricted_course("victory")

    def test_acm_conditions_and_special_course_check_are_both_required(self) -> None:
        self._check_restricted_course("participation")

    def _check_restricted_course(self, achievement_type: str) -> None:
        base_id = 1_350_000_000 + secrets.randbelow(50_000_000)
        owner_id = base_id
        reviewer_id = base_id + 1
        student_id = base_id + 2
        created_users = [owner_id, reviewer_id, student_id]

        today = datetime.now(MOSCOW_TZ).date()
        starts_on = (today - timedelta(days=20)).isoformat()
        ends_on = (today + timedelta(days=20)).isoformat()
        won_on = (today - timedelta(days=1)).isoformat()
        png_bytes = make_png_bytes((60, 140, 90))

        with tempfile.TemporaryDirectory(prefix="itam_ac_restricted_") as tmpdir:
            settings = self._build_settings(owner_id=owner_id, credit_dir=tmpdir)
            app = create_app(settings=settings)
            with TestClient(app) as client:
                assert client.portal is not None

                async def cleanup() -> None:
                    await app.state.pool.execute(AC_TRUNCATE_SQL)
                    await app.state.pool.execute(
                        "DELETE FROM personal_data_consents WHERE user_id = ANY($1::bigint[])",
                        created_users,
                    )
                    await app.state.pool.execute(
                        "DELETE FROM telegram_users WHERE id = ANY($1::bigint[])",
                        created_users,
                    )

                try:
                    owner = self._login(client, owner_id, first_name="Owner")
                    reviewer = self._login(client, reviewer_id, first_name="Reviewer")
                    student = self._login(client, student_id, first_name="Мария")

                    self.assertEqual(
                        client.post(
                            "/api/v1/credit/access",
                            headers=owner,
                            json={
                                "user_id": reviewer_id,
                                "role": "reviewer",
                                "all_students": True,
                                "can_download": True,
                            },
                        ).status_code,
                        200,
                    )
                    campaign_id = client.post(
                        "/api/v1/credit/campaigns",
                        headers=owner,
                        json={
                            "version": 0,
                            "campaign": {
                                "title": "Спецусловия E2E",
                                "starts_on": starts_on,
                                "ends_on": ends_on,
                                "accepting": True,
                                "rules": "Правила перезачёта с проверкой специальных условий.",
                                "members": [
                                    {
                                        "user_id": reviewer_id,
                                        "achievements": True,
                                        "subjects": True,
                                    }
                                ],
                                "artifact_required": False,
                                "order_date": "21.12.2026",
                                "order_number": "43-П",
                                "signatory": "С.В. Солодов",
                                "session_label": "зимней сессии 2026/2027",
                            },
                        },
                    ).json()["id"]
                    competition_id = client.post(
                        f"/api/v1/credit/catalog/competition?campaign_id={campaign_id}&verified=true",
                        headers=owner,
                        json={
                            "name": "ICPC Subregional",
                            "event_type": "sport",
                            "held_on": won_on,
                        },
                    ).json()["id"]
                    restricted_course = client.post(
                        f"/api/v1/credit/catalog/course?campaign_id={campaign_id}&verified=true",
                        headers=owner,
                        json={
                            "name": "Математический анализ",
                            "teacher": "П.П. Петров",
                            "restricted": True,
                            "conditions": "Сдать контрольную №1 на 4+",
                            "benefit": "Зачтено с условием",
                            "groups": ["ББИ-26-6-2"],
                        },
                    ).json()

                    # Create, upload diploma, submit, and approve achievement.
                    record_id = str(uuid4())
                    base_data = {
                        "achievement_type": achievement_type,
                        "name": "Сидорова Мария Алексеевна",
                        "educational_group": "ББИ-26-6-2",
                        "competition_id": competition_id,
                        "won_on": won_on,
                        "result": "Диплом II степени",
                        "description": "Решили 8 задач на региональном туре",
                        "role": "Алгоритмы и графы",
                        "accepted_rules_version": 1,
                    }
                    self.assertEqual(
                        client.post(
                            "/api/v1/credit/achievements",
                            headers=student,
                            json={
                                "id": record_id,
                                "campaign_id": campaign_id,
                                "version": 0,
                                "submit": False,
                                "data": base_data,
                            },
                        ).status_code,
                        200,
                    )
                    file_id = client.post(
                        f"/api/v1/credit/records/{record_id}/files?category=diploma&filename=icpc.png",
                        headers=student,
                        content=png_bytes,
                    ).json()["id"]
                    self.assertEqual(
                        client.post(
                            "/api/v1/credit/achievements",
                            headers=student,
                            json={
                                "id": record_id,
                                "campaign_id": campaign_id,
                                "version": 1,
                                "submit": True,
                                "data": {
                                    **base_data,
                                    "file_ids": [file_id],
                                    "primary_file_id": file_id,
                                },
                            },
                        ).status_code,
                        200,
                    )
                    self.assertEqual(
                        client.post(
                            f"/api/v1/credit/records/{record_id}/review",
                            headers=reviewer,
                            json={"version": 2, "decision": "approve"},
                        ).json()["status"],
                        "approved",
                    )

                    # Open gate and submit restricted course.
                    self.assertEqual(
                        client.post(
                            f"/api/v1/credit/campaigns/{campaign_id}/gate",
                            headers=owner,
                            json={"version": 1, "action": "open"},
                        ).status_code,
                        200,
                    )
                    subject_id = str(uuid4())
                    self.assertEqual(
                        client.post(
                            "/api/v1/credit/subjects",
                            headers=student,
                            json={
                                "id": subject_id,
                                "parent_id": record_id,
                                "version": 0,
                                "course_id": restricted_course["id"],
                                "course_version": restricted_course["version"],
                                "accepted_rules_version": 1,
                                "accepted_conditions": True,
                            },
                        ).status_code,
                        200,
                    )

                    # The vote approves the choice. Conditions still gate the actual order.
                    pre_check = client.post(
                        f"/api/v1/credit/records/{subject_id}/review",
                        headers=reviewer,
                        json={"version": 1, "decision": "approve"},
                    )
                    self.assertEqual(pre_check.status_code, 200, pre_check.text)
                    self.assertEqual(pre_check.json()["status"], "approved")
                    blocked = client.post(
                        "/api/v1/credit/exports", headers=owner,
                        json={"campaign_id": campaign_id, "format": "docx"},
                    )
                    self.assertEqual(blocked.status_code, 409, blocked.text)
                    if achievement_type == "participation":
                        self.assertIn("условия ACM", blocked.json()["detail"])
                        acm = f"/api/v1/credit/campaigns/{campaign_id}/acm"
                        self.assertEqual(client.get(acm, headers=student).status_code, 403)
                        entries = client.get(acm, headers=owner).json()
                        self.assertEqual(len(entries), 1)
                        self.assertEqual(entries[0]["user_id"], student_id)
                        endpoint = acm + "/" + entries[0]["student_id"]
                        checks = {"version": 0, "participation": "passed", "attendance": "passed", "practice": "passed"}
                        self.assertEqual(client.post(endpoint, headers=student, json=checks).status_code, 403)
                        self.assertEqual(client.post(endpoint, headers=owner, json=checks).status_code, 200)
                        self.assertEqual(client.post(endpoint, headers=owner, json=checks).status_code, 409)
                        blocked = client.post(
                            "/api/v1/credit/exports", headers=owner,
                            json={"campaign_id": campaign_id, "format": "docx"},
                        )
                        self.assertEqual(blocked.status_code, 409)
                    self.assertIn("специальных условий", blocked.json()["detail"])
                    self.assertEqual(client.portal.call(
                        app.state.pool.fetchval, "SELECT status FROM ac_records WHERE id=$1", subject_id,
                    ), "approved")

                    checked = client.post(
                        f"/api/v1/credit/records/{subject_id}/check",
                        headers=reviewer,
                        json={
                            "version": 1,
                            "evidence": "Ведомость по контрольной №1 подтверждена",
                        },
                    )
                    self.assertEqual(checked.status_code, 200, checked.text)
                    self.assertEqual(checked.json()["status"], "approved")

                    # Export DOCX and confirm Appendix 3 special condition appears.
                    docx_id = client.post(
                        "/api/v1/credit/exports",
                        headers=owner,
                        json={"campaign_id": campaign_id, "format": "docx"},
                    ).json()["id"]

                    async def build_docx() -> None:
                        worker = CreditWorker(
                            app.state.credit_service,
                            AsyncMock(),
                            Path(tmpdir),
                            settings.mini_app_url,
                        )
                        await worker.process_export()

                    client.portal.call(build_docx)
                    docx_dl = client.get(
                        f"/api/v1/credit/exports/{docx_id}/download", headers=owner
                    )
                    self.assertEqual(docx_dl.status_code, 200, docx_dl.text)
                    doc = Document(io.BytesIO(docx_dl.content))
                    full_text = "\n".join(p.text for p in doc.paragraphs)
                    self.assertIn("Сдать контрольную №1 на 4+", full_text)
                    self.assertIn("Зачтено с условием", full_text)
                    if achievement_type == "participation":
                        after = client.post(endpoint, headers=owner, json={**checks, "version": 1, "practice": "failed"})
                        self.assertEqual(after.status_code, 409)
                finally:
                    client.portal.call(cleanup)


if __name__ == "__main__":
    unittest.main()
