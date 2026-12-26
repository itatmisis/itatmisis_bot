"""Manual ACM conditions, shared by a student's participations in one semester."""
from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import Field

from academic_credit.models import CreditError, Input
from academic_credit.selection import is_acm_participation
from academic_credit.service import rowdict


class AcmCheckSave(Input):
    version: int = Field(ge=0)
    participation: Literal['pending', 'passed', 'failed']
    attendance: Literal['pending', 'passed', 'failed']
    practice: Literal['pending', 'passed', 'failed']
    note: str = Field(default='', max_length=1000)


def empty_check():
    return dict(version=0, participation='pending', attendance='pending', practice='pending',
                note='', updated_by=None, updated_by_name=None, updated_at=None)


def is_acm_basis(record):
    return record['kind'] == 'achievement' and (record['source'] == 'acm' or is_acm_participation(record))


def all_conditions_passed(check):
    return bool(check) and all(check[k] == 'passed' for k in ('participation', 'attendance', 'practice'))


async def approval_gate(db, record, parent=None):
    if record['kind'] != 'subject':
        return None
    if parent is None:
        parent = rowdict(await db.fetchrow('SELECT * FROM ac_records WHERE id=$1', record['parent_id']))
    check = await db.fetchrow('SELECT participation,attendance,practice FROM ac_acm_checks WHERE campaign_id=$1 AND student_id=$2', record['campaign_id'], record['student_id'])
    return condition_gate(record, parent, check)


def condition_gate(record, parent, check):
    if not (is_acm_basis(parent) or record['source'] == 'acm'
            or record['source'] == 'student' and record['data'].get('achievement_type') == 'participation'):
        return None
    labels = {'participation': 'участие', 'attendance': 'посещаемость', 'practice': 'нарешка'}
    missing = [label for field, label in labels.items() if not check or check[field] != 'passed']
    return dict(blocked=bool(missing), missing=missing, message=(
        'Для включения в итоговый список подтвердите условия ACM: ' + ', '.join(missing) + '. Проверка доступна в разделе «ACM MISIS».'
        if missing else ''
    ))


def can_edit(access, user, campaign):
    return access['role'] == 'administrator' or any(
        m['user_id'] == user.id and m.get('achievements', True) for m in campaign['config'].get('members', [])
    )


