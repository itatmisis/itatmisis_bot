from __future__ import annotations

import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

from academic_credit.catalog_match import (
    catalog_canonical_key,
    find_similar_catalog_items,
    normalize_teacher_key,
    teachers_match,
)
from academic_credit.models import Catalog, CreditError
from academic_credit.service import CreditService


def _user(user_id: int = 100, roles: list | None = None):
    return SimpleNamespace(id=user_id, roles=roles or [])


def _admin(user_id: int = 1):
    return _user(user_id=user_id, roles=[SimpleNamespace(role="owner", scope_type="platform")])


class _Tx:
    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


class _Acquire:
    def __init__(self, db):
        self._db = db

    async def __aenter__(self):
        return self._db

    async def __aexit__(self, exc_type, exc, tb):
        return False


class TestCatalogNormalizationAndFuzzy(unittest.TestCase):
    def test_teacher_key_order_invariant(self) -> None:
        self.assertEqual(
            normalize_teacher_key("Полевой Дмитрий Валерьевич"),
            normalize_teacher_key("Дмитрий Валерьевич Полевой"),
        )
        self.assertEqual(
            normalize_teacher_key("Крынецкая Г. С."),
            normalize_teacher_key("Г. С. Крынецкая"),
        )
        self.assertEqual(
            catalog_canonical_key("course", "Программирование и алгоритмизация", "Полевой Дмитрий Валерьевич"),
            catalog_canonical_key("course", "Программирование и алгоритмизация", "Дмитрий Валерьевич Полевой"),
        )

    def test_teachers_match_full_and_initials(self) -> None:
        self.assertTrue(teachers_match("Крынецкая Галина Сергеевна", "Крынецкая Г. С."))
        self.assertTrue(teachers_match("Крынецкая Г.С.", "Галина Сергеевна Крынецкая"))
        self.assertTrue(teachers_match("Полевой Дмитрий Валерьевич", "Дмитрий Валерьевич Полевой"))
        self.assertFalse(teachers_match("Крынецкая Ольга Петровна", "Крынецкая Г. С."))
        self.assertFalse(teachers_match("Иванов Иван Иванович", "Петров Пётр Петрович"))

    def test_catalog_aliases_cleaned_and_deduplicated(self) -> None:
        c = Catalog(
            name="Вычислительные машины и сети",
            teacher="Крынецкая Г. С.",
            aliases=["  ВМСиС ", "вмсис", "", "Вычислительные машины, сети и системы"],
        )
        self.assertEqual(c.aliases, ["ВМСиС", "Вычислительные машины, сети и системы"])

    def test_fuzzy_finds_verified_restricted_before_unverified_duplicate(self) -> None:
        verified_id = str(uuid4())
        unverified_id = str(uuid4())
        other_id = str(uuid4())
        items = [
            {
                "id": unverified_id,
                "verified": False,
                "data": {
                    "name": "Вычислительные машины, сети и системы",
                    "teacher": "Крынецкая Галина Сергеевна",
                    "restricted": False,
                    "aliases": [],
                },
            },
            {
                "id": verified_id,
                "verified": True,
                "data": {
                    "name": "Вычислительные машины и сети",
                    "teacher": "Крынецкая Г. С.",
                    "restricted": True,
                    "conditions": ">=40% БРС и >40% посещаемости",
                    "aliases": ["ВМСиС"],
                },
            },
            {
                "id": other_id,
                "verified": True,
                "data": {
                    "name": "История России",
                    "teacher": "Булатов И. А.",
                    "restricted": False,
                    "aliases": [],
                },
            },
        ]

        # Query with full curriculum name + full FIO
        hits = find_similar_catalog_items(
            items, "course", name="Вычислительные машины, сети и системы", teacher="Крынецкая Галина Сергеевна"
        )
        self.assertTrue(len(hits) >= 1)
        self.assertEqual(hits[0]["item"]["id"], verified_id)

        # Query with acronym alias "ВМСиС"
        acronym_hits = find_similar_catalog_items(items, "course", name="ВМСиС")
        self.assertGreaterEqual(len(acronym_hits), 1)
        self.assertEqual(acronym_hits[0]["item"]["id"], verified_id)

        # Unrelated query returns nothing
        self.assertEqual(find_similar_catalog_items(items, "course", name="Философия", teacher="Сидоров А. А."), [])


