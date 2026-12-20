from __future__ import annotations

import csv
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException

from academic_credit.files import upload as upload_credit_file
from academic_credit.login import poll_login
from academic_credit.models import CreditError
from academic_credit.service import CreditService
from community.auth import hash_session_token
from community.consents import PersonalDataConsentStatus
from community.events import EventCreate, EventUpdate, OccurrenceCreate
from community.models import AuthenticatedUser, RoleAssignment
from community.privacy import PrivacyRequestCreate
from repositories.community.attendance import PostgresAttendanceRepository
from repositories.community.consents import PostgresPersonalDataConsentRepository
from repositories.community.directory import PostgresDirectoryRepository
from repositories.users.models import TelegramUser, UserProfile
from utils.stats import users_table
from web.routes import (
    admin_attendance,
    admin_broadcasts,
    admin_clubs,
    admin_events,
    admin_occurrences,
    admin_participation,
    consents,
    mentorship_exports,
    privacy,
    showcase,
)


def _user(
    user_id: int = 100,
    *,
    roles: list[RoleAssignment] | None = None,
    consent_accepted: bool = True,
) -> AuthenticatedUser:
    return AuthenticatedUser(
        id=user_id,
        first_name="Igor",
        roles=roles or [],
        personal_data_consent=PersonalDataConsentStatus(
            accepted=consent_accepted,
        ),
    )


class _FakeConn:
    def __init__(self, *, fetch_rows=None, fetchrow_val=None, fetchval_val=None):
        self.fetch = AsyncMock(return_value=fetch_rows or [])
        self.fetchrow = AsyncMock(return_value=fetchrow_val)
        self.fetchval = AsyncMock(return_value=fetchval_val)
        self.execute = AsyncMock()

    def transaction(self):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False


class _FakePool:
    def __init__(self, conn: _FakeConn):
        self._conn = conn
        self.execute = conn.execute
        self.fetch = conn.fetch
        self.fetchrow = conn.fetchrow
        self.fetchval = conn.fetchval

    def acquire(self):
        return self

    async def __aenter__(self):
        return self._conn

    async def __aexit__(self, *args):
        return False


