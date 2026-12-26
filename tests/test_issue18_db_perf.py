"""Behavioral unit tests for Issue #18: DB lock ordering, N+1 elimination, and concurrency."""

from __future__ import annotations

import json
import re
import unittest
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

from academic_credit.exports import ExportRequest, request_export
from academic_credit.imports import ImportCommit, ImportRow, commit as commit_import
from academic_credit.login import poll_login
from academic_credit.models import (
    Achievement,
    AchievementSave,
    Campaign,
    CampaignSave,
    Catalog,
    ConditionCheck,
    CreditError,
    Gate,
    Member,
    Review,
    SubjectSave,
    TrialSubjectSave,
)
from academic_credit.routes import authorize_export
from academic_credit.selection import SelectionService
from academic_credit.service import CreditService
from community.showcase import MentorshipRequestUpdate
from repositories.community.analytics import PostgresAnalyticsRepository
from repositories.community.participation import PostgresParticipationRepository
from repositories.community.showcase import PostgresShowcaseRepository


class _RecordingTransaction:
    def __init__(
        self,
        conn: _RecordingConnection,
        *,
        isolation: str | None = None,
        readonly: bool = False,
        deferrable: bool = False,
    ) -> None:
        self._conn = conn
        self.isolation = isolation
        self.readonly = readonly
        self.deferrable = deferrable

    async def __aenter__(self) -> _RecordingTransaction:
        self._conn.transactions.append(
            {
                "isolation": self.isolation,
                "readonly": self.readonly,
                "deferrable": self.deferrable,
            }
        )
        self._conn._active_readonly = self.readonly
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        self._conn._active_readonly = False
        return False


class _RecordingConnection:
    """Asyncpg connection double that records every query, executemany, and transaction mode."""

    def __init__(
        self,
        *,
        fetchrow_handler=None,
        fetchval_handler=None,
        fetch_handler=None,
        execute_handler=None,
        executemany_handler=None,
    ) -> None:
        self._fetchrow_handler = fetchrow_handler
        self._fetchval_handler = fetchval_handler
        self._fetch_handler = fetch_handler
        self._execute_handler = execute_handler
        self._executemany_handler = executemany_handler
        self.queries: list[tuple[str, str, tuple[Any, ...]]] = []
        self.executemany_calls: list[tuple[str, list[tuple[Any, ...]]]] = []
        self.transactions: list[dict[str, Any]] = []
        self._active_readonly = False

    def transaction(
        self,
        *,
        isolation: str | None = None,
        readonly: bool = False,
        deferrable: bool = False,
    ) -> _RecordingTransaction:
        return _RecordingTransaction(
            self, isolation=isolation, readonly=readonly, deferrable=deferrable
        )

    def _guard_readonly(self, query: str) -> None:
        upper = query.upper()
        if self._active_readonly and (
            "INSERT " in upper
            or "UPDATE " in upper
            or "DELETE " in upper
            or "FOR UPDATE" in upper
            or "FOR SHARE" in upper
        ):
            raise AssertionError(f"Write or lock executed inside readonly tx: {query}")

    async def fetchrow(self, query: str, *args: Any) -> Any:
        self._guard_readonly(query)
        self.queries.append(("fetchrow", query, args))
        if self._fetchrow_handler is not None:
            return self._fetchrow_handler(query, args)
        return None

    async def fetchval(self, query: str, *args: Any) -> Any:
        self._guard_readonly(query)
        self.queries.append(("fetchval", query, args))
        if self._fetchval_handler is not None:
            return self._fetchval_handler(query, args)
        return None

    async def fetch(self, query: str, *args: Any) -> list[Any]:
        self._guard_readonly(query)
        self.queries.append(("fetch", query, args))
        if self._fetch_handler is not None:
            return self._fetch_handler(query, args)
        return []

    async def execute(self, query: str, *args: Any) -> str:
        self._guard_readonly(query)
        self.queries.append(("execute", query, args))
        if self._execute_handler is not None:
            return self._execute_handler(query, args)
        return "OK"

    async def executemany(self, query: str, args_seq: list[tuple[Any, ...]]) -> None:
        self._guard_readonly(query)
        args_list = list(args_seq)
        self.executemany_calls.append((query, args_list))
        if self._executemany_handler is not None:
            self._executemany_handler(query, args_list)


class _StrictAcquire:
    def __init__(self, pool: _RecordingPool) -> None:
        self._pool = pool

    async def __aenter__(self) -> _RecordingConnection:
        self._pool.acquire_count += 1
        self._pool._active_acquires += 1
        self._pool.max_active_acquires = max(
            self._pool.max_active_acquires, self._pool._active_acquires
        )
        if self._pool.forbid_nested_acquire and self._pool._active_acquires > 1:
            raise AssertionError(
                "Nested pool.acquire() detected inside an active connection!"
            )
        return self._pool.conn

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        self._pool._active_acquires -= 1
        return False


class _RecordingPool:
    """Asyncpg pool double that optionally fails on any nested pool access."""

    def __init__(
        self,
        conn: _RecordingConnection,
        *,
        forbid_nested_acquire: bool = False,
    ) -> None:
        self.conn = conn
        self.forbid_nested_acquire = forbid_nested_acquire
        self.acquire_count = 0
        self._active_acquires = 0
        self.max_active_acquires = 0
        self.pool_direct_calls: list[tuple[str, str]] = []

    def acquire(self) -> _StrictAcquire:
        return _StrictAcquire(self)

    def _guard_direct_call(self, op: str, query: str) -> None:
        self.pool_direct_calls.append((op, query))
        if self.forbid_nested_acquire and self._active_acquires > 0:
            raise AssertionError(
                f"Nested pool.{op}() called while a connection is already acquired: {query}"
            )

    async def fetchrow(self, query: str, *args: Any) -> Any:
        self._guard_direct_call("fetchrow", query)
        return await self.conn.fetchrow(query, *args)

    async def fetchval(self, query: str, *args: Any) -> Any:
        self._guard_direct_call("fetchval", query)
        return await self.conn.fetchval(query, *args)

    async def fetch(self, query: str, *args: Any) -> list[Any]:
        self._guard_direct_call("fetch", query)
        return await self.conn.fetch(query, *args)

    async def execute(self, query: str, *args: Any) -> str:
        self._guard_direct_call("execute", query)
        return await self.conn.execute(query, *args)


def _extract_for_update_tables(
    queries: list[tuple[str, str, tuple[Any, ...]]],
) -> list[str]:
    """Return the sequence of tables locked with FOR UPDATE in execution order."""
    tables: list[str] = []
    for _, sql, _ in queries:
        normalized = " ".join(sql.split())
        if "FOR UPDATE" not in normalized.upper():
            continue
        match = re.search(r"\bFROM\s+([a-zA-Z_][a-zA-Z0-9_]*)", normalized, re.I)
        if match:
            tables.append(match.group(1).lower())
    return tables


def _make_user(
    user_id: int = 1001,
    *,
    roles: list[Any] | None = None,
    username: str = "student_user",
    first_name: str = "Иван",
    fio: str = "Иванов Иван",
    educational_group: str = "ББИ-26-6-2",
) -> SimpleNamespace:
    return SimpleNamespace(
        id=user_id,
        roles=list(roles) if roles is not None else [],
        username=username,
        first_name=first_name,
        profile=SimpleNamespace(fio=fio, educational_group=educational_group),
    )


def _sample_campaign(campaign_id: int = 1) -> dict[str, Any]:
    return {
        "id": campaign_id,
        "title": "Осень 2026",
        "version": 1,
        "rules_version": 1,
        "selection_open": True,
        "opens_at": None,
        "closes_at": None,
        "open_generation": 1,
        "config": {
            "title": "Осень 2026",
            "starts_on": "2026-09-01",
            "ends_on": "2026-12-31",
            "accepting": True,
            "artifact_required": False,
            "rules": "Правила семестра для перезачёта.",
            "restricted_wording": "Специальные условия.",
            "order_date": "20.12.2026",
            "order_number": "123",
            "signatory": "И. И. Иванов",
            "session_label": "зимней сессии 2026/2027",
            "members": [
                {
                    "user_id": 500,
                    "achievements": True,
                    "subjects": True,
                    "notify_uploads": True,
                }
            ],
            "selection_before_review": False,
            "selection_notify_on_open": True,
        },
    }