class TestCatalogServiceDedupAndMerge(unittest.IsolatedAsyncioTestCase):
    async def test_list_catalog_orders_verified_first(self) -> None:
        pool = SimpleNamespace(fetch=AsyncMock(return_value=[]))
        svc = CreditService(pool)
        await svc.list_catalog(_user(), 1, "course")
        query = pool.fetch.call_args[0][0]
        self.assertIn("ORDER BY verified DESC", query)

    async def test_save_catalog_student_matches_verified_alias_without_creating_duplicate(self) -> None:
        verified_id = uuid4()
        verified_row = {
            "id": verified_id,
            "campaign_id": 1,
            "kind": "course",
            "canonical_key": "вычислительные машины и сети|крынецкая г с",
            "verified": True,
            "version": 2,
            "data": {
                "name": "Вычислительные машины и сети",
                "teacher": "Крынецкая Г. С.",
                "restricted": True,
                "conditions": ">=40% БРС",
                "aliases": ["Вычислительные машины, сети и системы", "ВМСиС"],
            },
        }
        db = SimpleNamespace(
            transaction=lambda: _Tx(),
            fetch=AsyncMock(return_value=[verified_row]),
            fetchrow=AsyncMock(return_value=None),
            execute=AsyncMock(),
        )
        pool = SimpleNamespace(acquire=lambda: _Acquire(db))
        svc = CreditService(pool)
        svc.campaign = AsyncMock(return_value={"id": 1})  # type: ignore[method-assign]
        svc.access = AsyncMock(return_value=None)  # type: ignore[method-assign]

        result = await svc.save_catalog(
            _user(user_id=500),
            1,
            "course",
            Catalog(name="Вычислительные машины, сети и системы", teacher="Крынецкая Галина Сергеевна"),
            verified=False,
        )
        self.assertEqual(result["id"], verified_id)
        self.assertTrue(result["verified"])
        db.fetchrow.assert_not_awaited()

    async def test_merge_catalog_relinks_records_adds_alias_and_invalidates_restricted(self) -> None:
        source_id = uuid4()
        target_id = uuid4()
        rec_id = uuid4()
        student_id = uuid4()

        source_row = {
            "id": source_id,
            "campaign_id": 1,
            "kind": "course",
            "verified": False,
            "version": 1,
            "data": {
                "name": "Вычислительные машины, сети и системы",
                "teacher": "Крынецкая Галина Сергеевна",
                "restricted": False,
                "aliases": ["ВМСиС"],
            },
        }
        target_row = {
            "id": target_id,
            "campaign_id": 1,
            "kind": "course",
            "verified": True,
            "version": 3,
            "data": {
                "name": "Вычислительные машины и сети",
                "teacher": "Крынецкая Г. С.",
                "restricted": True,
                "conditions": ">=40% БРС",
                "aliases": [],
            },
        }
        subject_rec = {
            "id": rec_id,
            "campaign_id": 1,
            "student_id": student_id,
            "kind": "subject",
            "status": "review",
            "version": 1,
            "data": {
                "course_id": str(source_id),
                "course": source_row["data"],
                "course_version": 1,
            },
        }

        updated_target_holder: dict = {}

        async def fake_fetchrow(query: str, *args):
            if "SELECT id FROM ac_catalog" in query:
                return {"id": args[0]}
            if "SELECT * FROM ac_catalog" in query:
                return source_row if args[0] == source_id else target_row
            if "UPDATE ac_catalog SET data=$2::jsonb" in query:
                updated_target_holder["data"] = json.loads(args[1])
                return {**target_row, "data": updated_target_holder["data"]}
            return None

        async def fake_fetch(query: str, *args):
            if "data->>'course_id'=$2" in query:
                return [subject_rec]
            if "data->>'proposed_course_id'=$2" in query:
                return []
            return []

        db = SimpleNamespace(
            transaction=lambda: _Tx(),
            fetchrow=AsyncMock(side_effect=fake_fetchrow),
            fetch=AsyncMock(side_effect=fake_fetch),
            fetchval=AsyncMock(return_value=None),
            execute=AsyncMock(),
        )
        pool = SimpleNamespace(acquire=lambda: _Acquire(db))
        svc = CreditService(pool, owner_ids={1})
        svc.campaign = AsyncMock(return_value={"id": 1})  # type: ignore[method-assign]
        svc.record = AsyncMock(return_value=subject_rec)  # type: ignore[method-assign]
        svc.invalidate = AsyncMock()  # type: ignore[method-assign]
        svc.audit = AsyncMock()  # type: ignore[method-assign]

        res = await svc.merge_catalog(_admin(), 1, "course", source_id, target_id)
        self.assertEqual(res["relinked_records"], 1)
        self.assertEqual(res["invalidated_records"], 1)
        self.assertIn("Вычислительные машины, сети и системы", updated_target_holder["data"]["aliases"])
        self.assertIn("ВМСиС", updated_target_holder["data"]["aliases"])
        svc.invalidate.assert_awaited_once()
        # Verify source was deleted
        delete_calls = [c for c in db.execute.call_args_list if "DELETE FROM ac_catalog" in c[0][0]]
        self.assertEqual(len(delete_calls), 1)
        self.assertEqual(delete_calls[0][0][1], source_id)

    async def test_merge_catalog_blocks_verified_into_unverified(self) -> None:
        source_id = uuid4()
        target_id = uuid4()
        source_row = {"id": source_id, "verified": True, "version": 1, "data": {"name": "A"}}
        target_row = {"id": target_id, "verified": False, "version": 1, "data": {"name": "B"}}

        async def fake_fetchrow(query: str, *args):
            if "SELECT id FROM ac_catalog" in query:
                return {"id": args[0]}
            return source_row if args[0] == source_id else target_row

        db = SimpleNamespace(transaction=lambda: _Tx(), fetchrow=AsyncMock(side_effect=fake_fetchrow))
        pool = SimpleNamespace(acquire=lambda: _Acquire(db))
        svc = CreditService(pool, owner_ids={1})
        svc.campaign = AsyncMock(return_value={"id": 1})  # type: ignore[method-assign]

        with self.assertRaises(CreditError) as ctx:
            await svc.merge_catalog(_admin(), 1, "course", source_id, target_id)
        self.assertEqual(ctx.exception.status, 409)

    async def test_merge_catalog_blocks_student_subject_collision(self) -> None:
        source_id = uuid4()
        target_id = uuid4()
        rec_id = uuid4()
        student_id = uuid4()

        source_row = {"id": source_id, "verified": False, "version": 1, "data": {"name": "Дубль", "aliases": []}}
        target_row = {"id": target_id, "verified": True, "version": 1, "data": {"name": "Канон", "aliases": []}}
        subject_rec = {
            "id": rec_id,
            "campaign_id": 1,
            "student_id": student_id,
            "kind": "subject",
            "status": "approved",
            "version": 1,
            "data": {"course_id": str(source_id)},
        }

        async def fake_fetchrow(query: str, *args):
            if "SELECT id FROM ac_catalog" in query:
                return {"id": args[0]}
            if "UPDATE ac_catalog" in query:
                return {**target_row, "data": json.loads(args[1])}
            return source_row if args[0] == source_id else target_row

        db = SimpleNamespace(
            transaction=lambda: _Tx(),
            fetchrow=AsyncMock(side_effect=fake_fetchrow),
            fetch=AsyncMock(return_value=[subject_rec]),
            fetchval=AsyncMock(return_value=uuid4()),  # existing active subject conflict!
            execute=AsyncMock(),
        )
        pool = SimpleNamespace(acquire=lambda: _Acquire(db))
        svc = CreditService(pool, owner_ids={1})
        svc.campaign = AsyncMock(return_value={"id": 1})  # type: ignore[method-assign]

        with self.assertRaises(CreditError) as ctx:
            await svc.merge_catalog(_admin(), 1, "course", source_id, target_id)
        self.assertEqual(ctx.exception.status, 409)
