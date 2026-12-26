from __future__ import annotations

import os
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from academic_credit.service import CreditError, CreditService
from repositories.community.consents import PostgresPersonalDataConsentRepository
from repositories.users.models import TelegramUser, UserProfile
from repositories.users.postgres import UserRepositoryPostgres
from services.broadcasts import BroadcastService
from services.scheduler import PersistentScheduler
from utils.stats import users_table


class _FakeConn:
    def __init__(self, *, fetch_rows=None, fetchrow_val=None, fetchval_val=None):
        self.fetch = AsyncMock(return_value=fetch_rows or [])
        self.fetchrow = AsyncMock(return_value=fetchrow_val)
        self.fetchval = AsyncMock(return_value=fetchval_val)
        self.execute = AsyncMock()
        self.executemany = AsyncMock()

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


# --- H-03 & M-1: academic_credit functional tests ---

@pytest.mark.asyncio
async def test_ac_env_owner_gets_admin_access() -> None:
    service = CreditService(_FakePool(_FakeConn()), owner_ids={100})
    user = SimpleNamespace(id=100, roles=[])
    access = await service.access(user)
    assert access is not None
    assert access["role"] == "administrator"
    assert access["owner"] is True


@pytest.mark.asyncio
async def test_ac_db_owner_with_empty_roles_list_gets_admin_access() -> None:
    conn = _FakeConn(fetch_rows=[{"role": "owner", "scope_type": "platform"}])
    service = CreditService(_FakePool(conn), owner_ids=set())
    user = SimpleNamespace(id=200, roles=[])
    access = await service.access(user)
    assert access is not None
    assert access["role"] == "administrator"
    assert access["owner"] is True


@pytest.mark.asyncio
async def test_ac_db_external_consultant_with_empty_roles_is_blocked() -> None:
    conn = _FakeConn(fetch_rows=[{"role": "external_consultant", "scope_type": "platform"}])
    service = CreditService(_FakePool(conn), owner_ids={300})
    user = SimpleNamespace(id=300, roles=[])
    assert await service.access(user) is None


@pytest.mark.asyncio
async def test_ac_external_consultant_in_roles_is_blocked() -> None:
    service = CreditService(_FakePool(_FakeConn()), owner_ids={301})
    user = SimpleNamespace(
        id=301,
        roles=[SimpleNamespace(role="external_consultant", scope_type="platform")],
    )
    assert await service.access(user) is None


@pytest.mark.asyncio
async def test_ac_require_staff_rejects_student_and_non_admin() -> None:
    conn = _FakeConn(fetch_rows=[], fetchrow_val=None)
    service = CreditService(_FakePool(conn))
    student = SimpleNamespace(id=400, roles=[])
    with pytest.raises(CreditError) as exc_info:
        await service.require_staff(student)
    assert exc_info.value.status == 403

    reviewer_conn = _FakeConn(
        fetch_rows=[],
        fetchrow_val={"user_id": 401, "role": "reviewer", "all_students": True},
    )
    reviewer_service = CreditService(_FakePool(reviewer_conn))
    reviewer = SimpleNamespace(id=401, roles=[])
    assert (await reviewer_service.require_staff(reviewer))["role"] == "reviewer"
    with pytest.raises(CreditError) as admin_exc:
        await reviewer_service.require_staff(reviewer, admin=True)
    assert admin_exc.value.status == 403


def test_ac_in_scope_checks_admin_group_department_and_student_id() -> None:
    student = {"student_id": 55, "educational_group": "БИВТ-24-1", "department": "ИТКН"}
    base = {"role": "reviewer", "all_students": False, "student_ids": [], "groups": [], "departments": []}
    assert CreditService.in_scope(base, student) is False
    assert CreditService.in_scope({**base, "role": "administrator"}, student) is True
    assert CreditService.in_scope({**base, "all_students": True}, student) is True
    assert CreditService.in_scope({**base, "student_ids": [55]}, student) is True
    assert CreditService.in_scope({**base, "groups": ["БИВТ-24-1"]}, student) is True
    assert CreditService.in_scope({**base, "departments": ["ИТКН"]}, student) is True


@pytest.mark.asyncio
async def test_ac_authorize_allows_student_own_draft_but_hides_from_staff() -> None:
    conn = _FakeConn(
        fetch_rows=[],
        fetchrow_val={
            "user_id": 500,
            "role": "reader",
            "all_students": True,
            "student_ids": [],
            "groups": [],
            "departments": [],
            "all_submissions": False,
            "can_download": False,
        },
    )
    service = CreditService(_FakePool(conn))
    draft = {"user_id": 777, "student_id": 1, "educational_group": "БИВТ-24-1", "status": "draft"}
    student = SimpleNamespace(id=777, roles=[])
    assert await service.authorize(student, draft) is None

    reader = SimpleNamespace(id=500, roles=[])
    with pytest.raises(CreditError) as draft_exc:
        await service.authorize(reader, draft, staff=True)
    assert draft_exc.value.status == 404

    approved = {**draft, "status": "approved"}
    with pytest.raises(CreditError) as dl_exc:
        await service.authorize(reader, approved, staff=True, download=True)
    assert dl_exc.value.status == 403