class TestParticipationLockOrderingAndBatching(unittest.IsolatedAsyncioTestCase):
    async def test_review_application_locks_events_then_teams_then_applications(
        self,
    ) -> None:
        now_ts = datetime.now(timezone.utc)

        def fetchrow(query: str, args: tuple[Any, ...]) -> dict[str, Any] | None:
            if "SELECT event_id, status" in query:
                return {"event_id": 7, "status": "submitted"}
            if "FROM events" in query:
                return {
                    "id": 7,
                    "status": "published",
                    "hidden_from_public": False,
                    "capacity": 10,
                    "capacity_unit": "people",
                    "waitlist_enabled": False,
                    "rejection_message": "",
                }
            if "FROM event_applications" in query and "FOR UPDATE" in query:
                return {
                    "id": 10,
                    "event_id": 7,
                    "user_id": 201,
                    "team_id": 55,
                    "application_type": "team",
                    "status": "submitted",
                    "note": "",
                    "form_answers": {},
                    "form_snapshot": [],
                    "created_at": now_ts,
                    "reviewed_at": None,
                    "review_message": "",
                }
            if "UPDATE event_applications" in query:
                return {
                    "id": 10,
                    "event_id": 7,
                    "user_id": 201,
                    "team_id": 55,
                    "application_type": "team",
                    "status": "approved",
                    "note": "",
                    "form_answers": {},
                    "form_snapshot": [],
                    "created_at": now_ts,
                    "reviewed_at": now_ts,
                    "review_message": "",
                }
            return None

        def fetchval(query: str, args: tuple[Any, ...]) -> Any:
            if "SELECT team_id" in query:
                return 55
            if "FROM event_teams" in query and "FOR UPDATE" in query:
                return 55
            if "count(*) FROM event_team_members" in query:
                return 2
            if "COALESCE(SUM(" in query:
                return 1
            return None

        conn = _RecordingConnection(fetchrow_handler=fetchrow, fetchval_handler=fetchval)
        repo = PostgresParticipationRepository(_RecordingPool(conn))  # type: ignore[arg-type]

        result = await repo.review_application(
            application_id=10,
            status="approved",
            reviewed_by=1,
            message=None,
        )

        self.assertIsNotNone(result)
        assert result is not None
        self.assertEqual(result.status, "approved")
        self.assertEqual(
            _extract_for_update_tables(conn.queries),
            ["events", "event_teams", "event_applications"],
        )
        # First query is unlocked lookup; no FOR UPDATE before events lock.
        self.assertNotIn("FOR UPDATE", conn.queries[0][1].upper())

    async def test_add_team_member_locks_events_then_teams_then_applications(
        self,
    ) -> None:
        def fetchval(query: str, args: tuple[Any, ...]) -> Any:
            if "SELECT event_id FROM event_teams" in query:
                return 7
            if "SELECT EXISTS(" in query:
                return False
            if "SELECT id FROM event_applications" in query:
                return 10
            if "COALESCE(SUM(" in query:
                return 1
            if "SELECT count(*) FROM event_team_members" in query:
                return 1
            return None

        def fetchrow(query: str, args: tuple[Any, ...]) -> dict[str, Any] | None:
            if "FROM events" in query:
                return {
                    "id": 7,
                    "status": "published",
                    "hidden_from_public": False,
                    "capacity": 5,
                    "capacity_unit": "people",
                }
            if "FROM event_teams" in query and "FOR UPDATE" in query:
                return {
                    "id": 55,
                    "event_id": 7,
                    "name": "Alpha",
                    "captain_user_id": 201,
                    "status": "approved",
                }
            return None

        def fetch(query: str, args: tuple[Any, ...]) -> list[dict[str, Any]]:
            if "FROM event_team_members" in query:
                return [{"user_id": 201}, {"user_id": 202}]
            return []

        conn = _RecordingConnection(
            fetchrow_handler=fetchrow, fetchval_handler=fetchval, fetch_handler=fetch
        )
        repo = PostgresParticipationRepository(_RecordingPool(conn))  # type: ignore[arg-type]

        team = await repo.add_team_member(team_id=55, user_id=202, actor_id=1)

        self.assertIsNotNone(team)
        assert team is not None
        self.assertEqual(team.member_user_ids, [201, 202])
        self.assertEqual(
            _extract_for_update_tables(conn.queries),
            ["events", "event_teams"],
        )
        # UPDATE event_applications must occur strictly after events and event_teams locks.
        sqls = [q for _, q, _ in conn.queries]
        event_lock_idx = next(
            i for i, q in enumerate(sqls) if "FROM events" in q and "FOR UPDATE" in q
        )
        team_lock_idx = next(
            i
            for i, q in enumerate(sqls)
            if "FROM event_teams" in q and "FOR UPDATE" in q
        )
        app_update_idx = next(
            i for i, q in enumerate(sqls) if "UPDATE event_applications" in q
        )
        self.assertLess(event_lock_idx, team_lock_idx)
        self.assertLess(team_lock_idx, app_update_idx)

    async def test_update_application_locks_events_before_applications_without_join_for_update(
        self,
    ) -> None:
        now_ts = datetime.now(timezone.utc)

        def fetchval(query: str, args: tuple[Any, ...]) -> Any:
            if "SELECT event_id" in query:
                return 7
            return None

        def fetchrow(query: str, args: tuple[Any, ...]) -> dict[str, Any] | None:
            if "FROM events" in query:
                return {"id": 7, "application_form": []}
            if "FROM event_applications" in query and "FOR UPDATE" in query:
                return {
                    "id": 10,
                    "event_id": 7,
                    "user_id": 201,
                    "team_id": None,
                    "application_type": "individual",
                    "status": "submitted",
                    "note": "old",
                    "form_answers": {},
                    "form_snapshot": [],
                    "created_at": now_ts,
                }
            if "UPDATE event_applications" in query:
                return {
                    "id": 10,
                    "event_id": 7,
                    "user_id": 201,
                    "team_id": None,
                    "application_type": "individual",
                    "status": "submitted",
                    "note": "updated",
                    "form_answers": {},
                    "form_snapshot": [],
                    "created_at": now_ts,
                }
            return None

        conn = _RecordingConnection(fetchrow_handler=fetchrow, fetchval_handler=fetchval)
        repo = PostgresParticipationRepository(_RecordingPool(conn))  # type: ignore[arg-type]

        updated = await repo.update_application(
            application_id=10, user_id=201, note="updated", answers={}
        )

        self.assertIsNotNone(updated)
        assert updated is not None
        self.assertEqual(updated.note, "updated")
        self.assertEqual(
            _extract_for_update_tables(conn.queries),
            ["events", "event_applications"],
        )
        for _, sql, _ in conn.queries:
            self.assertNotIn("FOR UPDATE OF application, event", sql)

    async def test_withdraw_locks_events_then_teams_then_applications(self) -> None:
        def fetchrow(query: str, args: tuple[Any, ...]) -> dict[str, Any] | None:
            if "SELECT event_id, team_id" in query:
                return {"event_id": 7, "team_id": 55}
            if "FOR UPDATE OF application" in query:
                return {"community_id": 1, "event_id": 7, "team_id": 55, "application_type": "team", "status": "approved"}
            return None

        def fetchval(query: str, args: tuple[Any, ...]) -> Any:
            if "FROM events" in query:
                return 7
            if "SELECT team_id" in query:
                return 55
            if "FROM event_teams" in query:
                return 55
            return None

        def fetch(query: str, args: tuple[Any, ...]) -> list[dict[str, Any]]:
            return [{"user_id": 201}, {"user_id": 202}]

        conn = _RecordingConnection(
            fetchrow_handler=fetchrow, fetchval_handler=fetchval, fetch_handler=fetch
        )
        repo = PostgresParticipationRepository(_RecordingPool(conn))  # type: ignore[arg-type]

        result = await repo.withdraw(application_id=10, user_id=201)

        assert result is not None
        self.assertEqual((result.event_id, result.recipients), (7, [201, 202]))
        self.assertTrue(result.is_team and result.changed)
        self.assertEqual(
            _extract_for_update_tables(conn.queries),
            ["events", "event_teams", "event_applications"],
        )

    async def test_list_event_teams_uses_single_set_based_query(self) -> None:
        team_rows = [
            {
                "id": idx,
                "event_id": 7,
                "name": f"Team {idx}",
                "captain_user_id": 100 + idx,
                "status": "approved",
                "member_user_ids": [] if idx == 1 else [100 + idx, 200 + idx],
            }
            for idx in range(1, 6)
        ]
        conn = _RecordingConnection(fetch_handler=lambda q, a: team_rows)
        repo = PostgresParticipationRepository(_RecordingPool(conn))  # type: ignore[arg-type]

        teams = await repo.list_event_teams(event_id=7)

        self.assertEqual(len(teams), 5)
        self.assertEqual(teams[0].member_user_ids, [])
        self.assertEqual(teams[1].member_user_ids, [102, 202])
        # Single query instead of 1 + 5 N+1 queries.
        self.assertEqual(len(conn.queries), 1)
        sql = conn.queries[0][1]
        self.assertIn("LEFT JOIN event_team_members", sql)
        self.assertIn("array_agg", sql)
        self.assertIn("GROUP BY team.id", sql)