class ClubScopeAndEventRbacTests(unittest.IsolatedAsyncioTestCase):
    async def test_club_scoped_manager_allowed_in_occurrence_participation_and_broadcast_routes(
        self,
    ) -> None:
        club_organizer = _user(
            10,
            roles=[
                RoleAssignment(role="event_organizer", scope_type="club", scope_id=77),
                RoleAssignment(role="course_admin", scope_type="club", scope_id=77),
            ],
        )

        att_service = SimpleNamespace(
            repository=SimpleNamespace(
                get_occurrence_scope=AsyncMock(return_value=(1, 5, None, None, 77))
            )
        )
        _svc, scope = await admin_attendance.require_occurrence_permission(
            11, club_organizer, att_service
        )
        self.assertEqual(scope.club_id, 77)

        part_service = SimpleNamespace(
            repository=SimpleNamespace(
                get_event_scope=AsyncMock(return_value=(1, None, None, 77))
            )
        )
        await admin_participation.require_event_permission(
            5, club_organizer, part_service
        )

        occ_service = SimpleNamespace(
            repository=SimpleNamespace(
                get_occurrence_scope=AsyncMock(return_value=(1, 5, None, None, 77))
            ),
            update_occurrence=AsyncMock(return_value=SimpleNamespace(id=11)),
        )
        notifications = SimpleNamespace(
            notify_occurrence_changed=AsyncMock(),
            reschedule_occurrence_reminders=AsyncMock(),
        )
        await admin_occurrences.update_occurrence(
            occurrence_id=11,
            payload=SimpleNamespace(change_note=None, starts_at=None, status=None),
            user=club_organizer,
            service=occ_service,
            notifications=notifications,
        )
        occ_service.update_occurrence.assert_awaited_once()

        ev_service = SimpleNamespace(
            repository=SimpleNamespace(
                get_event_scope=AsyncMock(return_value=(1, None, None, 77))
            )
        )
        bc_repo = SimpleNamespace(
            list_recent_for_event=AsyncMock(return_value=[])
        )
        result = await admin_broadcasts.list_event_broadcasts(
            event_id=5,
            user=club_organizer,
            repository=bc_repo,
            event_service=ev_service,
        )
        self.assertEqual(result, [])

    async def test_create_event_blocks_cross_scope_foreign_series_or_campaign(
        self,
    ) -> None:
        club_editor = _user(
            20,
            roles=[RoleAssignment(role="content_editor", scope_type="club", scope_id=77)],
        )
        event_service = SimpleNamespace(create_event=AsyncMock())
        series_service = SimpleNamespace()

        occ = OccurrenceCreate(
            starts_at=datetime(2026, 12, 20, 12, 0, tzinfo=UTC),
            ends_at=datetime(2026, 12, 20, 14, 0, tzinfo=UTC),
        )
        payload_series = EventCreate(
            community_id=1,
            series_id=999,
            lead_club_id=77,
            slug="club-hijack-series",
            title="Club Event",
            occurrences=[occ],
        )
        with self.assertRaises(HTTPException) as series_exc:
            await admin_events.create_event(
                payload=payload_series,
                user=club_editor,
                event_service=event_service,
                series_service=series_service,
            )
        self.assertEqual(series_exc.exception.status_code, 403)
        event_service.create_event.assert_not_awaited()

        payload_campaign = EventCreate(
            community_id=1,
            campaign_id=888,
            lead_club_id=77,
            slug="club-hijack-campaign",
            title="Club Event",
            occurrences=[occ],
        )
        with self.assertRaises(HTTPException) as campaign_exc:
            await admin_events.create_event(
                payload=payload_campaign,
                user=club_editor,
                event_service=event_service,
                series_service=series_service,
            )
        self.assertEqual(campaign_exc.exception.status_code, 403)
        event_service.create_event.assert_not_awaited()

    async def test_update_event_blocks_cross_scope_reassignment(self) -> None:
        club_editor = _user(
            21,
            roles=[RoleAssignment(role="content_editor", scope_type="club", scope_id=77)],
        )
        current_event = SimpleNamespace(
            id=5,
            community_id=1,
            campaign_id=None,
            series_id=None,
            attribution=SimpleNamespace(
                lead_club_id=77,
                participating_club_ids=[],
                partner_ids=[],
                activity_origin="club",
                activity_type_id=None,
                semester_id=None,
            ),
        )
        event_service = SimpleNamespace(
            repository=SimpleNamespace(
                get_event_scope=AsyncMock(return_value=(1, None, None, 77)),
                get_event=AsyncMock(return_value=current_event),
            ),
            update_event=AsyncMock(),
        )
        payload = EventUpdate(series_id=500)
        with self.assertRaises(HTTPException) as exc:
            await admin_events.update_event(
                event_id=5,
                payload=payload,
                user=club_editor,
                event_service=event_service,
                notifications=SimpleNamespace(),
                series_service=SimpleNamespace(),
            )
        self.assertEqual(exc.exception.status_code, 403)
        event_service.update_event.assert_not_awaited()

    async def test_list_event_feedback_requires_manage_permission_not_events_read(
        self,
    ) -> None:
        event = SimpleNamespace(
            id=5,
            community_id=1,
            campaign_id=None,
            series_id=None,
            attribution=SimpleNamespace(lead_club_id=77),
        )
        event_service = SimpleNamespace(
            repository=SimpleNamespace(get_event=AsyncMock(return_value=event))
        )
        feedback_repo = SimpleNamespace(list_event=AsyncMock(return_value=[]))

        analyst = _user(
            30,
            roles=[RoleAssignment(role="analyst", scope_type="community", scope_id=1)],
        )
        with self.assertRaises(HTTPException) as exc:
            await admin_events.list_event_feedback(
                event_id=5,
                user=analyst,
                event_service=event_service,
                feedback_repository=feedback_repo,
            )
        self.assertEqual(exc.exception.status_code, 403)
        feedback_repo.list_event.assert_not_awaited()

        organizer = _user(
            31,
            roles=[RoleAssignment(role="event_organizer", scope_type="club", scope_id=77)],
        )
        rows = await admin_events.list_event_feedback(
            event_id=5,
            user=organizer,
            event_service=event_service,
            feedback_repository=feedback_repo,
        )
        self.assertEqual(rows, [])
        feedback_repo.list_event.assert_awaited_once_with(event_id=5)


