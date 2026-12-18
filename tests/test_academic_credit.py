"""Unit and security tests for src/academic_credit."""

from __future__ import annotations

import unittest
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

from pydantic import ValidationError

from academic_credit.models import (
    Campaign,
    Catalog,
    CreditError,
    Gate,
    Member,
    http_url,
    key,
    late_days,
)
from academic_credit.service import CreditService


class FakeTransaction:
    async def __aenter__(self) -> FakeTransaction:
        return self

    async def __aexit__(self, exc_type, exc, tb) -> bool:
        return False


class FakeConnection:
    """In-memory stand-in for an asyncpg connection."""

    def __init__(
        self,
        *,
        fetchrow_handler=None,
        fetchval_handler=None,
        fetch_handler=None,
        execute_handler=None,
    ) -> None:
        self._fetchrow_handler = fetchrow_handler
        self._fetchval_handler = fetchval_handler
        self._fetch_handler = fetch_handler
        self._execute_handler = execute_handler
        self.queries: list[tuple[str, str, tuple[Any, ...]]] = []

    def transaction(self) -> FakeTransaction:
        return FakeTransaction()

    async def fetchrow(self, query: str, *args: Any) -> Any:
        self.queries.append(("fetchrow", query, args))
        if self._fetchrow_handler is not None:
            return self._fetchrow_handler(query, args)
        return None

    async def fetchval(self, query: str, *args: Any) -> Any:
        self.queries.append(("fetchval", query, args))
        if self._fetchval_handler is not None:
            return self._fetchval_handler(query, args)
        return None

    async def fetch(self, query: str, *args: Any) -> list[Any]:
        self.queries.append(("fetch", query, args))
        if self._fetch_handler is not None:
            return self._fetch_handler(query, args)
        return []

    async def execute(self, query: str, *args: Any) -> str:
        self.queries.append(("execute", query, args))
        if self._execute_handler is not None:
            return self._execute_handler(query, args)
        return "OK"


class FakeAcquire:
    def __init__(self, conn: FakeConnection) -> None:
        self._conn = conn

    async def __aenter__(self) -> FakeConnection:
        return self._conn

    async def __aexit__(self, exc_type, exc, tb) -> bool:
        return False


class FakePool:
    def __init__(self, conn: FakeConnection) -> None:
        self.conn = conn

    def acquire(self) -> FakeAcquire:
        return FakeAcquire(self.conn)


def _make_user(
    *,
    user_id: int = 1001,
    roles: list[SimpleNamespace] | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        id=user_id,
        roles=list(roles) if roles is not None else [],
    )


class TestKeyNormalization(unittest.TestCase):
    def test_key_normalizes_yo_and_casefold(self) -> None:
        self.assertEqual(key("Ёжик и Счёт"), "ежик и счет")
        self.assertEqual(key("ОБЩАЯ АЛГЕБРА"), "общая алгебра")

    def test_key_collapses_whitespace(self) -> None:
        self.assertEqual(
            key("  Алгоритмы\tи   структуры\nданных  "),
            "алгоритмы и структуры данных",
        )
        self.assertEqual(key("   "), "")


class TestLateDays(unittest.TestCase):
    def test_late_days_on_time_within_7_days_moscow(self) -> None:
        submitted = datetime(2026, 12, 17, 20, 59, tzinfo=timezone.utc)
        self.assertEqual(late_days("2026-12-10", submitted), 0)

    def test_late_days_crosses_moscow_midnight_after_7_days(self) -> None:
        submitted = datetime(2026, 12, 17, 21, 0, tzinfo=timezone.utc)
        self.assertEqual(late_days("2026-12-10", submitted), 1)

    def test_late_days_multiple_days_late(self) -> None:
        submitted = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
        self.assertEqual(late_days("2026-12-10", submitted), 3)