class TestCreditServiceLockModesAndBatchPublished(unittest.IsolatedAsyncioTestCase):
    async def test_campaign_supports_plain_share_and_update_lock_modes(self) -> None:
        conn = _RecordingConnection(
            fetchrow_handler=lambda q, a: _sample_campaign(a[0])
        )
        svc = CreditService(_RecordingPool(conn))

        await svc.campaign(1)
        await svc.campaign(1, conn, lock=True)
        await svc.campaign(1, conn, lock_mode="UPDATE")
        await svc.campaign(1, conn, lock_mode="SHARE")

        sqls = [q for _, q, _ in conn.queries]
        self.assertNotIn("FOR UPDATE", sqls[0])
        self.assertNotIn("FOR SHARE", sqls[0])
        self.assertTrue(sqls[1].endswith("FOR UPDATE"))
        self.assertTrue(sqls[2].endswith("FOR UPDATE"))
        self.assertTrue(sqls[3].endswith("FOR SHARE"))
        self.assertNotIn("FOR UPDATE", sqls[3])

        with self.assertRaises(ValueError):
            await svc.campaign(1, conn, lock_mode="EXCLUSIVE")

    async def test_config_mutations_use_for_update_while_student_and_review_ops_use_for_share(
        self,
    ) -> None:
        admin = _make_user(
            user_id=500,
            roles=[SimpleNamespace(role="owner", scope_type="platform")],
        )
        student = _make_user(user_id=1001)
        record_id = uuid4()
        parent_id = uuid4()
        prelim_id = uuid4()
        course_id = uuid4()
        student_a = uuid4()
        student_b = uuid4()
        campaign = _sample_campaign(1)

        def make_service():
            def fetchrow(query: str, args: tuple[Any, ...]) -> Any:
                if "FROM ac_campaigns" in query or "UPDATE ac_campaigns" in query:
                    return campaign
                if "FROM ac_records r JOIN ac_students" in query:
                    rid = args[0]
                    if rid in (parent_id, prelim_id):
                        return {
                            "id": rid,
                            "campaign_id": 1,
                            "student_id": student_a,
                            "user_id": 1001,
                            "name": "Иванов Иван",
                            "educational_group": "ББИ-26-6-2",
                            "department": "",
                            "kind": "achievement",
                            "parent_id": None,
                            "source": "student",
                            "status": "review" if rid == prelim_id else "approved",
                            "version": 1,
                            "submitted_at": datetime.now(timezone.utc),
                            "data": {
                                "name": "Иванов Иван",
                                "educational_group": "ББИ-26-6-2",
                                "competition": {"name": "Хакатон"},
                                "file_ids": [],
                            },
                        }
                    return {
                        "id": record_id,
                        "campaign_id": 1,
                        "student_id": student_a,
                        "user_id": 1001,
                        "name": "Иванов Иван",
                        "educational_group": "ББИ-26-6-2",
                        "department": "",
                        "kind": "subject",
                        "parent_id": parent_id,
                        "source": "student",
                        "status": "review",
                        "version": 1,
                        "submitted_at": datetime.now(timezone.utc),
                        "data": {
                            "name": "Иванов Иван",
                            "educational_group": "ББИ-26-6-2",
                            "competition": {"name": "Хакатон"},
                            "course_id": str(course_id),
                            "course_version": 1,
                            "course": {
                                "name": "Алгоритмы",
                                "teacher": "Петров П.П.",
                                "benefit": "Отлично",
                                "restricted": True,
                                "conditions": "Посещаемость",
                                "groups": [],
                            },
                            "file_ids": [],
                        },
                    }
                if "SELECT id FROM ac_records WHERE id=$1" in query:
                    return None
                if "FROM ac_students" in query and "INSERT INTO ac_students" not in query:
                    sid = args[0]
                    if sid == student_a:
                        return {
                            "id": student_a,
                            "user_id": None,
                            "merged_into": None,
                            "name": "Иванов",
                            "educational_group": "ББИ-26-6-2",
                        }
                    return {
                        "id": student_b,
                        "user_id": 1001,
                        "merged_into": None,
                        "name": "Иванов",
                        "educational_group": "ББИ-26-6-2",
                    }
                if "INSERT INTO ac_students" in query:
                    return {"id": student_a, "user_id": 1001}
                if "FROM ac_catalog" in query or "INSERT INTO ac_catalog" in query:
                    return {
                        "id": course_id,
                        "campaign_id": 1,
                        "kind": "course",
                        "verified": True,
                        "version": 1,
                        "data": {
                            "name": "Алгоритмы",
                            "teacher": "Петров П.П.",
                            "benefit": "Отлично",
                            "restricted": True,
                            "conditions": "Посещаемость",
                            "groups": [],
                        },
                    }
                if "SELECT decision,reason,changes FROM ac_reviews" in query:
                    return {"decision": "pending", "reason": "", "changes": ""}
                return None

            def fetchval(query: str, args: tuple[Any, ...]) -> Any:
                if "FROM ac_catalog WHERE campaign_id=$1 AND kind='course' AND verified" in query:
                    return 1
                if "FROM ac_reviews WHERE record_id=$1 AND version=$2 AND reviewer_id=$3" in query:
                    return 1
                if "SELECT status FROM ac_records WHERE id=$1" in query:
                    return "approved"
                if "FROM ac_checks WHERE record_id=$1" in query:
                    return 1
                return None

            def fetch(query: str, args: tuple[Any, ...]) -> list[Any]:
                if "SELECT decision FROM ac_reviews" in query:
                    return [{"decision": "approve"}, {"decision": "pending"}]
                if "SELECT DISTINCT campaign_id FROM ac_records" in query:
                    return [{"campaign_id": 1}]
                return []

            conn = _RecordingConnection(
                fetchrow_handler=fetchrow, fetchval_handler=fetchval, fetch_handler=fetch
            )
            return CreditService(_RecordingPool(conn), owner_ids={500}), conn

        def campaign_locks(conn: _RecordingConnection) -> list[str]:
            return [
                q
                for _, q, _ in conn.queries
                if "SELECT * FROM ac_campaigns WHERE id=$1" in q
            ]

        # 1. Config mutations MUST keep FOR UPDATE.
        svc, conn = make_service()
        await svc.save_campaign(
            admin,
            CampaignSave(
                version=1,
                campaign=Campaign(
                    title="Осень 2026",
                    starts_on=date(2026, 9, 1),
                    ends_on=date(2026, 12, 31),
                    accepting=True,
                    rules="Правила семестра для перезачёта.",
                    members=[Member(user_id=500, achievements=True, subjects=True)],
                ),
            ),
            campaign_id=1,
        )
        self.assertTrue(all(q.endswith("FOR UPDATE") for q in campaign_locks(conn)))

        svc, conn = make_service()
        await svc.gate(admin, 1, Gate(version=1, action="close"))
        self.assertTrue(all(q.endswith("FOR UPDATE") for q in campaign_locks(conn)))

        # 2. Student / review / catalog / merge operations MUST use FOR SHARE.
        svc, conn = make_service()
        await svc.save_achievement(
            student,
            AchievementSave(
                id=uuid4(),
                campaign_id=1,
                version=0,
                submit=False,
                data=Achievement(
                    name="Иванов Иван",
                    educational_group="ББИ-26-6-2",
                ),
            ),
        )
        locks = campaign_locks(conn)
        self.assertEqual(len(locks), 1)
        self.assertTrue(locks[0].endswith("FOR SHARE"))

        svc, conn = make_service()
        await svc.save_subject(
            student,
            SubjectSave(
                id=uuid4(),
                parent_id=parent_id,
                version=0,
                course_id=course_id,
                course_version=1,
                accepted_conditions=True,
                accepted_rules_version=1,
            ),
        )
        locks = campaign_locks(conn)
        self.assertEqual(len(locks), 1)
        self.assertTrue(locks[0].endswith("FOR SHARE"))

        svc, conn = make_service()
        await svc.review(
            admin,
            record_id,
            Review(version=1, decision="approve"),
        )
        locks = campaign_locks(conn)
        self.assertEqual(len(locks), 1)
        self.assertTrue(locks[0].endswith("FOR SHARE"))

        svc, conn = make_service()
        await svc.check(
            admin,
            record_id,
            ConditionCheck(version=1, evidence="Подтверждено преподавателем"),
        )
        locks = campaign_locks(conn)
        self.assertEqual(len(locks), 1)
        self.assertTrue(locks[0].endswith("FOR SHARE"))

        svc, conn = make_service()
        await svc.preliminary(admin, prelim_id, 1)
        locks = campaign_locks(conn)
        self.assertEqual(len(locks), 1)
        self.assertTrue(locks[0].endswith("FOR SHARE"))

        svc, conn = make_service()
        await svc.reopen(admin, record_id, 1, "Нужна доработка")
        locks = campaign_locks(conn)
        self.assertEqual(len(locks), 1)
        self.assertTrue(locks[0].endswith("FOR SHARE"))

        svc, conn = make_service()
        await svc.save_catalog(
            student,
            1,
            "competition",
            Catalog(name="ICPC", held_on="2026-11-10"),
        )
        locks = campaign_locks(conn)
        self.assertEqual(len(locks), 1)
        self.assertTrue(locks[0].endswith("FOR SHARE"))

        svc, conn = make_service()
        await svc.merge_student(admin, student_a, student_b)
        locks = campaign_locks(conn)
        self.assertEqual(len(locks), 1)
        self.assertTrue(locks[0].endswith("FOR SHARE"))

    async def test_list_records_batches_published_versions_in_constant_queries(
        self,
    ) -> None:
        admin = _make_user(
            user_id=500,
            roles=[SimpleNamespace(role="owner", scope_type="platform")],
        )
        rec_ids = [uuid4() for _ in range(25)]
        record_rows = [
            {
                "id": rid,
                "campaign_id": 1,
                "student_id": uuid4(),
                "user_id": 1000 + i,
                "name": f"Студент {i}",
                "educational_group": "ББИ-26-6-2",
                "department": "ИТКН",
                "kind": "achievement",
                "source": "student" if i % 2 == 0 else "acm",
                "status": "review",
                "version": 5,
                "data": {"result": f"draft-autosave-{i}"},
                "campaign_title": "Осень 2026",
            }
            for i, rid in enumerate(rec_ids)
        ]
        # Add a draft record that must be filtered out before published_many.
        record_rows.append(
            {
                **record_rows[0],
                "id": uuid4(),
                "status": "draft",
            }
        )
        published_rows = [
            {
                "record_id": rid,
                "version": 2,
                "data": {"result": f"submitted-{i}"},
            }
            for i, rid in enumerate(rec_ids[:20])
        ]

        def fetch(query: str, args: tuple[Any, ...]) -> list[Any]:
            if "FROM ac_records r JOIN ac_students" in query:
                return record_rows
            if "FROM ac_versions v" in query:
                return published_rows
            if "FROM ac_ai_recommendations" in query:
                return []
            return []

        conn = _RecordingConnection(fetch_handler=fetch)
        svc = CreditService(_RecordingPool(conn), owner_ids={500})

        result = await svc.list_records(admin, staff=True, campaign_id=1)

        self.assertEqual(len(result), 25)
        self.assertEqual(result[0]["version"], 2)
        self.assertEqual(result[0]["data"]["result"], "submitted-0")
        # Records without a version in ac_versions keep their record data.
        self.assertEqual(result[24]["version"], 5)
        self.assertEqual(result[24]["data"]["result"], "draft-autosave-24")

        version_queries = [q for _, q, _ in conn.queries if "FROM ac_versions" in q]
        self.assertEqual(len(version_queries), 1)
        self.assertIn("unnest($1::uuid[], $2::text[])", version_queries[0])
        self.assertIn("DISTINCT ON (v.record_id)", version_queries[0])
        # One scoped profile lookup for the entire set, never one per student.
        profiles = [q for _, q, _ in conn.queries if "FROM profiles" in q]
        self.assertEqual(len(profiles), 1)
        self.assertIn("ANY($1::bigint[])", profiles[0])
        self.assertEqual(len(conn.queries), 4)