class AcmService:
    def __init__(self, service):
        self.service, self.pool = service, service.pool

    async def access(self, user, db=None):
        access = await self.service.require_staff(user, db)
        if access['role'] not in ('administrator', 'reviewer'):
            raise CreditError('Проверка условий ACM доступна комиссии', 403)
        return access

    async def entries(self, user, campaign_id):
        access = await self.access(user)
        campaign = await self.service.campaign(campaign_id)
        records = await self.service.list_records(user, staff=True, campaign_id=campaign_id)
        groups: dict[UUID, list[dict]] = {}
        for r in records:
            if is_acm_basis(r):
                groups.setdefault(r['student_id'], []).append(r)
        if not groups:
            return []
        # Scope filtering above precedes all lookups of private names and condition marks.
        checks = await self.pool.fetch(
            """SELECT c.*,COALESCE(NULLIF(p.fio,''),u.first_name) AS updated_by_name
            FROM ac_acm_checks c JOIN telegram_users u ON u.id=c.updated_by
            LEFT JOIN profiles p ON p.user_id=u.id
            WHERE c.campaign_id=$1 AND c.student_id=ANY($2::uuid[])""",
            campaign_id, list(groups),
        )
        by_student = {r['student_id']: dict(r) for r in checks}
        contacts = await self.pool.fetch(
            """SELECT s.id,u.username,p.fio FROM ac_students s
            LEFT JOIN telegram_users u ON u.id=s.user_id LEFT JOIN profiles p ON p.user_id=s.user_id
            WHERE s.id=ANY($1::uuid[])""", list(groups),
        )
        by_contact = {r['id']: dict(r) for r in contacts}
        result = []
        for sid, parents in groups.items():
            first = parents[0]
            ids = {p['id'] for p in parents}
            contact = by_contact[sid]
            result.append(dict(
                campaign_id=campaign_id, student_id=sid, user_id=first['user_id'],
                name=contact['fio'] or first['data'].get('name') or first['name'],
                educational_group=first['educational_group'], telegram_username=contact['username'],
                participations=[dict(id=p['id'], title=p['data'].get('competition', {}).get('name', 'Участие ACM'),
                                     result=p['data'].get('result', ''), status=p['status'], version=p['version']) for p in parents],
                subjects=[dict(id=r['id'], name=r['data'].get('course', {}).get('name', ''),
                               teacher=r['data'].get('course', {}).get('teacher', ''), status=r['status'])
                          for r in records if r['kind'] == 'subject' and r['parent_id'] in ids
                          and r['status'] not in ('cancelled', 'rejected')],
                check=by_student.get(sid, empty_check()), can_edit=can_edit(access, user, campaign),
            ))
        return sorted(result, key=lambda r: (r['name'].casefold(), str(r['student_id'])))

    async def save(self, user, campaign_id: int, student_id: UUID, payload: AcmCheckSave):
        async with self.pool.acquire() as db, db.transaction():
            access = await self.access(user, db)
            campaign = await self.service.campaign(campaign_id, db, True)
            if not can_edit(access, user, campaign):
                raise CreditError('Вы не назначены в комиссию по достижениям этого семестра', 403)
            student = await db.fetchrow(
                'SELECT *,id AS student_id FROM ac_students WHERE id=$1 AND merged_into IS NULL FOR UPDATE', student_id,
            )
            if not student or not self.service.in_scope(access, dict(student)):
                raise CreditError('Студент не найден', 404)
            rows = await db.fetch(
                """SELECT r.*,s.user_id,s.name,s.educational_group,s.department
                FROM ac_records r JOIN ac_students s ON s.id=r.student_id
                WHERE r.campaign_id=$1 AND r.student_id=$2 AND r.kind='achievement' AND r.status<>'draft'""",
                campaign_id, student_id,
            )
            parents = [await self.service.published(rowdict(r), db) for r in rows]
            if not any(is_acm_basis(r) for r in parents):
                raise CreditError('В этом семестре студент не подавал участие ACM', 404)
            previous = await db.fetchrow(
                'SELECT * FROM ac_acm_checks WHERE campaign_id=$1 AND student_id=$2 FOR UPDATE', campaign_id, student_id,
            )
            old = dict(previous) if previous else empty_check()
            if old['version'] != payload.version:
                raise CreditError('Проверка уже изменена другим сотрудником. Обновите список и внесите изменения заново.', 409)
            if not all_conditions_passed(payload.model_dump()):
                # Conditions remain editable after subject votes, until order finalization.
                subjects = await db.fetch("SELECT * FROM ac_records WHERE campaign_id=$1 AND student_id=$2 AND kind='subject' AND status='finalized'", campaign_id, student_id)
                for subject in subjects:
                    if await approval_gate(db, rowdict(subject)) is not None:
                        raise CreditError('Перезачёт ACM уже включён в распоряжение. Изменить подтверждённые условия нельзя.')
            saved = dict(await db.fetchrow(
                """INSERT INTO ac_acm_checks(campaign_id,student_id,version,participation,attendance,practice,note,updated_by)
                VALUES($1,$2,$3,$4,$5,$6,$7,$8) ON CONFLICT(campaign_id,student_id) DO UPDATE SET
                version=EXCLUDED.version,participation=EXCLUDED.participation,attendance=EXCLUDED.attendance,
                practice=EXCLUDED.practice,note=EXCLUDED.note,updated_by=EXCLUDED.updated_by,updated_at=now()
                RETURNING *""", campaign_id, student_id, payload.version + 1,
                payload.participation, payload.attendance, payload.practice, payload.note, user.id,
            ))
            await self.service.audit(db, user.id, 'acm.conditions.saved', data=dict(
                campaign_id=campaign_id, student_id=str(student_id), before=old,
                after={**payload.model_dump(), 'version': saved['version']},
            ))
            saved['updated_by_name'] = await db.fetchval(
                "SELECT COALESCE(NULLIF(p.fio,''),u.first_name) FROM telegram_users u LEFT JOIN profiles p ON p.user_id=u.id WHERE u.id=$1", user.id,
            )
            return saved