class TestHttpUrl(unittest.TestCase):
    def test_http_url_accepts_valid_https_and_http(self) -> None:
        self.assertEqual(
            http_url("https://misis.ru/news?id=1"),
            "https://misis.ru/news?id=1",
        )
        self.assertEqual(
            http_url("http://example.org/contest"),
            "http://example.org/contest",
        )

    def test_http_url_rejects_loopback_and_localhost(self) -> None:
        for bad in (
            "http://localhost/admin",
            "https://localhost:8000/test",
            "http://127.0.0.1/internal",
            "http://127.0.0.1:8080/health",
            "http://[::1]/secret",
        ):
            with self.subTest(url=bad):
                with self.assertRaises((ValueError, CreditError)):
                    http_url(bad)

    def test_http_url_rejects_disallowed_schemes(self) -> None:
        for bad in (
            "ftp://example.com/archive.zip",
            "javascript:alert(1)",
            "file:///etc/passwd",
        ):
            with self.subTest(url=bad):
                with self.assertRaises((ValueError, CreditError)):
                    http_url(bad)

    def test_http_url_rejects_userinfo_and_newlines(self) -> None:
        for bad in (
            "https://user:pass@example.com/path",
            "https://example.com/a\nb",
            "https://example.com/a\rb",
        ):
            with self.subTest(url=bad):
                with self.assertRaises((ValueError, CreditError)):
                    http_url(bad)


class TestCampaignValidator(unittest.TestCase):
    def test_campaign_rejects_ends_before_starts(self) -> None:
        with self.assertRaises(ValidationError):
            Campaign(
                title="Осень 2026",
                starts_on=date(2026, 12, 20),
                ends_on=date(2026, 12, 10),
                accepting=False,
                rules="Правила подачи заявок на перезачет.",
                members=[],
            )

    def test_campaign_rejects_duplicate_member(self) -> None:
        member_a = Member(user_id=101, achievements=True, subjects=True)
        member_b = Member(user_id=101, achievements=False, subjects=True)
        with self.assertRaises(ValidationError):
            Campaign(
                title="Осень 2026",
                starts_on=date(2026, 12, 1),
                ends_on=date(2026, 12, 31),
                accepting=False,
                rules="Правила подачи заявок на перезачет.",
                members=[member_a, member_b],
            )

    def test_campaign_rejects_accepting_without_achievement_reviewer(self) -> None:
        member = Member(user_id=202, achievements=False, subjects=True)
        with self.assertRaises(ValidationError):
            Campaign(
                title="Осень 2026",
                starts_on=date(2026, 12, 1),
                ends_on=date(2026, 12, 31),
                accepting=True,
                rules="Правила подачи заявок на перезачет.",
                members=[member],
            )


class TestGateValidator(unittest.TestCase):
    def test_gate_rejects_naive_datetime(self) -> None:
        future_open = datetime.now() + timedelta(days=2)
        future_close = future_open + timedelta(days=5)
        with self.assertRaises(ValidationError):
            Gate(version=1, action="schedule", opens_at=future_open, closes_at=future_close)

    def test_gate_rejects_schedule_in_past(self) -> None:
        past_open = datetime.now(timezone.utc) - timedelta(days=5)
        past_close = datetime.now(timezone.utc) - timedelta(days=1)
        with self.assertRaises(ValidationError):
            Gate(version=1, action="schedule", opens_at=past_open, closes_at=past_close)

    def test_gate_rejects_closes_at_not_after_opens_at(self) -> None:
        future = datetime.now(timezone.utc) + timedelta(days=3)
        with self.assertRaises(ValidationError):
            Gate(version=1, action="schedule", opens_at=future, closes_at=future)
        with self.assertRaises(ValidationError):
            Gate(
                version=1,
                action="schedule",
                opens_at=future,
                closes_at=future - timedelta(hours=1),
            )


class TestCatalogValidator(unittest.TestCase):
    def test_catalog_rejects_restricted_without_conditions(self) -> None:
        with self.assertRaises(ValidationError):
            Catalog(
                name="ICPC Regional",
                held_on="2026-11-15",
                restricted=True,
                conditions="",
            )

    def test_catalog_rejects_invalid_website(self) -> None:
        with self.assertRaises(ValidationError):
            Catalog(
                name="ICPC Regional",
                held_on="2026-11-15",
                website="javascript:alert(1)",
            )


