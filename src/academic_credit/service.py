from __future__ import annotations

import hashlib
import json
from datetime import date, timedelta
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import asyncpg

from academic_credit.catalog_match import (
    catalog_canonical_key,
    find_similar_catalog_items,
    name_matches_catalog,
    teachers_match,
)
from academic_credit.models import (
    Access,
    AchievementSave,
    CampaignSave,
    Catalog,
    ConditionCheck,
    CreditError,
    EVIDENCE_CATEGORIES,
    Gate,
    Review,
    SubjectSave,
    appendix,
    achievement_label,
    can_preapprove,
    key,
    late_days,
    now,
    review_state,
)


def dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def rowdict(row: Any) -> dict:
    if row is None:
        raise CreditError("Запись не найдена", 404)
    result = dict(row)
    for name in ("data", "config", "snapshot"):
        if isinstance(result.get(name), str):
            result[name] = json.loads(result[name])
    return result


def categorized_files(data: dict, files) -> list[dict]:
    categories = data.get("file_categories", {})
    return [{**dict(file), "category": categories.get(str(file["id"]), file["category"])} for file in files]


class CreditService:
    def __init__(self, pool, owner_ids: set[int] | None = None):
        self.pool = pool
        self.owner_ids = owner_ids or set()

    def owner(self, user) -> bool:
        return user.id in self.owner_ids or any(
            r.role == "owner" and r.scope_type == "platform" for r in user.roles
        )

    async def access(self, user, db=None) -> dict | None:
        conn = db or self.pool
        if any(role.role == "external_consultant" for role in user.roles):
            return None
        is_owner = self.owner(user)
        if not user.roles:
            db_roles = await conn.fetch(
                """
                SELECT role, scope_type
                FROM community_role_assignments
                WHERE user_id = $1 AND role IN ('external_consultant', 'owner')
                """,
                user.id,
            )
            if any(row["role"] == "external_consultant" for row in db_roles):
                return None
            if any(row["role"] == "owner" and row["scope_type"] == "platform" for row in db_roles):
                is_owner = True
        if is_owner:
            return {
                "user_id": user.id,
                "role": "administrator",
                "all_students": True,
                "groups": [],
                "student_ids": [],
                "departments": [],
                "can_download": True,
                "owner": True,
            }
        value = await conn.fetchrow(
            "SELECT * FROM ac_access WHERE user_id=$1", user.id
        )
        return dict(value) if value else None

    async def require_staff(self, user, db=None, *, admin=False) -> dict:
        access = await self.access(user, db)
        if not access or (admin and access["role"] != "administrator"):
            raise CreditError("Нет доступа к этой операции", 403)
        return access

    @staticmethod
    def in_scope(access: dict, student: dict) -> bool:
        return bool(
            access["role"] == "administrator"
            or access["all_students"]
            or str(student["student_id"]) in {str(v) for v in access["student_ids"]}
            or student["educational_group"] in access["groups"]
            or (
                student.get("department")
                and student["department"] in access["departments"]
            )
        )

    async def authorize(
        self, user, record: dict, db=None, *, staff=False, download=False
    ):
        if not staff and record.get("user_id") == user.id:
            return None
        access = await self.require_staff(user, db)
        if not self.in_scope(access, record) or record["status"] == "draft":
            raise CreditError("Запись не найдена", 404)
        if access["role"] == "reader" and not access.get("all_submissions", False) and record["status"] not in (
            "approved",
            "finalized",
        ):
            raise CreditError("Запись не найдена", 404)
        if download and access["role"] == "reader" and not access["can_download"]:
            raise CreditError("Нет доступа к материалам", 403)
        return access

    async def audit(self, db, actor, action, record_id=None, data=None):
        await db.execute(
            "INSERT INTO ac_audit(actor_id,action,record_id,data) VALUES($1,$2,$3,$4::jsonb)",
            actor,
            action,
            record_id,
            dump(data or {}),
        )

    async def notify(
        self, db, event, user_id, text, record=None, expected=None, target="student"
    ):
        if not user_id:
            return
        await db.execute(
            """INSERT INTO ac_outbox(event_key,user_id,record_id,record_version,expected_status,message,target)
            VALUES($1,$2,$3,$4,$5,$6,$7) ON CONFLICT(event_key) DO NOTHING""",
            f"{event}:{user_id}",
            user_id,
            record["id"] if record else None,
            record["version"] if record else None,
            expected,
            text,
            target,
        )

    async def campaign(
        self,
        campaign_id: int,
        db=None,
        lock: bool = False,
        *,
        lock_mode: str | None = None,
    ):
        mode = (
            lock_mode.upper()
            if lock_mode is not None
            else ("UPDATE" if lock else None)
        )
        if mode is None:
            clause = ""
        elif mode == "SHARE":
            clause = " FOR SHARE"
        elif mode == "UPDATE":
            clause = " FOR UPDATE"
        else:
            raise ValueError(f"Unsupported lock_mode: {lock_mode!r}")
        return rowdict(
            await (db or self.pool).fetchrow(
                "SELECT * FROM ac_campaigns WHERE id=$1" + clause,
                campaign_id,
            )
        )

    async def record(self, record_id: UUID, db=None, lock=False):
        return rowdict(
            await (db or self.pool).fetchrow(
                """SELECT r.*, s.user_id, s.name,
            s.educational_group,s.department FROM ac_records r JOIN ac_students s ON s.id=r.student_id
            WHERE r.id=$1"""
                + (" FOR UPDATE OF r" if lock else ""),
                record_id,
            )
        )

    async def bootstrap(self, user, db=None):
        from academic_credit.selection import selection_instructions
        conn = db or self.pool
        campaigns = [
            rowdict(r)
            for r in await conn.fetch(
                "SELECT * FROM ac_campaigns ORDER BY id DESC"
            )
        ]
        for c in campaigns:
            c["selection_rules"] = selection_instructions(c)
        access = await self.access(user, conn)
        if not access:
            for c in campaigns:
                c["config"].pop("members", None)
        return {
            "access": access,
            "campaigns": campaigns,
            "user_id": user.id,
            "telegram_username": user.username or "",
            "name": user.profile.fio or user.first_name,
            "educational_group": user.profile.educational_group or "",
        }

    async def save_access(self, user, payload: Access):
        async with self.pool.acquire() as db, db.transaction():
            await self.require_staff(user, db, admin=True)
            owner_role = await db.fetchval(
                "SELECT 1 FROM community_role_assignments WHERE user_id=$1 AND role='owner' AND scope_type='platform'",
                payload.user_id,
            )
            if (
                payload.user_id in self.owner_ids
                or payload.user_id == user.id
                or owner_role
            ):
                raise CreditError(
                    "Собственные назначения и доступ владельца через эту форму не изменяются"
                )
            if not await db.fetchval(
                "SELECT 1 FROM telegram_users WHERE id=$1", payload.user_id
            ):
                raise CreditError("Сотрудник должен сначала открыть бота")
            # Older staff forms must preserve an explicitly granted visibility option.
            all_submissions = payload.all_submissions if "all_submissions" in payload.model_fields_set else bool(
                await db.fetchval("SELECT all_submissions FROM ac_access WHERE user_id=$1", payload.user_id)
            )
            await db.execute(
                """INSERT INTO ac_access(user_id,role,all_students,groups,student_ids,departments,can_download,created_by,all_submissions)
                VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9) ON CONFLICT(user_id) DO UPDATE SET role=$2,
                all_students=$3,groups=$4,student_ids=$5,departments=$6,can_download=$7,all_submissions=$9,updated_at=now()""",
                payload.user_id,
                payload.role,
                payload.all_students,
                payload.groups,
                payload.student_ids,
                payload.departments,
                payload.can_download,
                user.id,
                all_submissions,
            )
            await self.audit(
                db, user.id, "access.saved", data={**payload.model_dump(mode="json"), "all_submissions": all_submissions}
            )

    async def staff_users(self, user, query: str = "", user_id: int | None = None):
        await self.require_staff(user, admin=True)
        query = query.strip()
        tag_only = query.startswith("@")
        normalized = query.removeprefix("@").strip().casefold()
        if user_id is None and len(normalized) < 2:
            return []
        owners = self.owner_ids | ({user.id} if self.owner(user) else set())
        rows = await self.pool.fetch(
            """SELECT u.id AS user_id,
                COALESCE(NULLIF(p.fio,''),NULLIF(concat_ws(' ',u.first_name,u.last_name),''),u.username,'Пользователь бота') AS name,
                u.username,COALESCE(p.educational_group,'') AS educational_group,
                CASE WHEN u.id=ANY($3::bigint[]) OR EXISTS (
                    SELECT 1 FROM community_role_assignments r
                    WHERE r.user_id=u.id AND r.role='owner' AND r.scope_type='platform'
                ) THEN 'administrator' ELSE a.role END AS access_role
            FROM telegram_users u
            LEFT JOIN profiles p ON p.user_id=u.id
            LEFT JOIN ac_access a ON a.user_id=u.id
            WHERE ($1::bigint IS NOT NULL AND u.id=$1)
               OR ($1::bigint IS NULL AND (
                    strpos(lower(COALESCE(u.username,'')),$2)>0
                    OR (NOT $4::boolean AND (
                        strpos(lower(COALESCE(p.fio,'')),$2)>0
                        OR strpos(lower(concat_ws(' ',u.first_name,u.last_name)),$2)>0
                    ))
               ))
            ORDER BY CASE WHEN lower(u.username)=$2 THEN 0
                          WHEN strpos(lower(u.username),$2)=1 THEN 1 ELSE 2 END,
                     name,u.id
            LIMIT 20""",
            user_id,
            normalized[:128],
            list(owners),
            tag_only,
        )
        return [dict(row) for row in rows]

    async def save_campaign(self, user, payload: CampaignSave, campaign_id=None):
        data = payload.campaign.model_dump(mode="json")
        async with self.pool.acquire() as db, db.transaction():
            await self.require_staff(user, db, admin=True)
            for member in data["members"]:
                permitted = (
                    member["user_id"] in self.owner_ids
                    or (member["user_id"] == user.id and self.owner(user))
                    or await db.fetchval(
                        """SELECT 1 FROM ac_access WHERE user_id=$1 AND role IN ('administrator','reviewer')
                        UNION ALL SELECT 1 FROM community_role_assignments
                        WHERE user_id=$1 AND role='owner' AND scope_type='platform'""",
                        member["user_id"],
                    )
                )
                if not permitted:
                    raise CreditError(
                        "Сначала предоставьте членам комиссии доступ в разделе «Сотрудники»"
                    )
            if campaign_id:
                current = await self.campaign(campaign_id, db, lock_mode="UPDATE")
                for flag, default in [('selection_before_review', False), ('selection_notify_on_open', True)]:
                    if flag not in payload.campaign.model_fields_set:
                        data[flag] = current['config'].get(flag, default)
                if current["version"] != payload.version:
                    raise CreditError("Настройки изменились. Обновите страницу")
                # A policy change never silently alters a submitted decision.
                policy_changed = any(
                    current["config"].get(k) != data.get(k)
                    for k in ("rules", "artifact_required")
                )
                if policy_changed:
                    records = await db.fetch(
                        "SELECT id FROM ac_records WHERE campaign_id=$1 AND status IN ('review','approved') AND (kind='subject' OR source='student') ORDER BY kind",
                        campaign_id,
                    )
                    for r in records:
                        await self.invalidate(
                            db,
                            await self.record(r["id"], db, True),
                            user.id,
                            "Правила семестра изменились. Ознакомьтесь с ними и отправьте заявку повторно.",
                        )
                result = await db.fetchrow(
                    "UPDATE ac_campaigns SET title=$2,config=$3::jsonb,version=version+1,rules_version=rules_version+$4 WHERE id=$1 RETURNING *",
                    campaign_id,
                    data["title"],
                    dump(data),
                    int(policy_changed),
                )
            else:
                result = await db.fetchrow(
                    "INSERT INTO ac_campaigns(title,config) VALUES($1,$2::jsonb) RETURNING *",
                    data["title"],
                    dump(data),
                )
            await self.audit(db, user.id, "campaign.saved", data={"id": result["id"]})
            return rowdict(result)

    async def invalidate(self, db, record, actor, reason):
        if record["status"] in ("finalized", "cancelled", "draft"):
            return
        if record["kind"] == "achievement":
            if await db.fetchval(
                "SELECT 1 FROM ac_records WHERE parent_id=$1 AND status='finalized'",
                record["id"],
            ):
                return  # Issued snapshots and their supporting evidence stay immutable.
            children = await db.fetch(
                "SELECT id FROM ac_records WHERE parent_id=$1 AND status NOT IN ('cancelled','rejected')",
                record["id"],
            )
            for child in children:
                await db.execute(
                    "UPDATE ac_records SET status='cancelled',updated_at=now() WHERE id=$1",
                    child["id"],
                )
                await self.audit(
                    db,
                    actor,
                    "subject.cancelled_after_basis_change",
                    child["id"],
                    {"reason": reason},
                )
        await db.execute(
            "UPDATE ac_records SET status='revision',updated_at=now() WHERE id=$1",
            record["id"],
        )
        await self.audit(
            db,
            actor,
            "record.reopened",
            record["id"],
            {"reason": reason, "version": record["version"]},
        )
        await self.notify(
            db,
            f"reopen:{record['id']}:{record['version']}:{hashlib.sha256(reason.encode()).hexdigest()[:12]}",
            record["user_id"],
            reason,
            record,
            "revision",
        )

    async def gate(self, user, campaign_id, payload: Gate):
        async with self.pool.acquire() as db, db.transaction():
            await self.require_staff(user, db, admin=True)
            current = await self.campaign(campaign_id, db, lock_mode="UPDATE")
            if current["version"] != payload.version:
                raise CreditError("Настройки изменились. Обновите страницу")
            if payload.action != "close" and not any(
                m["subjects"] for m in current["config"]["members"]
            ):
                raise CreditError("Назначьте комиссию по предметам")
            if payload.action != "close":
                if not await db.fetchval("SELECT 1 FROM ac_catalog WHERE campaign_id=$1 AND kind='course' AND verified LIMIT 1", campaign_id):
                    raise CreditError("Добавьте хотя бы один проверенный предмет перед открытием выбора")
                for member in current["config"]["members"]:
                    if member["subjects"]:
                        subject_access = await self.access(type("MemberUser", (), {"id": member["user_id"], "roles": []})(), db)
                        if not subject_access or subject_access["role"] not in ("administrator", "reviewer"):
                            raise CreditError("Проверьте доступ назначенной комиссии по предметам")
            config = dict(current['config'])
            if payload.allow_pending is not None:
                config['selection_before_review'] = payload.allow_pending
            if payload.notify_students is not None:
                config['selection_notify_on_open'] = payload.notify_students
            result = rowdict(
                await db.fetchrow(
                    """UPDATE ac_campaigns SET selection_open=$2,opens_at=$3,closes_at=$4,
                version=version+1,open_generation=open_generation+1,config=$5::jsonb WHERE id=$1 RETURNING *""",
                    campaign_id,
                    payload.action == "open",
                    payload.opens_at if payload.action == "schedule" else None,
                    payload.closes_at,
                    dump(config),
                )
            )
            if payload.action == "open":
                await self.open_notifications(db, result)
            await self.audit(
                db,
                user.id,
                "selection." + payload.action,
                data={"campaign_id": campaign_id, "selection_before_review": config.get("selection_before_review", False), "notify_students": config.get("selection_notify_on_open", True)},
            )
            return result

    async def open_notifications(self, db, campaign):
        from academic_credit.selection import queue_selection_notifications
        await queue_selection_notifications(self, db, campaign)

    async def list_catalog(self, user, campaign_id, kind):
        return [
            rowdict(r)
            for r in await self.pool.fetch(
                "SELECT * FROM ac_catalog WHERE campaign_id=$1 AND kind=$2 ORDER BY verified DESC, data->>'name'",
                campaign_id,
                kind,
            )
        ]

    async def find_similar_catalog(
        self, user, campaign_id: int, kind: str, name: str = "", teacher: str = "", limit: int = 5
    ) -> list[dict]:
        if kind not in ("course", "competition"):
            raise CreditError("Неверный справочник", 422)
        items = await self.list_catalog(user, campaign_id, kind)
        return find_similar_catalog_items(items, kind, name=name, teacher=teacher, limit=max(1, min(limit, 20)))

    async def save_catalog(
        self, user, campaign_id, kind, payload: Catalog, catalog_id=None, verified=False
    ):
        if kind not in ("course", "competition"):
            raise CreditError("Неверный справочник", 422)
        if kind == "course" and not payload.teacher:
            raise CreditError("Укажите преподавателя", 422)
        canonical = catalog_canonical_key(kind, payload.name, payload.teacher, payload.held_on)
        data = payload.model_dump(mode="json")
        async with self.pool.acquire() as db, db.transaction():
            await self.campaign(campaign_id, db, lock_mode="SHARE")
            if catalog_id or verified:
                await self.require_staff(user, db, admin=True)
            else:
                access_info = await self.access(user, db)
                role_name = (
                    access_info.get("role")
                    if isinstance(access_info, dict)
                    else getattr(access_info, "role", access_info)
                )
                if role_name not in ("administrator", "reviewer"):
                    data["website"] = ""
            if catalog_id:
                old = rowdict(
                    await db.fetchrow(
                        "SELECT * FROM ac_catalog WHERE id=$1 AND campaign_id=$2 AND kind=$3 FOR UPDATE",
                        catalog_id,
                        campaign_id,
                        kind,
                    )
                )
                content_changed = old["data"] != data
                verification_revoked = old["verified"] and not verified
                if kind == "course" and (content_changed or verification_revoked):
                    affected = await db.fetch(
                        "SELECT id FROM ac_records WHERE kind='subject' AND data->>'course_id'=$1 AND status IN ('review','approved')",
                        str(catalog_id),
                    )
                    for r in affected:
                        await self.invalidate(
                            db,
                            await self.record(r["id"], db, True),
                            user.id,
                            "Условия предмета изменились. Проверьте их и отправьте выбор повторно.",
                        )
                result = await db.fetchrow(
                    "UPDATE ac_catalog SET data=$2::jsonb,canonical_key=$3,verified=$4,version=version+$5 WHERE id=$1 RETURNING *",
                    catalog_id,
                    dump(data),
                    canonical,
                    verified,
                    int(content_changed or verification_revoked),
                )
            else:
                if kind == "course" and not verified:
                    existing_rows = await db.fetch(
                        "SELECT * FROM ac_catalog WHERE campaign_id=$1 AND kind=$2 ORDER BY verified DESC",
                        campaign_id,
                        kind,
                    )
                    for row in existing_rows or []:
                        existing = rowdict(row)
                        existing_data = existing.get("data") or {}
                        if name_matches_catalog(payload.name, existing_data) and teachers_match(
                            payload.teacher, str(existing_data.get("teacher") or "")
                        ):
                            return existing
                result = await db.fetchrow(
                    """INSERT INTO ac_catalog(id,campaign_id,kind,canonical_key,data,verified,created_by)
                    VALUES($1,$2,$3,$4,$5::jsonb,$6,$7) ON CONFLICT(campaign_id,kind,canonical_key) DO NOTHING RETURNING *""",
                    uuid4(),
                    campaign_id,
                    kind,
                    canonical,
                    dump(data),
                    verified,
                    user.id,
                )
                if result is None:
                    result = await db.fetchrow(
                        "SELECT * FROM ac_catalog WHERE campaign_id=$1 AND kind=$2 AND canonical_key=$3",
                        campaign_id,
                        kind,
                        canonical,
                    )
            await self.audit(
                db,
                user.id,
                "catalog.saved",
                data={"id": str(result["id"]), "kind": kind},
            )
            return rowdict(result)

    async def merge_catalog(
        self,
        user,
        campaign_id: int,
        kind: str,
        source_id: UUID,
        target_id: UUID,
    ) -> dict:
        if kind not in ("course", "competition"):
            raise CreditError("Неверный справочник", 422)
        if source_id == target_id:
            raise CreditError("Выберите другую запись для объединения", 409)
        async with self.pool.acquire() as db, db.transaction():
            await self.require_staff(user, db, admin=True)
            await self.campaign(campaign_id, db, lock_mode="SHARE")
            for identifier in sorted([source_id, target_id], key=str):
                await db.fetchrow(
                    "SELECT id FROM ac_catalog WHERE id=$1 AND campaign_id=$2 AND kind=$3 FOR UPDATE",
                    identifier,
                    campaign_id,
                    kind,
                )
            source = rowdict(
                await db.fetchrow(
                    "SELECT * FROM ac_catalog WHERE id=$1 AND campaign_id=$2 AND kind=$3",
                    source_id,
                    campaign_id,
                    kind,
                )
            )
            target = rowdict(
                await db.fetchrow(
                    "SELECT * FROM ac_catalog WHERE id=$1 AND campaign_id=$2 AND kind=$3",
                    target_id,
                    campaign_id,
                    kind,
                )
            )
            if source["verified"] and not target["verified"]:
                raise CreditError(
                    "Нельзя объединить проверенную карточку комиссии с непроверенной записью",
                    409,
                )

            relinked = 0
            invalidated = 0
            target_data = dict(target["data"])
            source_data = dict(source["data"])

            # Preserve duplicate name + aliases on target card so future searches/creates resolve here.
            merged_aliases: list[str] = []
            seen_aliases = {key(str(target_data.get("name") or ""))}
            for candidate in [
                *(target_data.get("aliases") or []),
                source_data.get("name", ""),
                *(source_data.get("aliases") or []),
            ]:
                cleaned = str(candidate or "").strip()
                norm = key(cleaned)
                if cleaned and norm and norm not in seen_aliases:
                    seen_aliases.add(norm)
                    merged_aliases.append(cleaned[:300])
            target_data["aliases"] = merged_aliases[:30]

            updated_target = rowdict(
                await db.fetchrow(
                    "UPDATE ac_catalog SET data=$2::jsonb WHERE id=$1 RETURNING *",
                    target_id,
                    dump(target_data),
                )
            )

            if kind == "course":
                target_course_key = key(str(target_data.get("name") or ""))
                affected = await db.fetch(
                    "SELECT * FROM ac_records WHERE campaign_id=$1 AND kind='subject' AND data->>'course_id'=$2 FOR UPDATE",
                    campaign_id,
                    str(source_id),
                )
                for row in affected or []:
                    rec = rowdict(row)
                    if rec["status"] not in ("cancelled", "rejected"):
                        conflict = await db.fetchval(
                            """SELECT id FROM ac_records
                            WHERE student_id=$1 AND campaign_id=$2 AND kind='subject'
                              AND course_key=$3 AND status NOT IN ('cancelled','rejected') AND id<>$4
                            LIMIT 1""",
                            rec["student_id"],
                            campaign_id,
                            target_course_key,
                            rec["id"],
                        )
                        if conflict:
                            raise CreditError(
                                "У одного из студентов уже есть активная заявка по целевому предмету. Сначала разберите конфликт заявок.",
                                409,
                            )
                    rec_data = dict(rec["data"])
                    rec_data["course_id"] = str(target_id)
                    rec_data["course"] = updated_target["data"]
                    rec_data["course_version"] = updated_target["version"]
                    await db.execute(
                        "UPDATE ac_records SET data=$2::jsonb, course_key=$3, updated_at=now() WHERE id=$1",
                        rec["id"],
                        dump(rec_data),
                        target_course_key,
                    )
                    relinked += 1
                    if (
                        updated_target["data"].get("restricted")
                        and not source_data.get("restricted")
                        and rec["status"] in ("review", "approved")
                    ):
                        await self.invalidate(
                            db,
                            await self.record(rec["id"], db, True),
                            user.id,
                            "Предмет объединён с проверенной карточкой комиссии со специальными условиями. Ознакомьтесь с условиями и отправьте выбор повторно.",
                        )
                        invalidated += 1

                # Also relink any imported records storing proposed_course_id
                proposed_rows = await db.fetch(
                    "SELECT id, data FROM ac_records WHERE campaign_id=$1 AND data->>'proposed_course_id'=$2 FOR UPDATE",
                    campaign_id,
                    str(source_id),
                )
                for row in proposed_rows or []:
                    rec = rowdict(row)
                    rec_data = dict(rec["data"])
                    rec_data["proposed_course_id"] = str(target_id)
                    await db.execute(
                        "UPDATE ac_records SET data=$2::jsonb, updated_at=now() WHERE id=$1",
                        rec["id"],
                        dump(rec_data),
                    )
                    relinked += 1
            else:
                affected = await db.fetch(
                    "SELECT * FROM ac_records WHERE campaign_id=$1 AND kind='achievement' AND data->>'competition_id'=$2 FOR UPDATE",
                    campaign_id,
                    str(source_id),
                )
                for row in affected or []:
                    rec = rowdict(row)
                    rec_data = dict(rec["data"])
                    rec_data["competition_id"] = str(target_id)
                    rec_data["competition"] = updated_target["data"]
                    await db.execute(
                        "UPDATE ac_records SET data=$2::jsonb, updated_at=now() WHERE id=$1",
                        rec["id"],
                        dump(rec_data),
                    )
                    relinked += 1

            await db.execute("DELETE FROM ac_catalog WHERE id=$1", source_id)
            await self.audit(
                db,
                user.id,
                "catalog.merged",
                data={
                    "source_id": str(source_id),
                    "target_id": str(target_id),
                    "kind": kind,
                    "source_name": source_data.get("name", ""),
                    "target_name": target_data.get("name", ""),
                    "relinked_records": relinked,
                    "invalidated_records": invalidated,
                },
            )
            return {
                "target": updated_target,
                "relinked_records": relinked,
                "invalidated_records": invalidated,
            }

    async def student(self, db, user, name, group):
        result = await db.fetchrow(
            """INSERT INTO ac_students(id,user_id,name,educational_group) VALUES($1,$2,$3,$4)
            ON CONFLICT(user_id) DO UPDATE SET name=EXCLUDED.name RETURNING *""",
            uuid4(),
            user.id,
            name,
            group,
        )
        return dict(result)

    async def store_version(self, db, record, actor, reviewers):
        await db.execute(
            "INSERT INTO ac_versions(record_id,version,data,actor_id) VALUES($1,$2,$3::jsonb,$4)",
            record["id"],
            record["version"],
            dump(record["data"]),
            actor,
        )
        for reviewer in reviewers:
            await db.execute(
                "INSERT INTO ac_reviews(record_id,version,reviewer_id) VALUES($1,$2,$3)",
                record["id"],
                record["version"],
                reviewer,
            )

    async def published(self, record, db=None):
        """Staff see submitted versions, never intermediate student autosaves."""
        version = await (db or self.pool).fetchrow(
            """SELECT v.version,v.data FROM ac_versions v
            WHERE v.record_id=$1 AND (EXISTS(SELECT 1 FROM ac_reviews r WHERE r.record_id=v.record_id AND r.version=v.version)
                OR $2::text<>'student') ORDER BY v.version DESC LIMIT 1""",
            record["id"],
            record["source"],
        )
        if version:
            record = {
                **record,
                "version": version["version"],
                "data": rowdict(version)["data"],
            }
        return record

    async def published_many(self, records: list[dict], db=None) -> list[dict]:
        """Batch-load latest submitted versions for staff views."""
        if not records:
            return []
        unique_pairs: dict[Any, str] = {}
        for record in records:
            unique_pairs[record["id"]] = record.get("source", "student")
        rows = await (db or self.pool).fetch(
            """SELECT DISTINCT ON (v.record_id) v.record_id, v.version, v.data
            FROM ac_versions v
            JOIN unnest($1::uuid[], $2::text[]) AS req(id, source)
              ON req.id = v.record_id
            WHERE EXISTS(
                SELECT 1 FROM ac_reviews r
                WHERE r.record_id = v.record_id AND r.version = v.version
            ) OR req.source <> 'student'
            ORDER BY v.record_id, v.version DESC""",
            list(unique_pairs.keys()),
            list(unique_pairs.values()),
        )
        by_record: dict[str, dict[str, Any]] = {}
        for row in rows:
            parsed = rowdict(row)
            by_record[str(parsed["record_id"])] = parsed
        resolved = []
        for record in records:
            version = by_record.get(str(record["id"]))
            if version is not None:
                resolved.append(
                    {
                        **record,
                        "version": version["version"],
                        "data": version["data"],
                    }
                )
            else:
                resolved.append(record)
        return resolved

    async def list_records(
        self, user, *, staff=False, campaign_id=None, student_id=None, kind=None
    ):
        access = await self.require_staff(user) if staff else None
        rows = await self.pool.fetch(
            """SELECT r.*,s.user_id,s.name,s.educational_group,s.department,c.title AS campaign_title
            FROM ac_records r JOIN ac_students s ON s.id=r.student_id JOIN ac_campaigns c ON c.id=r.campaign_id
            WHERE ($1::bigint IS NULL OR r.campaign_id=$1) AND ($2::uuid IS NULL OR s.id=$2)
            AND ($3::text IS NULL OR r.kind=$3) AND ($4::boolean OR s.user_id=$5)
            ORDER BY r.campaign_id DESC,r.created_at DESC""",
            campaign_id,
            student_id,
            kind,
            staff,
            user.id,
        )
        result = []
        for raw in rows:
            record = rowdict(raw)
            if staff and (
                record["status"] == "draft"
                or access is None
                or not self.in_scope(access, record)
            ):
                continue
            if (
                access is not None
                and access["role"] == "reader"
                and not access.get("all_submissions", False)
                and record["status"] not in ("approved", "finalized")
            ):
                continue
            result.append(record)
        if staff:
            result = await self.published_many(result)
            await self.attach_private_names(result)
            await self.attach_ai_recommendations(result)
        return result

    async def attach_private_names(self, records, db=None):
        """Use private identity only after staff authorization and scope filtering."""
        user_ids = list({r["user_id"] for r in records if r.get("user_id") is not None})
        if not user_ids:
            return
        names = {
            r["user_id"]: r["fio"].strip()
            for r in await (db or self.pool).fetch(
                "SELECT user_id,fio FROM profiles WHERE user_id=ANY($1::bigint[]) AND NULLIF(btrim(fio),'') IS NOT NULL",
                user_ids,
            )
            if len(r["fio"].split()) >= 3
        }
        for record in records:
            if fio := names.get(record.get("user_id")):
                record["private_fio"] = fio
                record["name"] = fio

    async def attach_ai_recommendations(self, records, db=None):
        """Call only after staff authorization/scope filtering; exact version only."""
        achievements = [r for r in records if r["kind"] == "achievement"]
        if not achievements:
            return
        rows = await (db or self.pool).fetch(
            """SELECT a.record_id,a.version,a.verdict,a.conclusion,a.details,a.checked_at
            FROM ac_ai_recommendations a JOIN unnest($1::uuid[],$2::integer[]) AS requested(id,version)
            ON a.record_id=requested.id AND a.version=requested.version""",
            [r["id"] for r in achievements],
            [r["version"] for r in achievements],
        )
        by_version = {
            (str(r["record_id"]), r["version"]): {
                **dict(r),
                "details": json.loads(r["details"]) if isinstance(r["details"], str) else r["details"],
            }
            for r in rows
        }
        for record in achievements:
            record["ai_recommendation"] = by_version.get((str(record["id"]), record["version"]))

    async def details(self, user, record_id, *, staff=False, version=None):
        from academic_credit.selection import can_select_basis
        record = await self.record(record_id)
        access = await self.authorize(user, record, staff=staff)
        if access is not None:
            record = await self.published(record)
        current_version = record["version"]
        versions = [
            dict(r)
            for r in await self.pool.fetch(
                """SELECT v.version,v.created_at,v.actor_id FROM ac_versions v WHERE record_id=$1
            AND ($2::boolean OR $3::text<>'student' OR EXISTS(SELECT 1 FROM ac_reviews r WHERE r.record_id=v.record_id AND r.version=v.version)) ORDER BY version DESC""",
                record_id,
                access is None,
                record["source"],
            )
        ]
        if version is not None and not any(v["version"] == version for v in versions):
            raise CreditError("Версия не найдена", 404)
        if version is not None and version != current_version:
            old = await self.pool.fetchval(
                "SELECT data FROM ac_versions WHERE record_id=$1 AND version=$2",
                record_id,
                version,
            )
            if old is None:
                raise CreditError("Версия не найдена", 404)
            record["data"] = json.loads(old)
            record["version"] = version
        reviews = [
            dict(r)
            for r in await self.pool.fetch(
                """SELECT r.*,COALESCE(p.fio,u.first_name) AS reviewer_name
            FROM ac_reviews r JOIN telegram_users u ON u.id=r.reviewer_id LEFT JOIN profiles p ON p.user_id=u.id
            WHERE record_id=$1 AND version=$2 ORDER BY reviewer_id""",
                record_id,
                record["version"],
            )
        ]
        check = await self.pool.fetchrow(
            "SELECT * FROM ac_checks WHERE record_id=$1 AND version=$2",
            record_id,
            record["version"],
        )
        ids = [UUID(str(i)) for i in record["data"].get("file_ids", [])]
        if record["kind"] == "subject":
            parent = await self.record(record["parent_id"])
            record["achievement"] = parent
        materials_allowed = (
            not access or access["role"] != "reader" or access["can_download"]
        )
        files = (
            [
                dict(r)
                for r in await self.pool.fetch(
                    "SELECT id,name,category,content_type,size_bytes FROM ac_files WHERE id=ANY($1::uuid[]) ORDER BY created_at",
                    ids,
                )
            ]
            if materials_allowed
            else []
        )
        files = categorized_files(record["data"], files)
        if access and access["role"] == "reader":
            reviews = []
            check = None
        audit = (
            [
                rowdict(r)
                for r in await self.pool.fetch(
                    "SELECT * FROM ac_audit WHERE record_id=$1 ORDER BY id", record_id
                )
            ]
            if access and access["role"] != "reader"
            else []
        )
        if access is not None:
            await self.attach_private_names([record])
            await self.attach_ai_recommendations([record])
        acm_gate = None
        if access and access['role'] != 'reader':
            from academic_credit.acm import approval_gate
            acm_gate = await approval_gate(self.pool, record, parent if record['kind'] == 'subject' else None)
        return {
            **record,
            "current_version": current_version,
            "versions": versions,
            "reviews": reviews,
            "check": dict(check) if check else None,
            "files": files,
            "audit": audit,
            "can_select_subject": record['kind'] == 'achievement' and can_select_basis(record, await self.campaign(record['campaign_id'])),
            "basis_pending": record["kind"] == "subject" and parent["status"] != "approved",
            "acm_approval": acm_gate,
            "can_check_conditions": bool(
                access and access["role"] != "reader"
                and record["kind"] == "subject"
                and record["data"].get("course", {}).get("restricted", False)
                and any(r["reviewer_id"] == user.id for r in reviews)
                and record["version"] == current_version
                and record["status"] in ("review", "approved")
            ),
            "can_preapprove": record["kind"] == "achievement"
            and record["status"] == "review"
            and can_preapprove([r["decision"] for r in reviews]),
            "can_review": bool(
                access
                and access["role"] != "reader"
                and any(r["reviewer_id"] == user.id for r in reviews)
                and record["version"] == current_version
                and record["status"] == "review"
            ),
        }

    async def save_achievement(self, user, payload: AchievementSave):
        data = payload.data.model_dump(mode="json")
        data["telegram_username"] = user.username or ""
        async with self.pool.acquire() as db, db.transaction():
            campaign = await self.campaign(payload.campaign_id, db, lock_mode="SHARE")
            existing = await db.fetchrow(
                "SELECT id FROM ac_records WHERE id=$1", payload.id
            )
            current = await self.record(payload.id, db, True) if existing else None
            if current:
                if (
                    current["user_id"] != user.id
                    or current["kind"] != "achievement"
                    or current["campaign_id"] != payload.campaign_id
                ):
                    raise CreditError("Запись не найдена", 404)
                if "achievement_type" not in payload.data.model_fields_set:
                    data["achievement_type"] = current["data"].get("achievement_type", "victory")
                if current["version"] != payload.version:
                    if current["version"] > payload.version and all(
                        current["data"].get(k, {"file_categories": {}, "achievement_type": "victory"}.get(k)) == v for k, v in data.items()
                    ):
                        # Replaying a successful save is safe only for the same action.
                        # A lost draft response followed by Submit must still submit.
                        if (payload.submit and current["status"] == "review") or (
                            not payload.submit and current["status"] in ("draft", "revision")
                        ):
                            return current
                        if not (payload.submit and current["status"] in ("draft", "revision")):
                            raise CreditError("Заявка изменилась. Обновите страницу")
                    else:
                        raise CreditError("Заявка изменилась. Обновите страницу")
                if current["status"] not in ("draft", "revision"):
                    raise CreditError(
                        "Заявка уже отправлена. Изменения доступны после возврата на исправление"
                    )
            elif payload.version != 0:
                raise CreditError("Черновик не найден", 404)
            if not campaign["config"]["accepting"] and (
                not current or current["status"] != "revision"
            ):
                raise CreditError("Приём достижений этого семестра закрыт")
            competition = None
            if data["competition_id"]:
                competition = rowdict(
                    await db.fetchrow(
                        "SELECT * FROM ac_catalog WHERE id=$1 AND campaign_id=$2 AND kind='competition'",
                        UUID(data["competition_id"]),
                        payload.campaign_id,
                    )
                )
                data["competition"] = competition["data"]
            participation = data["achievement_type"] == "participation"
            if participation and competition and competition["data"]["event_type"] != "sport":
                raise CreditError("Участие для ACM MISIS можно подать только по спортивному программированию", 422)
            ids = [UUID(i) for i in data["file_ids"]]
            files = await db.fetch(
                "SELECT * FROM ac_files WHERE id=ANY($1::uuid[])", ids
            )
            if len(files) != len(set(ids)) or any(
                f["record_id"] != payload.id or f["owner_id"] != user.id for f in files
            ):
                raise CreditError("Некоторые файлы не принадлежат заявке", 422)
            if not set(data["file_categories"]).issubset(data["file_ids"]):
                raise CreditError("Категорию можно изменить только у прикреплённого файла", 422)
            files = categorized_files(data, files)
            if (
                data["primary_file_id"]
                and data["primary_file_id"] not in data["file_ids"]
            ):
                raise CreditError(
                    "Основное подтверждение должно быть в списке материалов", 422
                )
            if data["primary_file_id"] and not any(
                str(f["id"]) == data["primary_file_id"] and f["category"] in EVIDENCE_CATEGORIES
                for f in files
            ):
                raise CreditError("Основным подтверждением может быть диплом или другое подтверждение", 422)
            if payload.submit:
                if (
                    not competition
                    or not data["won_on"]
                    or not data["result"]
                    or (not participation and (not data["description"] or not data["role"]))
                ):
                    raise CreditError(
                        "Укажите соревнование, дату мероприятия и результат участия" if participation else "Заполните соревнование, дату мероприятия, результат, описание и личную роль",
                        422,
                    )
                if not campaign["config"]["starts_on"] <= data["won_on"] <= campaign[
                    "config"
                ]["ends_on"] or data["won_on"] > str(
                    now().astimezone(ZoneInfo("Europe/Moscow")).date()
                ):
                    raise CreditError(
                        "Дата мероприятия должна находиться в периоде семестра и не быть в будущем",
                        422,
                    )
                if not any(f["category"] in EVIDENCE_CATEGORIES for f in files):
                    raise CreditError("Приложите сертификат или другое именное подтверждение участия и результата" if participation else "Приложите диплом или другое подтверждение", 422)
                if (
                    campaign["config"]["artifact_required"]
                    and competition["data"]["event_type"] != "sport"
                    and not data["artifacts"]
                ):
                    raise CreditError("Добавьте ссылку на цифровой артефакт", 422)
                if data["accepted_rules_version"] != campaign["rules_version"]:
                    raise CreditError("Ознакомьтесь с актуальными правилами семестра")
                data["victory_key"] = (
                    str(data["competition_id"])
                    + "|"
                    + key(data["result"])
                    + "|"
                    + key(data["track"])
                )
            reviewers = (
                [
                    m["user_id"]
                    for m in campaign["config"]["members"]
                    if m["achievements"]
                ]
                if payload.submit
                else []
            )
            if payload.submit and not reviewers:
                raise CreditError("Комиссия ещё не назначена")
            student = await self.student(
                db, user, data["name"], data["educational_group"]
            )
            submitted_at = (
                current["submitted_at"]
                if current and current["submitted_at"]
                else (now() if payload.submit else None)
            )
            data["late_days"] = (
                late_days(data["won_on"], submitted_at)
                if data["won_on"] and submitted_at
                else 0
            )
            if payload.submit:
                from academic_credit.selection import selection_instructions
                data["rules_snapshot"] = selection_instructions(campaign)
                data["accepted_at"] = str(now())
            version = (current["version"] if current else payload.version) + 1
            status = "review" if payload.submit else "draft"
            if not payload.submit and current and current["status"] == "revision":
                status = "revision"
            if current:
                await db.execute(
                    "UPDATE ac_records SET version=$2,data=$3::jsonb,status=$4,submitted_at=$5,updated_at=now() WHERE id=$1",
                    payload.id,
                    version,
                    dump(data),
                    status,
                    submitted_at,
                )
            else:
                await db.execute(
                    "INSERT INTO ac_records(id,campaign_id,student_id,kind,version,data,status,submitted_at) VALUES($1,$2,$3,'achievement',$4,$5::jsonb,$6,$7)",
                    payload.id,
                    payload.campaign_id,
                    student["id"],
                    version,
                    dump(data),
                    status,
                    submitted_at,
                )
            record = await self.record(payload.id, db)
            await self.store_version(db, record, user.id, reviewers)
            await self.audit(
                db,
                user.id,
                "achievement.submitted" if payload.submit else "achievement.saved",
                payload.id,
                {"version": version},
            )
            if payload.submit:
                label = f"{data['name']} · {data['educational_group']}\n{achievement_label('student', data)}\n{data['competition']['name']}\n{data['result']}"
                if data["late_days"]:
                    label += f"\nПросрочка: {data['late_days']} дн. Рассмотрение на общих основаниях."
                for member in campaign["config"]["members"]:
                    if member["notify_uploads"]:
                        await self.notify(
                            db,
                            f"upload:{payload.id}:{version}",
                            member["user_id"],
                            "Новая версия достижения\n" + label,
                            record,
                            target="staff",
                        )
                await self.notify(
                    db,
                    f"receipt:{payload.id}:{version}",
                    user.id,
                    "Достижение отправлено на рассмотрение: "
                    + data["competition"]["name"],
                    record,
                )
            return record

    @staticmethod
    def selection_available(campaign):
        return campaign["selection_open"] and (
            not campaign["closes_at"] or campaign["closes_at"] > now()
        )

    async def save_subject(self, user, payload: SubjectSave, *, imported=False):
        initial = await self.record(payload.parent_id)
        async with self.pool.acquire() as db, db.transaction():
            campaign = await self.campaign(initial["campaign_id"], db, lock_mode="SHARE")
            parent = await self.record(payload.parent_id, db, True)
            if imported:
                await self.require_staff(user, db, admin=True)
                if parent["source"] == "student":
                    raise CreditError(
                        "Предмет для загруженного достижения выбирает сам студент", 403
                    )
            elif parent["user_id"] != user.id:
                raise CreditError("Запись не найдена", 404)
            from academic_credit.selection import can_select_basis, selection_instructions
            if not can_select_basis(parent, campaign):
                raise CreditError("Сначала отправьте достижение на рассмотрение")
            if not imported and not self.selection_available(campaign):
                raise CreditError("Выбор предметов закрыт")
            old = await db.fetchrow("SELECT id FROM ac_records WHERE id=$1", payload.id)
            current = await self.record(payload.id, db, True) if old else None
            if not current and payload.version:
                raise CreditError("Заявка не найдена", 404)
            if current and (
                current["parent_id"] != payload.parent_id
                or current["kind"] != "subject"
            ):
                raise CreditError("Запись не найдена", 404)
            if current and current["version"] != payload.version:
                if (
                    current["version"] == payload.version + 1
                    and current["data"].get("course_id") == str(payload.course_id)
                    and current["data"].get("evidence") == payload.evidence
                ):
                    return current
                raise CreditError("Заявка изменилась. Обновите страницу")
            if current and current["status"] not in ("revision", "draft", "rejected"):
                raise CreditError("Предмет уже отправлен на согласование")
            from academic_credit.selection import is_acm_participation
            if is_acm_participation(parent) and (not current or current['status'] == 'rejected'):
                # The campaign has a shared lock. Serialize competing subject
                # choices for this student across different participation records.
                await db.fetchval(
                    "SELECT id FROM ac_students WHERE id=$1 FOR UPDATE", parent["student_id"]
                )
                existing_acm = await db.fetchval(
                    """SELECT child.id FROM ac_records child
                    JOIN ac_records basis ON basis.id=child.parent_id
                    WHERE child.campaign_id=$1 AND child.student_id=$2
                    AND child.kind='subject' AND child.status NOT IN ('rejected','cancelled')
                    AND child.id<>$3 AND basis.kind='achievement' AND basis.source='student'
                    AND basis.data->>'achievement_type'='participation' LIMIT 1""",
                    campaign['id'], parent['student_id'], payload.id,
                )
                if existing_acm:
                    raise CreditError(
                        "Предмет за активность в ACM MISIS уже выбран. За два участия "
                        "можно выбрать один предмет. Откройте «Мои достижения» — "
                        "выбранный предмет показан в блоке ACM MISIS.", 409
                    )
            course = rowdict(
                await db.fetchrow(
                    "SELECT * FROM ac_catalog WHERE id=$1 AND campaign_id=$2 AND kind='course'",
                    payload.course_id,
                    campaign["id"],
                )
            )
            from academic_credit.selection import validate_course_choice
            validate_course_choice(campaign, course, payload, parent["data"].get("educational_group", parent["educational_group"]))
            reviewers = [
                m["user_id"] for m in campaign["config"]["members"] if m["subjects"]
            ]
            if not reviewers:
                raise CreditError("Комиссия по предметам ещё не назначена")
            data = {
                **parent["data"],
                "course_id": str(course["id"]),
                "course": course["data"],
                "course_version": course["version"],
                "evidence": payload.evidence,
                "accepted_rules_version": campaign["rules_version"],
                "rules_snapshot": selection_instructions(campaign),
                "selection_before_review": bool(campaign["config"].get("selection_before_review")),
                "conditions_accepted_at": str(now()),
                "consent_actor": user.id,
                "consent_source": "operator_attestation" if imported else "student",
            }
            if imported and not payload.evidence:
                raise CreditError(
                    "Укажите подтверждение ознакомления студента с условиями"
                )
            version = payload.version + 1
            if current:
                await db.execute(
                    "UPDATE ac_records SET data=$2::jsonb,version=$3,course_key=$4,status='review',updated_at=now() WHERE id=$1",
                    payload.id,
                    dump(data),
                    version,
                    key(course["data"]["name"]),
                )
            else:
                await db.execute(
                    "INSERT INTO ac_records(id,campaign_id,student_id,kind,parent_id,source,data,version,course_key,status,submitted_at) VALUES($1,$2,$3,'subject',$4,$5,$6::jsonb,$7,$8,'review',now())",
                    payload.id,
                    campaign["id"],
                    parent["student_id"],
                    parent["id"],
                    parent["source"],
                    dump(data),
                    version,
                    key(course["data"]["name"]),
                )
            record = await self.record(payload.id, db)
            await self.store_version(db, record, user.id, reviewers)
            await self.audit(
                db, user.id, "subject.submitted", payload.id, {"version": version}
            )
            await self.notify(
                db,
                f"subject-receipt:{payload.id}:{version}",
                parent["user_id"],
                f"Предмет «{course['data']['name']}» отправлен на согласование.",
                record,
            )
            return record

    async def reviewer(self, db, user, record, version, *, allow_approved=False):
        access = await self.authorize(user, record, db, staff=True)
        if (
            access["role"] == "reader"
            or record["version"] != version
            or record["status"] not in (("review", "approved") if allow_approved else ("review",))
        ):
            raise CreditError("Эта версия уже не находится на рассмотрении")
        if not await db.fetchval(
            "SELECT 1 FROM ac_reviews WHERE record_id=$1 AND version=$2 AND reviewer_id=$3",
            record["id"],
            version,
            user.id,
        ):
            raise CreditError("Вы не назначены проверяющим этой версии", 403)

    async def refresh_decision(self, db, record, campaign):
        decisions = await db.fetch(
            "SELECT decision FROM ac_reviews WHERE record_id=$1 AND version=$2",
            record["id"],
            record["version"],
        )
        # Votes confirm the subject choice; eligibility is checked when issuing the order.
        status = review_state([r["decision"] for r in decisions])
        await db.execute(
            "UPDATE ac_records SET status=$2,updated_at=now() WHERE id=$1",
            record["id"],
            status,
        )
        if record['kind'] == 'achievement' and status in ('revision', 'rejected'):
            children = await db.fetch("UPDATE ac_records SET status='cancelled',updated_at=now() WHERE parent_id=$1 AND status NOT IN ('cancelled','rejected','finalized') RETURNING id", record['id'])
            for child in children:
                await self.audit(db, None, 'subject.cancelled_after_basis_decision', child['id'], {'achievement_id': str(record['id']), 'achievement_status': status})
        if status == "approved" and record["status"] != "approved":
            if record["kind"] == "achievement":
                message = f"Достижение «{record['data']['competition']['name']}» подтверждено всей комиссией. Доработки не нужны."
                chosen = await db.fetchval("SELECT 1 FROM ac_records WHERE parent_id=$1 AND status NOT IN ('cancelled','rejected')", record['id'])
                if chosen:
                    message += " Выбранный предмет ожидает решения комиссии."
                elif self.selection_available(campaign):
                    message += " Выберите предмет в разделе «Мои достижения»."
                else:
                    message += " Сроки выбора предметов доступны в разделе «Мои достижения»."
            else:
                course = record["data"]["course"]
                message = f"Выбор предмета «{course['name']}», преподаватель {course['teacher']}, подтверждён комиссией.\nПерезачёт войдёт в итоговый список после проверки достижения и выполнения условий."
            await self.notify(
                db,
                f"approved:{record['id']}:{record['version']}",
                record["user_id"],
                message,
                record,
                "approved",
            )
        return status

    async def review(self, user, record_id, payload: Review):
        initial = await self.record(record_id)
        async with self.pool.acquire() as db, db.transaction():
            campaign = await self.campaign(initial["campaign_id"], db, lock_mode="SHARE")
            record = await self.record(record_id, db, True)
            previous = await db.fetchrow(
                "SELECT decision,reason,changes FROM ac_reviews WHERE record_id=$1 AND version=$2 AND reviewer_id=$3",
                record_id,
                payload.version,
                user.id,
            )
            if (
                record["version"] == payload.version
                and previous
                and all(
                    previous[k] == getattr(payload, k)
                    for k in ("decision", "reason", "changes")
                )
            ):
                await self.authorize(user, record, db, staff=True)
                return record
            await self.reviewer(db, user, record, payload.version)
            await db.execute(
                """UPDATE ac_reviews SET decision=$4,reason=$5,changes=$6,decided_at=now()
                WHERE record_id=$1 AND version=$2 AND reviewer_id=$3""",
                record_id,
                payload.version,
                user.id,
                payload.decision,
                payload.reason,
                payload.changes,
            )
            status = await self.refresh_decision(db, record, campaign)
            await self.audit(
                db,
                user.id,
                "review." + payload.decision,
                record_id,
                payload.model_dump(),
            )
            # Rejections stay in the application and audit without a Telegram receipt.
            if payload.decision == "revision" and status == "revision":
                message = "Заявку нужно исправить." + f"\nПричина: {payload.reason}"
                if payload.changes:
                    message += f"\nЧто исправить: {payload.changes}"
                await self.notify(
                    db,
                    f"decision:{record_id}:{payload.version}:{user.id}",
                    record["user_id"],
                    message,
                    record,
                    status,
                )
            return await self.record(record_id, db)

    async def check(self, user, record_id, payload: ConditionCheck):
        initial = await self.record(record_id)
        async with self.pool.acquire() as db, db.transaction():
            campaign = await self.campaign(initial["campaign_id"], db, lock_mode="SHARE")
            record = await self.record(record_id, db, True)
            await self.reviewer(db, user, record, payload.version, allow_approved=True)
            if (
                record["kind"] != "subject"
                or not record["data"]["course"]["restricted"]
            ):
                raise CreditError("У этой заявки нет специальных условий")
            await db.execute(
                """INSERT INTO ac_checks(record_id,version,reviewer_id,evidence) VALUES($1,$2,$3,$4)
                ON CONFLICT(record_id,version) DO UPDATE SET reviewer_id=$3,evidence=$4,created_at=now()""",
                record_id,
                payload.version,
                user.id,
                payload.evidence,
            )
            await self.audit(
                db, user.id, "condition.verified", record_id, payload.model_dump()
            )
            await self.refresh_decision(db, record, campaign)
            return await self.record(record_id, db)

    async def preliminary(self, user, record_id, version):
        initial = await self.record(record_id)
        async with self.pool.acquire() as db, db.transaction():
            await self.campaign(initial["campaign_id"], db, lock_mode="SHARE")
            record = await self.record(record_id, db, True)
            await self.reviewer(db, user, record, version)
            decisions = [
                r["decision"]
                for r in await db.fetch(
                    "SELECT decision FROM ac_reviews WHERE record_id=$1 AND version=$2",
                    record_id,
                    version,
                )
            ]
            if record["kind"] != "achievement" or not can_preapprove(decisions):
                raise CreditError("Предварительное принятие пока недоступно")
            await self.notify(
                db,
                f"preliminary:{record_id}:{version}",
                record["user_id"],
                f"Достижение «{record['data']['competition']['name']}» предварительно принято. Получено {len(decisions)-1} из {len(decisions)} подтверждений. Ожидаем решение ещё одного члена комиссии. Об окончательном решении сообщим отдельно.",
                record,
                "review",
            )
            await self.audit(
                db, user.id, "preliminary.requested", record_id, {"version": version}
            )

    async def reopen(self, user, record_id, version, reason):
        initial = await self.record(record_id)
        async with self.pool.acquire() as db, db.transaction():
            await self.require_staff(user, db, admin=True)
            await self.campaign(initial["campaign_id"], db, lock_mode="SHARE")
            record = await self.record(record_id, db, True)
            if record["version"] != version or record["status"] == "finalized":
                raise CreditError("Версия изменилась или включена в распоряжение")
            if not reason:
                raise CreditError("Укажите причину повторного рассмотрения")
            if record["kind"] == "achievement":
                children = await db.fetch(
                    "SELECT id,status FROM ac_records WHERE parent_id=$1 AND status NOT IN ('cancelled','rejected')",
                    record_id,
                )
                if any(r["status"] == "finalized" for r in children):
                    raise CreditError("Достижение уже использовано в распоряжении")
                for child in children:
                    await db.execute(
                        "UPDATE ac_records SET status='cancelled',updated_at=now() WHERE id=$1",
                        child["id"],
                    )
            await self.invalidate(db, record, user.id, reason)

    async def students(self, user, query=""):
        access = await self.require_staff(user)
        rows = await self.pool.fetch(
            """SELECT s.*,s.id AS student_id,NULLIF(btrim(p.fio),'') AS private_fio
            FROM ac_students s LEFT JOIN profiles p ON p.user_id=s.user_id
            WHERE s.merged_into IS NULL AND (s.name ILIKE $1 OR p.fio ILIKE $1 OR s.educational_group ILIKE $1 OR s.user_id::text=$2)
            ORDER BY COALESCE(NULLIF(btrim(p.fio),''),s.name)""",
            "%" + query + "%",
            query,
        )
        result = [dict(r) for r in rows if self.in_scope(access, dict(r))]
        for student in result:
            if len((student.get("private_fio") or "").split()) >= 3:
                student["name"] = student["private_fio"]
            else:
                student.pop("private_fio", None)
        return result

    async def update_student(self, user, student_id, data):
        await self.require_staff(user, admin=True)
        async with self.pool.acquire() as db, db.transaction():
            student = rowdict(
                await db.fetchrow(
                    "SELECT * FROM ac_students WHERE id=$1 FOR UPDATE", student_id
                )
            )
            # Explicit matching only: an account is never inferred from a name.
            await db.execute(
                "UPDATE ac_students SET user_id=$2,department=$3,educational_group=$4 WHERE id=$1",
                student_id,
                data.get("user_id", student["user_id"]),
                data.get("department", student["department"]),
                data.get("educational_group", student["educational_group"]),
            )
            await self.audit(
                db,
                user.id,
                "student.matched",
                data={"student_id": str(student_id), **data},
            )

    async def merge_student(self, user, source_id, target_id):
        async with self.pool.acquire() as db, db.transaction():
            await self.require_staff(user, db, admin=True)
            if source_id == target_id:
                raise CreditError("Выберите другой профиль")
            campaigns = await db.fetch(
                "SELECT DISTINCT campaign_id FROM ac_records WHERE student_id=ANY($1::uuid[]) ORDER BY campaign_id",
                [source_id, target_id],
            )
            for campaign in campaigns:
                await self.campaign(campaign["campaign_id"], db, lock_mode="SHARE")
            for identifier in sorted([source_id, target_id], key=str):
                await db.fetchrow(
                    "SELECT id FROM ac_students WHERE id=$1 FOR UPDATE", identifier
                )
            source = rowdict(
                await db.fetchrow("SELECT * FROM ac_students WHERE id=$1", source_id)
            )
            target = rowdict(
                await db.fetchrow("SELECT * FROM ac_students WHERE id=$1", target_id)
            )
            if (
                source["user_id"]
                or source["merged_into"]
                or not target["user_id"]
                or target["merged_into"]
            ):
                raise CreditError(
                    "Объединение доступно только для непривязанной записи из списка и действующего профиля студента"
                )
            await db.execute(
                "UPDATE ac_records SET student_id=$2 WHERE student_id=$1",
                source_id,
                target_id,
            )
            await db.execute(
                "UPDATE ac_students SET merged_into=$2 WHERE id=$1",
                source_id,
                target_id,
            )
            await self.audit(
                db,
                user.id,
                "student.merged",
                data={"source_id": str(source_id), "target_id": str(target_id)},
            )
            if await db.fetchval(
                "SELECT 1 FROM ac_records WHERE student_id=$1 AND source<>'student' AND status='approved'",
                target_id,
            ):
                await self.notify(
                    db,
                    f"merge:{source_id}:{target_id}",
                    target["user_id"],
                    "Ваш профиль связан с утверждённым списком. Основания и согласование предметов доступны в разделе «Мои достижения».",
                )