class TestCreditExportsBatchingAndReadOnly(unittest.IsolatedAsyncioTestCase):
    async def test_readonly_xlsx_export_uses_repeatable_read_readonly_and_batches_all_lookups(
        self,
    ) -> None:
        admin = _make_user(
            user_id=500,
            roles=[SimpleNamespace(role="owner", scope_type="platform")],
        )
        campaign = _sample_campaign(1)
        rec_ids = [uuid4() for _ in range(20)]
        file_ids = [uuid4() for _ in range(20)]
        linked_ids = [uuid4() for _ in range(20)]

        raw_records = [
            {
                "id": rec_ids[i],
                "campaign_id": 1,
                "student_id": uuid4(),
                "user_id": 2000 + i,
                "name": f"Студент {i}",
                "educational_group": "ББИ-26-6-2",
                "department": "ИТКН",
                "kind": "achievement",
                "parent_id": None,
                "source": "student",
                "status": "approved",
                "version": 2,
                "data": {
                    "educational_group": "ББИ-26-6-2",
                    "file_ids": [str(file_ids[i])],
                    "file_categories": {str(file_ids[i]): "diploma"},
                },
                "campaign_title": "Осень 2026",
            }
            for i in range(20)
        ]
        linked_rows = [
            {
                "id": linked_ids[i],
                "parent_id": rec_ids[i],
                "source": "student",
                "status": "approved",
                "version": 1,
                "data": {"course": {"name": f"Курс {i}", "teacher": "Иванов"}},
            }
            for i in range(20)
        ]
        file_rows = [
            {
                "id": file_ids[i],
                "name": f"diploma_{i}.pdf",
                "category": "other",
                "sha256": "a" * 64,
                "extension": "pdf",
            }
            for i in range(20)
        ]

        persisted_snapshots: list[dict[str, Any]] = []

        def fetchrow(query: str, args: tuple[Any, ...]) -> Any:
            if "FROM ac_campaigns" in query:
                return campaign
            return None

        def fetch(query: str, args: tuple[Any, ...]) -> list[Any]:
            if "FROM ac_records r" in query and "JOIN ac_students" in query:
                return raw_records
            if "FROM ac_versions v" in query:
                return []
            if "SELECT DISTINCT ON (parent_id)" in query:
                return linked_rows
            if "FROM ac_files WHERE id = ANY" in query:
                return file_rows
            if "FROM ac_ai_recommendations" in query:
                return []
            return []

        def execute(query: str, args: tuple[Any, ...]) -> str:
            if "INSERT INTO ac_exports" in query:
                persisted_snapshots.append(json.loads(args[4]))
            return "INSERT 0 1"

        conn = _RecordingConnection(
            fetchrow_handler=fetchrow, fetch_handler=fetch, execute_handler=execute
        )
        svc = CreditService(_RecordingPool(conn, forbid_nested_acquire=True), owner_ids={500})

        res = await request_export(
            svc, admin, ExportRequest(campaign_id=1, format="xlsx")
        )

        self.assertEqual(res["count"], 20)
        # First transaction is repeatable_read + readonly=True; second writes ac_exports + audit.
        self.assertEqual(
            conn.transactions,
            [
                {"isolation": "repeatable_read", "readonly": True, "deferrable": False},
                {"isolation": None, "readonly": False, "deferrable": False},
            ],
        )
        # Zero row locks anywhere in read-only export!
        for _, sql, _ in conn.queries:
            self.assertNotIn("FOR UPDATE", sql.upper())
            self.assertNotIn("FOR SHARE", sql.upper())
        # Constant O(1) query count for 20 records (campaign, raw, published, linked,
        # linked_published, files, ai_recommendations, insert export, insert audit = 9).
        self.assertLessEqual(len(conn.queries), 10)
        snapshot = persisted_snapshots[0]
        self.assertEqual(len(snapshot["records"]), 20)
        self.assertEqual(snapshot["records"][0]["data"]["course"]["name"], "Курс 0")
        self.assertEqual(snapshot["records"][0]["files"][0]["category"], "diploma")

    async def test_docx_export_uses_for_share_campaign_and_batches_validation_and_finalize(
        self,
    ) -> None:
        admin = _make_user(
            user_id=500,
            roles=[SimpleNamespace(role="owner", scope_type="platform")],
        )
        campaign = _sample_campaign(1)
        course_id = uuid4()
        rec_ids = [uuid4() for _ in range(15)]
        parent_ids = [uuid4() for _ in range(15)]

        raw_subjects = [
            {
                "id": rec_ids[i],
                "campaign_id": 1,
                "student_id": uuid4(),
                "user_id": 3000 + i,
                "name": f"Студент {i}",
                "educational_group": "ББИ-26-6-2",
                "department": "ИТКН",
                "kind": "subject",
                "parent_id": parent_ids[i],
                "source": "student",
                "status": "approved",
                "version": 1,
                "data": {
                    "educational_group": "ББИ-26-6-2",
                    "course_id": str(course_id),
                    "course_version": 1,
                    "course": {
                        "name": "Алгоритмы",
                        "teacher": "Петров П.П.",
                        "benefit": "Отлично",
                        "restricted": i % 2 == 0,
                        "conditions": "Посещаемость",
                    },
                    "competition": {"event_type": "sport"},
                    "file_ids": [],
                },
                "campaign_title": "Осень 2026",
            }
            for i in range(15)
        ]

        def fetchrow(query: str, args: tuple[Any, ...]) -> Any:
            if "FROM ac_campaigns" in query:
                return campaign
            return None

        def fetch(query: str, args: tuple[Any, ...]) -> list[Any]:
            if "FROM ac_records r" in query and "JOIN ac_students" in query:
                return raw_subjects
            if "FROM ac_versions v" in query:
                return []
            if "FROM ac_records p LEFT JOIN ac_acm_checks" in query:
                return [{"id": pid, "status": "approved", "source": "student", "achievement_type": "victory"} for pid in parent_ids]
            if "FROM ac_catalog WHERE id = ANY" in query:
                return [{"id": course_id, "verified": True, "version": 1}]
            if "FROM ac_checks c" in query:
                return [
                    {"record_id": rec_ids[i], "version": 1}
                    for i in range(15)
                    if i % 2 == 0
                ]
            return []

        conn = _RecordingConnection(fetchrow_handler=fetchrow, fetch_handler=fetch)
        svc = CreditService(_RecordingPool(conn, forbid_nested_acquire=True), owner_ids={500})

        res = await request_export(
            svc, admin, ExportRequest(campaign_id=1, format="docx")
        )

        self.assertEqual(res["count"], 15)
        self.assertEqual(len(conn.transactions), 1)
        # Campaign uses FOR SHARE (not FOR UPDATE); subject records use FOR UPDATE OF r.
        campaign_sql = next(q for _, q, _ in conn.queries if "FROM ac_campaigns" in q)
        self.assertTrue(campaign_sql.endswith("FOR SHARE"))
        raw_sql = next(q for _, q, _ in conn.queries if "FROM ac_records r" in q)
        self.assertIn("FOR UPDATE OF r", raw_sql)
        # Single batched UPDATE for all 15 records.
        update_calls = [
            (q, a)
            for _, q, a in conn.queries
            if "UPDATE ac_records SET status='finalized'" in q
        ]
        self.assertEqual(len(update_calls), 1)
        self.assertIn("ANY($1::uuid[])", update_calls[0][0])
        self.assertEqual(len(update_calls[0][1][0]), 15)
        # Constant total query count regardless of N=15.
        self.assertLessEqual(len(conn.queries), 10)

    async def test_docx_export_rejects_unapproved_parent_before_finalizing(
        self,
    ) -> None:
        admin = _make_user(
            user_id=500,
            roles=[SimpleNamespace(role="owner", scope_type="platform")],
        )
        campaign = _sample_campaign(1)
        course_id = uuid4()
        rec_id = uuid4()
        parent_id = uuid4()

        def fetchrow(query: str, args: tuple[Any, ...]) -> Any:
            if "FROM ac_campaigns" in query:
                return campaign
            return None

        def fetch(query: str, args: tuple[Any, ...]) -> list[Any]:
            if "FROM ac_records r" in query and "JOIN ac_students" in query:
                return [
                    {
                        "id": rec_id,
                        "campaign_id": 1,
                        "student_id": uuid4(),
                        "user_id": 3000,
                        "name": "Студент",
                        "educational_group": "ББИ-26-6-2",
                        "department": "ИТКН",
                        "kind": "subject",
                        "parent_id": parent_id,
                        "source": "student",
                        "status": "approved",
                        "version": 1,
                        "data": {
                            "educational_group": "ББИ-26-6-2",
                            "course_id": str(course_id),
                            "course_version": 1,
                            "course": {"name": "Алгоритмы", "restricted": False},
                            "file_ids": [],
                        },
                        "campaign_title": "Осень 2026",
                    }
                ]
            if "FROM ac_records p LEFT JOIN ac_acm_checks" in query:
                return [{"id": parent_id, "status": "review"}]
            if "FROM ac_catalog WHERE id = ANY" in query:
                return [{"id": course_id, "verified": True, "version": 1}]
            return []

        conn = _RecordingConnection(fetchrow_handler=fetchrow, fetch_handler=fetch)
        svc = CreditService(_RecordingPool(conn), owner_ids={500})

        with self.assertRaises(CreditError):
            await request_export(
                svc, admin, ExportRequest(campaign_id=1, format="docx")
            )
        self.assertFalse(
            any("UPDATE ac_records" in q for _, q, _ in conn.queries)
        )