class UserLookupAndPrivacy152FzTests(unittest.IsolatedAsyncioTestCase):
    async def test_occurrence_and_club_user_search_require_3_chars_and_bound_limit(
        self,
    ) -> None:
        manager = _user(
            40,
            roles=[
                RoleAssignment(role="community_manager", scope_type="community", scope_id=1)
            ],
        )
        att_repo = SimpleNamespace(
            get_occurrence_scope=AsyncMock(return_value=(1, 5, None, None, None)),
            search_users=AsyncMock(return_value=[]),
        )
        att_service = SimpleNamespace(repository=att_repo)

        self.assertEqual(
            await admin_attendance.search_users(
                occurrence_id=11, user=manager, service=att_service, query="ab", limit=50
            ),
            [],
        )
        att_repo.search_users.assert_not_awaited()

        await admin_attendance.search_users(
            occurrence_id=11, user=manager, service=att_service, query="ivan", limit=50
        )
        att_repo.search_users.assert_awaited_once_with(query="ivan", limit=15)

        dir_repo = SimpleNamespace(search_candidates=AsyncMock(return_value=[]))
        self.assertEqual(
            await admin_clubs.search_club_member_candidates(
                user=manager, repository=dir_repo, query="@ab", community_id=1, limit=50
            ),
            [],
        )
        dir_repo.search_candidates.assert_not_awaited()

        await admin_clubs.search_club_member_candidates(
            user=manager, repository=dir_repo, query="42", community_id=1, limit=50
        )
        dir_repo.search_candidates.assert_awaited_once_with(query="42", limit=15)

    async def test_repository_user_lookups_filter_revoked_consent_in_sql(self) -> None:
        conn = _FakeConn(fetch_rows=[])
        pool = _FakePool(conn)
        att_repo = PostgresAttendanceRepository(pool)  # type: ignore[arg-type]
        await att_repo.search_users(query="ivan", limit=99)
        att_sql, att_query, att_limit = conn.fetch.await_args.args
        self.assertIn("personal_data_consents", att_sql)
        self.assertIn("revoked_at IS NULL", att_sql)
        self.assertEqual(att_query, "ivan")
        self.assertEqual(att_limit, 15)

        conn.fetch.reset_mock()
        dir_repo = PostgresDirectoryRepository(pool)  # type: ignore[arg-type]
        await dir_repo.search_candidates(query="ivan", limit=99)
        dir_sql, dir_query, dir_limit = conn.fetch.await_args.args
        self.assertIn("personal_data_consents", dir_sql)
        self.assertIn("revoked_at IS NULL", dir_sql)
        self.assertEqual(dir_query, "ivan")
        self.assertEqual(dir_limit, 15)

    async def test_consent_revoke_keeps_current_session_and_logs_audit(self) -> None:
        conn = _FakeConn(fetchrow_val=None)
        repo = PostgresPersonalDataConsentRepository(_FakePool(conn))  # type: ignore[arg-type]
        user = _user(50, consent_accepted=True)
        token = "active-session-token"
        status_view = await consents.revoke_consent(
            user=user, token=token, repository=repo
        )
        self.assertFalse(status_view.accepted)
        executed = [call.args for call in conn.execute.await_args_list]
        self.assertEqual(len(executed), 4)
        self.assertIn("personal_data_consents", executed[0][0])
        self.assertIn("UPDATE profiles", executed[1][0])
        self.assertIn("UPDATE web_sessions", executed[2][0])
        self.assertEqual(executed[2][2], hash_session_token(token))
        self.assertIn("INSERT INTO admin_audit_log", executed[3][0])

    async def test_privacy_requests_allow_export_without_consent_but_block_appeal(
        self,
    ) -> None:
        revoked_user = _user(60, consent_accepted=False)
        privacy_repo = SimpleNamespace(
            create=AsyncMock(
                return_value=SimpleNamespace(
                    id=1,
                    user_id=60,
                    request_type="access",
                    status="open",
                )
            )
        )
        await privacy.create_request(
            payload=PrivacyRequestCreate(
                request_type="access", request_message="выгрузить данные"
            ),
            user=revoked_user,
            repository=privacy_repo,
        )
        privacy_repo.create.assert_awaited_once()

        privacy_repo.create.reset_mock()
        with self.assertRaises(HTTPException) as exc:
            await privacy.create_request(
                payload=PrivacyRequestCreate(
                    request_type="attendance_appeal",
                    subject_id=10,
                    request_message="прошу отметить посещение",
                ),
                user=revoked_user,
                repository=privacy_repo,
            )
        self.assertEqual(exc.exception.status_code, 403)
        privacy_repo.create.assert_not_awaited()