class TestCreditServiceAccess(unittest.IsolatedAsyncioTestCase):
    async def test_access_grants_owner_from_owner_ids(self) -> None:
        conn = FakeConnection()
        svc = CreditService(FakePool(conn), owner_ids={42})
        user = _make_user(user_id=42, roles=[])

        role = await svc.access(user, conn)
        self.assertIsNotNone(role)
        self.assertEqual(role["role"], "administrator")
        self.assertTrue(role["owner"])

    async def test_access_grants_db_platform_owner_when_roles_empty(self) -> None:
        def fetch_handler(query: str, args: tuple[Any, ...]):
            if "community_role_assignments" in query:
                return [{"role": "owner", "scope_type": "platform"}]
            return []

        conn = FakeConnection(fetch_handler=fetch_handler)
        svc = CreditService(FakePool(conn), owner_ids=set())
        user = _make_user(user_id=77, roles=[])

        role = await svc.access(user, conn)
        self.assertIsNotNone(role)
        self.assertEqual(role["role"], "administrator")

    async def test_access_external_consultant_fail_closed_returns_none(self) -> None:
        def fetchrow(query: str, args: tuple[Any, ...]):
            if "ac_access" in query:
                return {"user_id": 88, "role": "administrator"}
            return None

        conn = FakeConnection(fetchrow_handler=fetchrow)
        svc = CreditService(FakePool(conn), owner_ids={88})
        user = _make_user(
            user_id=88,
            roles=[SimpleNamespace(role="external_consultant", scope_type="platform")],
        )

        role = await svc.access(user, conn)
        self.assertIsNone(role)

    async def test_access_falls_back_to_ac_access_table(self) -> None:
        def fetchrow(query: str, args: tuple[Any, ...]):
            if "ac_access" in query:
                return {"user_id": 99, "role": "reviewer"}
            return None

        conn = FakeConnection(fetchrow_handler=fetchrow)
        svc = CreditService(FakePool(conn), owner_ids=set())
        user = _make_user(user_id=99, roles=[])

        role = await svc.access(user, conn)
        self.assertIsNotNone(role)
        self.assertEqual(role["role"], "reviewer")


class TestCreditServiceSaveCatalog(unittest.IsolatedAsyncioTestCase):
    async def test_save_catalog_rejects_invalid_kind_422(self) -> None:
        conn = FakeConnection()
        svc = CreditService(FakePool(conn))
        payload = Catalog(name="Hackathon", held_on="2026-12-01")

        with self.assertRaises(CreditError) as ctx:
            await svc.save_catalog(_make_user(), 1, "invalid_kind", payload)
        self.assertEqual(ctx.exception.status, 422)

    async def test_save_catalog_rejects_course_without_teacher_422(self) -> None:
        conn = FakeConnection()
        svc = CreditService(FakePool(conn))
        payload = Catalog(name="Алгоритмы", teacher="", held_on="2026-12-01")

        with self.assertRaises(CreditError) as ctx:
            await svc.save_catalog(_make_user(), 1, "course", payload)
        self.assertEqual(ctx.exception.status, 422)

    async def test_save_catalog_strips_website_for_non_staff_unverified(self) -> None:
        def fetchrow(query: str, args: tuple[Any, ...]):
            return {"id": 10, "campaign_id": 1, "kind": "competition", "verified": False}

        conn = FakeConnection(fetchrow_handler=fetchrow)
        svc = CreditService(FakePool(conn))
        svc.campaign = AsyncMock(return_value={"id": 1})
        svc.access = AsyncMock(return_value=None)
        svc.audit = AsyncMock()

        payload = Catalog(
            name="Student Olympiad",
            held_on="2026-12-01",
            website="https://evil-phishing.example/login",
        )
        await svc.save_catalog(_make_user(user_id=500), 1, "competition", payload)

        serialized_args = " ".join(
            str(arg) for _, _, args in conn.queries for arg in args
        )
        self.assertNotIn("evil-phishing.example", serialized_args)

    async def test_save_catalog_preserves_website_for_staff(self) -> None:
        def fetchrow(query: str, args: tuple[Any, ...]):
            return {"id": 11, "campaign_id": 1, "kind": "competition", "verified": False}

        conn = FakeConnection(fetchrow_handler=fetchrow)
        svc = CreditService(FakePool(conn))
        svc.campaign = AsyncMock(return_value={"id": 1})
        svc.access = AsyncMock(return_value={"role": "reviewer"})
        svc.audit = AsyncMock()

        payload = Catalog(
            name="Official Olympiad",
            held_on="2026-12-01",
            website="https://official.misis.ru/olympiad",
        )
        await svc.save_catalog(_make_user(user_id=501), 1, "competition", payload)

        serialized_args = " ".join(
            str(arg) for _, _, args in conn.queries for arg in args
        )
        self.assertIn("https://official.misis.ru/olympiad", serialized_args)


if __name__ == "__main__":
    unittest.main()