class TestCreditImportsBatching(unittest.IsolatedAsyncioTestCase):
    async def test_commit_batches_all_lookups_and_inserts_with_duplicates_and_merged_students(
        self,
    ) -> None:
        admin = _make_user(
            user_id=500,
            roles=[SimpleNamespace(role="owner", scope_type="platform")],
        )
        campaign = _sample_campaign(1)
        explicit_sid = uuid4()
        merged_target_sid = uuid4()
        existing_record_id = uuid4()
        existing_course_id = uuid4()

        rows: list[ImportRow] = [
            # Row 1: explicit student that was merged into merged_target_sid (has user_id=777)
            ImportRow(
                row_number=2,
                name="Иванов Иван",
                educational_group="ББИ-26-6-2",
                subject="Алгоритмы",
                teacher="Петров П.П.",
                student_id=explicit_sid,
            ),
            # Row 2: duplicate import_key of Row 1 inside the SAME batch -> must return existing
            ImportRow(
                row_number=3,
                name="Иванов Иван",
                educational_group="ББИ-26-6-2",
                subject="Алгоритмы",
                teacher="Петров П.П.",
                student_id=explicit_sid,
            ),
            # Row 3: already exists in DB by import_key -> must return existing
            ImportRow(
                row_number=4,
                name="Сидоров Сидор",
                educational_group="ББИ-26-6-2",
                subject="Матан",
                teacher="Смирнов С.С.",
                external_ref="already-in-db",
            ),
        ]
        # Add 27 unmatched rows including repeated students (different subjects).
        for i in range(27):
            rows.append(
                ImportRow(
                    row_number=5 + i,
                    name=f"Участник {i % 10}",
                    educational_group="ББИ-26-6-2",
                    subject=f"Предмет {i}",
                    teacher=f"Преподаватель {i % 5}",
                    external_ref=f"ext-{i % 10}",
                )
            )

        payload = ImportCommit(
            campaign_id=1,
            source="acm",
            list_name="Список ACM",
            source_sha256="a" * 64,
            rows=rows,
        )

        def fetchval(query: str, args: tuple[Any, ...]) -> Any:
            if "FROM ac_import_sources" in query:
                return 1
            return None

        def fetchrow(query: str, args: tuple[Any, ...]) -> Any:
            if "FROM ac_campaigns" in query:
                return campaign
            return None

        def fetch(query: str, args: tuple[Any, ...]) -> list[Any]:
            if "SELECT * FROM ac_students WHERE id = ANY" in query:
                ids = list(args[0])
                out: list[dict[str, Any]] = []
                for sid in ids:
                    if sid == explicit_sid:
                        out.append(
                            {
                                "id": explicit_sid,
                                "user_id": None,
                                "merged_into": merged_target_sid,
                                "name": "Иванов Иван",
                                "educational_group": "ББИ-26-6-2",
                            }
                        )
                    elif sid == merged_target_sid:
                        out.append(
                            {
                                "id": merged_target_sid,
                                "user_id": 777,
                                "merged_into": None,
                                "name": "Иванов Иван",
                                "educational_group": "ББИ-26-6-2",
                            }
                        )
                return out
            if "INSERT INTO ac_students" in query:
                ids, refs, names, groups = args
                # Deduplicated external_refs: must not have duplicates!
                self.assertEqual(len(refs), len(set(refs)))
                return [
                    {
                        "id": sid,
                        "external_ref": ref,
                        "user_id": None,
                        "merged_into": None,
                        "name": name,
                        "educational_group": grp,
                    }
                    for sid, ref, name, grp in zip(
                        ids, refs, names, groups, strict=True
                    )
                ]
            if "SELECT import_key, id FROM ac_records WHERE import_key = ANY" in query:
                matching = [k for k in args[0] if ":already-in-db:" in k]
                return [
                    {"import_key": k, "id": existing_record_id} for k in matching
                ]
            if "SELECT * FROM ac_catalog" in query:
                return [
                    {
                        "id": existing_course_id,
                        "canonical_key": "алгоритмы|петров п.п.",
                        "data": {"name": "Алгоритмы", "teacher": "Петров П.П."},
                    }
                ]
            if "INSERT INTO ac_catalog" in query:
                _, _, c_ids, c_keys, c_data = args
                return [
                    {"id": cid, "canonical_key": ckey, "data": json.loads(cdata)}
                    for cid, ckey, cdata in zip(
                        c_ids, c_keys, c_data, strict=True
                    )
                ]
            return []

        conn = _RecordingConnection(
            fetchrow_handler=fetchrow, fetchval_handler=fetchval, fetch_handler=fetch
        )
        svc = CreditService(_RecordingPool(conn, forbid_nested_acquire=True), owner_ids={500})

        result = await commit_import(svc, admin, payload)

        self.assertEqual(len(result), 30)
        # Row 1 created, Row 2 duplicate in same batch -> existing with same id, Row 3 -> existing from DB.
        self.assertEqual(result[0]["outcome"], "created")
        self.assertEqual(result[1]["outcome"], "existing")
        self.assertEqual(result[1]["id"], result[0]["id"])
        self.assertEqual(result[2], {"id": str(existing_record_id), "outcome": "existing"})
        created_count = sum(1 for item in result if item["outcome"] == "created")
        self.assertEqual(created_count, 28)

        # Campaign lock uses FOR SHARE.
        campaign_sql = next(q for _, q, _ in conn.queries if "FROM ac_campaigns" in q)
        self.assertTrue(campaign_sql.endswith("FOR SHARE"))

        # Constant O(1) DB calls instead of ~300 per-row queries!
        total_db_ops = len(conn.queries) + len(conn.executemany_calls)
        self.assertLessEqual(total_db_ops, 13)
        self.assertEqual(len(conn.executemany_calls), 4)
        self.assertIn("INSERT INTO ac_records", conn.executemany_calls[0][0])
        self.assertEqual(len(conn.executemany_calls[0][1]), 28)
        # Row 1 resolved through merged_into -> student_id is merged_target_sid.
        self.assertEqual(conn.executemany_calls[0][1][0][2], merged_target_sid)
        self.assertIn("INSERT INTO ac_versions", conn.executemany_calls[1][0])
        self.assertEqual(len(conn.executemany_calls[1][1]), 28)
        self.assertIn("INSERT INTO ac_audit", conn.executemany_calls[2][0])
        self.assertEqual(len(conn.executemany_calls[2][1]), 28)
        # Only merged_target_sid had a non-null user_id=777 -> 1 outbox notification.
        self.assertIn("INSERT INTO ac_outbox", conn.executemany_calls[3][0])
        self.assertEqual(len(conn.executemany_calls[3][1]), 1)
        self.assertEqual(conn.executemany_calls[3][1][0][1], 777)

    async def test_commit_raises_404_when_explicit_student_missing(self) -> None:
        admin = _make_user(
            user_id=500,
            roles=[SimpleNamespace(role="owner", scope_type="platform")],
        )
        conn = _RecordingConnection(
            fetchval_handler=lambda q, a: 1 if "ac_import_sources" in q else None,
            fetchrow_handler=lambda q, a: _sample_campaign(1) if "ac_campaigns" in q else None,
            fetch_handler=lambda q, a: [],
        )
        svc = CreditService(_RecordingPool(conn), owner_ids={500})
        payload = ImportCommit(
            campaign_id=1,
            source="acm",
            list_name="Список ACM",
            source_sha256="b" * 64,
            rows=[
                ImportRow(
                    row_number=2,
                    name="Иванов Иван",
                    educational_group="ББИ-26-6-2",
                    subject="Алгоритмы",
                    teacher="Петров П.П.",
                    student_id=uuid4(),
                )
            ],
        )
        with self.assertRaises(CreditError) as ctx:
            await commit_import(svc, admin, payload)
        self.assertEqual(ctx.exception.status, 404)