# --- H-04: 152-FZ consent revocation ---

@pytest.mark.asyncio
async def test_h04_consent_revoke_updates_revoked_at_and_returns_unaccepted() -> None:
    conn = _FakeConn(fetchrow_val=None)
    repo = PostgresPersonalDataConsentRepository(_FakePool(conn))
    status = await repo.revoke(user_id=9001)
    assert status.accepted is False
    assert conn.execute.await_count == 3
    executed_sql = [call.args[0] for call in conn.execute.await_args_list]
    assert any("SET revoked_at = CURRENT_TIMESTAMP" in sql for sql in executed_sql)
    assert any("UPDATE profiles" in sql and "public_profile = FALSE" in sql for sql in executed_sql)
    assert any("INSERT INTO admin_audit_log" in sql for sql in executed_sql)


# --- H-07: Broadcast worker gather resilience & 300s stale lease ---

def test_h07_scheduler_default_stale_lease_is_300s() -> None:
    scheduler = PersistentScheduler(
        jobs=SimpleNamespace(),
        users=SimpleNamespace(),
        coworking=SimpleNamespace(),
        bot=SimpleNamespace(),
    )
    assert scheduler.stale_after_seconds == 300.0


@pytest.mark.asyncio
async def test_h07_broadcast_batch_survives_single_unexpected_delivery_error() -> None:
    delivered = []
    repo = SimpleNamespace(
        get=AsyncMock(
            return_value=SimpleNamespace(
                id="bc-1",
                status="running",
                audience="all",
                message="Hello",
                disable_notification=False,
                created_by=1,
                action_url=None,
                action_label=None,
                alumni_relevant=False,
                recipient_ids=None,
                filters=None,
                community_id=1,
                club_id=None,
                event_id=None,
            )
        ),
        claim_deliveries=AsyncMock(side_effect=[[SimpleNamespace(id=1), SimpleNamespace(id=2)], []]),
        seed_deliveries=AsyncMock(),
        start=AsyncMock(return_value=True),
        mark_running=AsyncMock(),
        ensure_deliveries=AsyncMock(),
        get_broadcast_scope=AsyncMock(return_value=None),
        finish=AsyncMock(return_value=(1, 1)),
        recipient_unavailable_count=AsyncMock(return_value=0),
    )
    audit = SimpleNamespace(record=AsyncMock())
    service = BroadcastService(repository=repo, users=SimpleNamespace(get_broadcast_users=AsyncMock(return_value=[1, 2])), bot=SimpleNamespace(), audit=audit)

    async def fake_deliver(broadcast_id, delivery, *args, **kwargs):
        if delivery.id == 1:
            raise RuntimeError("boom")
        delivered.append(delivery.id)

    service._deliver = fake_deliver  # type: ignore[method-assign]
    await service._execute("bc-1")
    assert delivered == [2]
    repo.finish.assert_awaited_once()


# --- H-09: use_invite_code blocks external_consultant ---

@pytest.mark.asyncio
async def test_h09_use_invite_code_rejects_external_consultant() -> None:
    conn = _FakeConn(
        fetchrow_val={"admin_id": 10, "activated_at": None, "expired": False, "rights_ids": [1]},
        fetchval_val=True,
    )
    repo = UserRepositoryPostgres(_FakePool(conn))
    with pytest.raises(ValueError, match="внешнего консультанта"):
        await repo.use_invite_code(user_id=555, code="INV-123")
    conn.execute.assert_not_awaited()


# --- M-3: stats.users_table handles is_alumni & public_name ---

@pytest.mark.asyncio
async def test_m3_stats_users_table_exports_profile_with_alumni_and_public_name() -> None:
    user = TelegramUser(
        timestamp=datetime(2026, 12, 18, tzinfo=timezone.utc),
        tg_id=42,
        first_name="Ivan",
        last_name="Petrov",
        username="ipetrov",
        language_code="ru",
        is_premium=False,
        is_admin=False,
        profile=UserProfile(
            fio="Иван Петров",
            email="ivan@edu.misis.ru",
            is_alumni=True,
            public_name="Иван П.",
        ),
    )
    filename = await users_table(admin_id=1, users=[user])
    try:
        content = open(filename, encoding="utf-8-sig").read()
        assert "is_alumni" in content
        assert "public_name" in content
        assert "Иван П." in content
    finally:
        if os.path.exists(filename):
            os.remove(filename)