class CsvAndAcademicCreditHardeningTests(unittest.IsolatedAsyncioTestCase):
    async def test_users_table_neutralizes_csv_formulas_and_lists(self) -> None:
        user = TelegramUser(
            tg_id=101,
            first_name="=CMD|' /C calc'!A0",
            last_name=" +SUM(A1:A2)",
            username="@evil_user",
            is_premium=False,
            is_admin=False,
            language_code="ru",
            timestamp=datetime(2026, 12, 1, tzinfo=UTC),
            profile=UserProfile(
                fio="-1+1",
                educational_group="\t=HYPERLINK(\"https://evil.example\")",
                skills=["Python", "=EVIL()"],
                company="@corp",
                public_name="Normal Name",
            ),
        )
        path = Path(await users_table(999, [user]))
        try:
            with path.open("r", encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual(len(rows), 1)
            row = rows[0]
            self.assertTrue(row["first_name"].startswith("'="))
            self.assertTrue(row["last_name"].startswith("' +"))
            self.assertTrue(row["username"].startswith("'@"))
            self.assertTrue(row["fio"].startswith("'-"))
            self.assertTrue(row["educational_group"].startswith("'\t="))
            self.assertEqual(row["company"], "'@corp")
            self.assertEqual(row["skills"], "Python, '=EVIL()")
            self.assertEqual(row["public_name"], "Normal Name")
        finally:
            path.unlink(missing_ok=True)

    async def test_credit_upload_checks_ownership_and_status_before_image_decode(
        self,
    ) -> None:
        user = SimpleNamespace(id=700)
        foreign_service = SimpleNamespace(
            record=AsyncMock(
                return_value={"user_id": 999, "kind": "achievement", "status": "draft"}
            )
        )
        with patch("academic_credit.files.inspect_file") as inspect_mock:
            with self.assertRaises(CreditError) as exc:
                await upload_credit_file(
                    foreign_service,
                    user,
                    1,
                    b"not-decoded",
                    "doc.png",
                    "diploma",
                    Path("."),
                )
            self.assertEqual(exc.exception.status, 404)
            inspect_mock.assert_not_called()

        submitted_service = SimpleNamespace(
            record=AsyncMock(
                return_value={"user_id": 700, "kind": "achievement", "status": "submitted"}
            )
        )
        with patch("academic_credit.files.inspect_file") as inspect_mock:
            with self.assertRaises(CreditError) as exc:
                await upload_credit_file(
                    submitted_service,
                    user,
                    1,
                    b"not-decoded",
                    "doc.png",
                    "diploma",
                    Path("."),
                )
            self.assertEqual(exc.exception.status, 409)
            inspect_mock.assert_not_called()

    async def test_credit_poll_login_handles_deleted_user_with_403(self) -> None:
        conn = _FakeConn(
            fetchrow_val={
                "id": 1,
                "status": "approved",
                "user_id": 888,
                "expires_at": datetime.now(UTC) + timedelta(minutes=5),
                "consumed_at": None,
            }
        )
        service = SimpleNamespace(pool=_FakePool(conn), require_staff=AsyncMock())
        with patch(
            "academic_credit.login.PostgresAuthRepository.get_user",
            new=AsyncMock(return_value=None),
        ):
            with self.assertRaises(CreditError) as exc:
                await poll_login(service, "poll-token")
        self.assertEqual(exc.exception.status, 403)
        service.require_staff.assert_not_awaited()

    async def test_credit_list_records_guards_none_access_in_staff_mode(self) -> None:
        conn = _FakeConn(
            fetch_rows=[
                {"id": 1, "user_id": 5, "status": "approved", "student_id": 1},
            ]
        )
        service = CreditService(_FakePool(conn))
        with patch.object(service, "require_staff", new=AsyncMock(return_value=None)):
            rows = await service.list_records(SimpleNamespace(id=1), staff=True)
        self.assertEqual(rows, [])

    def test_showcase_router_has_no_duplicate_mentorship_export_download_route(
        self,
    ) -> None:
        showcase_paths = {getattr(route, "path", "") for route in showcase.router.routes}
        export_paths = {
            getattr(route, "path", "") for route in mentorship_exports.router.routes
        }
        self.assertNotIn("/api/v1/public/mentorship-exports/{token}", showcase_paths)
        self.assertIn("/api/v1/public/mentorship-exports/{token}", export_paths)


if __name__ == "__main__":
    unittest.main()