class TestNoNestedPoolAcquire(unittest.IsolatedAsyncioTestCase):
    async def test_poll_login_reuses_active_connection_without_nested_pool_acquire(
        self,
    ) -> None:
        def fetchrow(query: str, args: tuple[Any, ...]) -> Any:
            if "FROM ac_logins" in query:
                return {
                    "token_hash": "tok-hash",
                    "poll_hash": "poll-hash",
                    "user_id": 500,
                    "expires_at": datetime.now(timezone.utc) + timedelta(minutes=5),
                    "consumed_at": None,
                }
            if "FROM telegram_users AS tg" in query:
                return {
                    "id": 500,
                    "first_name": "Admin",
                    "last_name": None,
                    "username": "admin",
                    "language_code": "ru",
                    "is_premium": False,
                    "photo_url": None,
                    "is_admin": True,
                    "public_name": None,
                    "fio": "Админов Админ",
                    "educational_group": "ББИ-26-6-2",
                    "bio": None,
                    "communication_topics": [],
                    "looking_for": [],
                    "can_help_with": [],
                    "mentor": False,
                    "is_alumni": False,
                    "public_profile": False,
                    "public_profile_decided": False,
                    "public_achievements": True,
                    "consent_version": "v1",
                    "consent_accepted_at": datetime.now(timezone.utc),
                    "consent_source": "mini_app_onboarding",
                    "roles": [{"role": "owner", "scope_type": "platform", "scope_id": None}],
                    "legacy_rights": [],
                }
            return None

        conn = _RecordingConnection(fetchrow_handler=fetchrow)
        pool = _RecordingPool(conn, forbid_nested_acquire=True)
        svc = CreditService(pool, owner_ids={500})

        result = await poll_login(svc, "x" * 32)

        self.assertEqual(result["state"], "ready")
        self.assertIn("token", result)
        self.assertEqual(pool.acquire_count, 1)
        self.assertEqual(pool.max_active_acquires, 1)
        self.assertEqual(pool.pool_direct_calls, [])
        self.assertTrue(
            any("FROM telegram_users AS tg" in q for _, q, _ in conn.queries)
        )

    async def test_save_trial_subject_reuses_active_connection_without_nested_pool_acquire(
        self,
    ) -> None:
        user = _make_user(
            user_id=500,
            roles=[SimpleNamespace(role="owner", scope_type="platform")],
        )
        campaign = _sample_campaign(1)
        course_id = uuid4()
        parent_id = SelectionService.trial_id(500, 1, 0)

        def fetchrow(query: str, args: tuple[Any, ...]) -> Any:
            if "FROM ac_selection_trials" in query:
                return {
                    "user_id": 500,
                    "campaign_id": 1,
                    "generation": 1,
                    "choices": "[]",
                    "created_at": datetime.now(timezone.utc),
                }
            if "FROM ac_campaigns WHERE id=$1" in query:
                return campaign
            if "FROM ac_catalog" in query:
                return {
                    "id": course_id,
                    "campaign_id": 1,
                    "kind": "course",
                    "version": 1,
                    "verified": True,
                    "data": {
                        "name": "Алгоритмы",
                        "teacher": "Петров П.П.",
                        "benefit": "Отлично",
                        "restricted": False,
                        "conditions": "",
                        "groups": [],
                    },
                }
            return None

        def fetch(query: str, args: tuple[Any, ...]) -> list[Any]:
            if "FROM ac_campaigns ORDER BY id DESC" in query:
                return [campaign]
            return []

        conn = _RecordingConnection(fetchrow_handler=fetchrow, fetch_handler=fetch)
        pool = _RecordingPool(conn, forbid_nested_acquire=True)
        svc = CreditService(pool, owner_ids={500})
        selection = SelectionService(svc)

        payload = TrialSubjectSave(
            id=uuid4(),
            parent_id=parent_id,
            version=0,
            course_id=course_id,
            course_version=1,
            accepted_conditions=True,
            accepted_rules_version=1,
        )
        saved = await selection.save_trial_subject(user, payload)

        self.assertEqual(saved["kind"], "subject")
        self.assertEqual(saved["data"]["course"]["name"], "Алгоритмы")
        self.assertEqual(pool.acquire_count, 1)
        self.assertEqual(pool.max_active_acquires, 1)
        self.assertEqual(pool.pool_direct_calls, [])


class TestAuthorizeExportBatching(unittest.IsolatedAsyncioTestCase):
    async def test_authorize_export_batches_record_checks_with_single_require_staff(
        self,
    ) -> None:
        reviewer = _make_user(user_id=700)
        export_id = uuid4()
        rec_ids = [uuid4() for _ in range(25)]

        def fetchrow(query: str, args: tuple[Any, ...]) -> Any:
            if "FROM ac_access" in query:
                return {
                    "user_id": 700,
                    "role": "reviewer",
                    "all_students": False,
                    "groups": ["ББИ-26-6-2"],
                    "student_ids": [],
                    "departments": [],
                    "can_download": True,
                    "all_submissions": True,
                }
            if "FROM ac_exports" in query:
                return {
                    "id": export_id,
                    "campaign_id": 1,
                    "actor_id": 700,
                    "format": "zip",
                    "state": "ready",
                    "snapshot": {
                        "records": [{"id": str(rid)} for rid in rec_ids],
                    },
                }
            return None

        def fetch(query: str, args: tuple[Any, ...]) -> list[Any]:
            if "FROM community_role_assignments" in query:
                return []
            if "FROM ac_records r" in query:
                return [
                    {
                        "id": rid,
                        "student_id": uuid4(),
                        "status": "approved",
                        "user_id": 1000 + i,
                        "name": f"Студент {i}",
                        "educational_group": "ББИ-26-6-2",
                        "department": "ИТКН",
                    }
                    for i, rid in enumerate(rec_ids)
                ]
            return []

        conn = _RecordingConnection(fetchrow_handler=fetchrow, fetch_handler=fetch)
        svc = CreditService(_RecordingPool(conn))

        job = await authorize_export(svc, reviewer, export_id)

        self.assertEqual(job["id"], export_id)
        access_queries = [q for _, q, _ in conn.queries if "FROM ac_access" in q]
        record_queries = [q for _, q, _ in conn.queries if "FROM ac_records" in q]
        self.assertEqual(len(access_queries), 1)
        self.assertEqual(len(record_queries), 1)
        self.assertIn("r.id = ANY($1::uuid[])", record_queries[0])
        # Total queries: role_assignments + ac_access + ac_exports + 1 batched ac_records = 4 (not 77!).
        self.assertEqual(len(conn.queries), 4)

    async def test_authorize_export_enforces_scope_draft_and_reader_download_rules(
        self,
    ) -> None:
        reader = _make_user(user_id=701)
        export_id = uuid4()
        rec_id = uuid4()

        async def run_case(
            *,
            access_overrides: dict[str, Any] | None = None,
            export_format: str = "xlsx",
            db_records: list[dict[str, Any]] | None = None,
        ) -> None:
            access_row = {
                "user_id": 701,
                "role": "reader",
                "all_students": False,
                "groups": ["ББИ-26-6-2"],
                "student_ids": [],
                "departments": [],
                "can_download": False,
                "all_submissions": False,
                **(access_overrides or {}),
            }

            def fetchrow(query: str, args: tuple[Any, ...]) -> Any:
                if "FROM ac_access" in query:
                    return access_row
                if "FROM ac_exports" in query:
                    return {
                        "id": export_id,
                        "campaign_id": 1,
                        "actor_id": 701,
                        "format": export_format,
                        "state": "ready",
                        "snapshot": {"records": [{"id": str(rec_id)}]},
                    }
                return None

            def fetch(query: str, args: tuple[Any, ...]) -> list[Any]:
                if "FROM ac_records r" in query:
                    return list(db_records) if db_records is not None else []
                return []

            conn = _RecordingConnection(fetchrow_handler=fetchrow, fetch_handler=fetch)
            svc = CreditService(_RecordingPool(conn))
            await authorize_export(svc, reader, export_id)

        base_rec: dict[str, Any] = {
            "id": rec_id,
            "student_id": uuid4(),
            "status": "approved",
            "user_id": 1001,
            "name": "Студент",
            "educational_group": "ББИ-26-6-2",
            "department": "",
        }

        # Missing record -> 404.
        with self.assertRaises(CreditError) as ctx:
            await run_case(db_records=[])
        self.assertEqual(ctx.exception.status, 404)

        # Out-of-scope record -> 404.
        with self.assertRaises(CreditError) as ctx:
            await run_case(db_records=[{**base_rec, "educational_group": "ДРУГАЯ-1"}])
        self.assertEqual(ctx.exception.status, 404)

        # Draft record -> 404.
        with self.assertRaises(CreditError) as ctx:
            await run_case(db_records=[{**base_rec, "status": "draft"}])
        self.assertEqual(ctx.exception.status, 404)

        # Reader without all_submissions on review record -> 404.
        with self.assertRaises(CreditError) as ctx:
            await run_case(db_records=[{**base_rec, "status": "review"}])
        self.assertEqual(ctx.exception.status, 404)

        # Reader without can_download on zip export -> 403.
        with self.assertRaises(CreditError) as ctx:
            await run_case(export_format="zip", db_records=[base_rec])
        self.assertEqual(ctx.exception.status, 403)


class TestAnalyticsSummaryNoCartesianFanOut(unittest.IsolatedAsyncioTestCase):
    async def test_summary_event_rows_preaggregates_children_without_cartesian_joins(
        self,
    ) -> None:
        fetch_queries: list[str] = []

        def fetchrow(query: str, args: tuple[Any, ...]) -> dict[str, Any]:
            return {
                "known_users": 50,
                "active_users": 20,
                "planned": 10,
                "applications": 8,
                "approved": 6,
                "attended": 5,
                "awarded_points": 25,
                "unique_opens": 30,
                "event_views": 15,
                "participants_2_plus": 3,
                "spontaneous_attendance": 1,
                "checkin_attempts": 6,
                "checkin_failures": 1,
                "applicants_attended": 4,
                "approved_attended": 2,
                "meaningful_next_steps": 2,
                "freshness_at": None,
            }

        def fetch(query: str, args: tuple[Any, ...]) -> list[dict[str, Any]]:
            fetch_queries.append(query)
            if len(fetch_queries) == 1:
                return [
                    {
                        "event_id": 42,
                        "title": "ITAM Hack",
                        "activity_origin": "club",
                        "activity_type_id": 3,
                        "activity_type": "Хакатон",
                        "lead_club_id": 2,
                        "lead_club": "AI Club",
                        "participating_club_ids": [4, 5],
                        "partner_ids": [9],
                        "views": 120,
                        "planned": 40,
                        "applications": 35,
                        "approved": 30,
                        "attended": 24,
                        "no_show": 6,
                    }
                ]
            return []

        conn = _RecordingConnection(fetchrow_handler=fetchrow, fetch_handler=fetch)
        repo = PostgresAnalyticsRepository(_RecordingPool(conn))  # type: ignore[arg-type]

        summary = await repo.summary(community_id=1, campaign_id=7)

        self.assertEqual(summary.application_to_attendance_percent, 50.0)
        self.assertEqual(summary.confirmed_to_attendance_percent, 33.3)
        self.assertEqual(len(summary.events), 1)
        metric = summary.events[0]
        self.assertEqual(metric.event_id, 42)
        self.assertEqual(metric.views, 120)
        self.assertEqual(metric.planned, 40)
        self.assertEqual(metric.applications, 35)
        self.assertEqual(metric.approved, 30)
        self.assertEqual(metric.attended, 24)
        self.assertEqual(metric.no_show, 6)
        self.assertEqual(metric.participating_club_ids, [4, 5])
        self.assertEqual(metric.partner_ids, [9])

        event_sql = fetch_queries[0]
        # Verify each child table is pre-aggregated in its own CTE.
        for cte in (
            "selected_events AS",
            "selected_occurrences AS",
            "view_stats AS",
            "plan_stats AS",
            "application_stats AS",
            "attendance_stats AS",
        ):
            self.assertIn(cte, event_sql)

        # Verify no multi-child Cartesian LEFT JOIN fan-out in the outer query.
        outer_select = event_sql.rsplit("FROM selected_events AS event", 1)[1]
        for forbidden_join in (
            "LEFT JOIN event_occurrences",
            "LEFT JOIN event_plans",
            "LEFT JOIN event_applications",
            "LEFT JOIN attendance_records",
        ):
            self.assertNotIn(forbidden_join, outer_select)
        # Verify correlated analytics_events subquery in SELECT list is gone.
        self.assertNotIn("FROM analytics_events", outer_select)


class TestShowcaseTargetedUpdateRequest(unittest.IsolatedAsyncioTestCase):
    async def test_update_request_fetches_single_row_instead_of_full_list_requests(
        self,
    ) -> None:
        now_ts = datetime.now(timezone.utc)

        def execute(query: str, args: tuple[Any, ...]) -> str:
            return "UPDATE 1"

        def fetchrow(query: str, args: tuple[Any, ...]) -> dict[str, Any]:
            return {
                "id": 42,
                "mentor_id": 7,
                "mentor_name": "Ada",
                "mentor_telegram_user_id": 300,
                "mentor_telegram_username": "ada",
                "user_id": 200,
                "user_name": "Student",
                "user_username": "student",
                "goal": "Backend track",
                "context": "Python",
                "preferred_format": "Call",
                "status": "contacted",
                "admin_note": "",
                "handled_by": 1,
                "created_at": now_ts,
                "updated_at": now_ts,
                "manager_comment": "",
                "stage_history": json.dumps(
                    [
                        {
                            "id": 1,
                            "from_status": None,
                            "to_status": "submitted",
                            "entered_at": now_ts.isoformat(),
                            "exited_at": now_ts.isoformat(),
                        }
                    ]
                ),
                "stage_history_complete": True,
            }

        conn = _RecordingConnection(execute_handler=execute, fetchrow_handler=fetchrow)
        repo = PostgresShowcaseRepository(_RecordingPool(conn))  # type: ignore[arg-type]

        updated = await repo.update_request(
            42,
            MentorshipRequestUpdate(status="contacted"),
            actor_id=1,
        )

        self.assertIsNotNone(updated)
        assert updated is not None
        self.assertEqual(updated.id, 42)
        self.assertEqual(updated.status, "contacted")
        self.assertEqual(len(updated.stage_history), 1)
        # Full list_requests() (pool.fetch) must NOT be called.
        fetch_calls = [q for op, q, _ in conn.queries if op == "fetch"]
        self.assertEqual(fetch_calls, [])
        fetchrow_calls = [(q, a) for op, q, a in conn.queries if op == "fetchrow"]
        self.assertEqual(len(fetchrow_calls), 1)
        self.assertIn("WHERE request.id = $1", fetchrow_calls[0][0])
        self.assertEqual(fetchrow_calls[0][1], (42,))

    async def test_update_request_returns_none_without_fetching_when_missing(
        self,
    ) -> None:
        conn = _RecordingConnection(execute_handler=lambda q, a: "UPDATE 0")
        repo = PostgresShowcaseRepository(_RecordingPool(conn))  # type: ignore[arg-type]

        updated = await repo.update_request(
            999,
            MentorshipRequestUpdate(status="contacted"),
            actor_id=1,
        )

        self.assertIsNone(updated)
        self.assertEqual(
            [op for op, _, _ in conn.queries if op in ("fetch", "fetchrow")],
            [],
        )


if __name__ == "__main__":
    unittest.main()
