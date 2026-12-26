"""Selection launch preview and private rehearsals; rehearsals never create credit records."""
from __future__ import annotations

import json
from copy import deepcopy
from datetime import datetime
from uuid import NAMESPACE_URL, uuid5
from zoneinfo import ZoneInfo

from academic_credit.models import CreditError, key, now


ELIGIBLE = """FROM ac_records r JOIN ac_students s ON s.id=r.student_id JOIN ac_campaigns c ON c.id=r.campaign_id
WHERE r.campaign_id=$1 AND r.kind='achievement' AND (r.status='approved' OR (r.status='review' AND COALESCE((c.config->>'selection_before_review')::boolean,false)))
AND s.user_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM ac_records child
WHERE child.parent_id=r.id AND child.status NOT IN ('rejected','cancelled'))"""


def can_select_basis(record, campaign):
    return record['kind'] == 'achievement' and (record['status'] == 'approved' or (
        record['status'] == 'review' and campaign['config'].get('selection_before_review', False)))


def is_acm_participation(record):
    return (record['kind'] == 'achievement' and record['source'] == 'student'
            and record['data'].get('achievement_type') == 'participation')


def selection_slot(record):
    if is_acm_participation(record):
        return (record['campaign_id'], record['student_id'], 'acm')
    return record['id']


def selection_instructions(campaign):
    rules = campaign['config'].get('rules', '')
    if not campaign['config'].get('selection_before_review', False):
        return rules
    rules = rules.replace('Это ещё не окончательное решение и не открывает выбор предмета.', 'Это еще не окончательное решение.')
    old = 'Когда откроется выбор предметов, бот уведомит студентов с подтверждёнными достижениями. Сроки объявляются отдельно для каждого семестра. Если ваше достижение подтвердят позже, выбрать предмет можно будет после подтверждения, пока выбор открыт.'
    new = 'Когда выбор предметов открыт, предмет можно выбрать и для достижения на рассмотрении. Предмет и достижение рассматриваются отдельно. Выполнение условий проверяется перед включением в итоговый список. Если достижение вернут на исправление или отклонят, выбор предмета отменится.'
    return rules.replace(old, new)


def selection_message(campaign, count):
    text = (f"🎓 {campaign['title']}: открыт выбор предметов для перезачета.\n\n"
            f"Достижений, для которых можно выбрать предмет: {count}.\n"
            "Для каждого достижения выберите предмет и преподавателя, прочитайте условия и отправьте выбор комиссии. "
            "По каждому достижению можно выбрать один предмет. Повторно выбрать тот же предмет по другому достижению нельзя.\n\n"
            "Дождитесь решения комиссии в разделе «Мои достижения».")
    if campaign.get('config', {}).get('selection_before_review', False):
        text += " Предмет можно выбрать до решения по достижению. Предмет и достижение рассматриваются отдельно. Выполнение условий проверяется перед включением в итоговый список."
    if campaign.get('closes_at'):
        text += "\n\nВыбрать предмет нужно до " + campaign['closes_at'].astimezone(ZoneInfo('Europe/Moscow')).strftime('%d.%m.%Y %H:%M') + " (Москва)."
    return text


def validate_course_choice(campaign, course, payload, group):
    if payload.course_version != course['version'] or payload.accepted_rules_version != campaign['rules_version']:
        raise CreditError('Правила изменились. Ознакомьтесь с актуальными условиями')
    if not payload.accepted_conditions:
        raise CreditError('Подтвердите ознакомление с условиями')
    if course['data']['groups'] and group not in course['data']['groups']:
        raise CreditError('Этот вариант предмета предназначен для других групп')


async def queue_selection_notifications(service, db, campaign):
    if not campaign['config'].get('selection_notify_on_open', True):
        return
    rows = await db.fetch('SELECT s.user_id,count(*)::int AS achievements ' + ELIGIBLE + ' GROUP BY s.user_id', campaign['id'])
    for row in rows:
        await service.notify(db, f"selection:{campaign['id']}:{campaign['open_generation']}", row['user_id'], selection_message(campaign, row['achievements']))


class SelectionService:
    def __init__(self, service):
        self.service, self.pool = service, service.pool

    async def summary(self, user):
        rows = await self.service.list_records(user)
        campaigns = {r['id']: r for r in [await self.service.campaign(i) for i in {v['campaign_id'] for v in rows}]}
        parents = {r['id']: r for r in rows if r['kind'] == 'achievement'}
        occupied = {selection_slot(parents[r['parent_id']]) for r in rows
                    if r['kind'] == 'subject' and r['status'] not in ('rejected', 'cancelled') and r['parent_id'] in parents}
        available = len({selection_slot(r) for r in parents.values()
                         if can_select_basis(r, campaigns[r['campaign_id']])
                         and self.service.selection_available(campaigns[r['campaign_id']])} - occupied)
        return {'available': available, 'pending': sum(r['kind'] == 'subject' and r['status'] == 'review' for r in rows),
                'trial_available': bool(await self.pool.fetchval('SELECT 1 FROM ac_selection_trials WHERE user_id=$1', user.id))}

    async def readiness(self, user, campaign_id):
        await self.service.require_staff(user, admin=True)
        campaign = await self.service.campaign(campaign_id)
        audience = dict(await self.pool.fetchrow('WITH eligible AS(SELECT s.user_id,count(*) AS achievements '+ELIGIBLE+" GROUP BY s.user_id) SELECT count(*)::int AS recipients,coalesce(sum(achievements),0)::int AS achievements,count(*) FILTER(WHERE achievements>1)::int AS multiple FROM eligible", campaign_id))
        course_count = await self.pool.fetchval("SELECT count(*) FROM ac_catalog WHERE campaign_id=$1 AND kind='course' AND verified", campaign_id)
        members = [m['user_id'] for m in campaign['config']['members'] if m['subjects']]
        permitted = []
        for uid in members:
            access = await self.service.access(type('User', (), {'id': uid, 'roles': []})())
            if access and access['role'] in ('administrator', 'reviewer'):
                permitted.append(uid)
        pending = await self.pool.fetchval("SELECT count(*) FROM ac_records WHERE campaign_id=$1 AND kind='achievement' AND status='review'", campaign_id)
        blockers = []
        if not members or len(members) != len(permitted): blockers.append('Проверьте назначения и доступ комиссии по предметам.')
        if not course_count: blockers.append('В справочнике нет проверенных предметов.')
        return {**audience, 'pending_achievements': pending, 'verified_courses': course_count, 'reviewers': len(permitted),
                'blockers': blockers, 'message': selection_message(campaign, 2), 'campaign_version': campaign['version']}

    async def trial(self, user, db=None):
        row = await (db or self.pool).fetchrow('SELECT * FROM ac_selection_trials WHERE user_id=$1', user.id)
        if not row:
            raise CreditError('Тест выбора предметов не запущен для вашего аккаунта', 404)
        return dict(row)

    @staticmethod
    def trial_id(user_id, generation, index):
        return uuid5(NAMESPACE_URL, f'itam-selection-trial:{user_id}:{generation}:{index}')

    async def trial_view(self, user):
        trial = await self.trial(user)
        boot = await self.service.bootstrap(user)
        campaign = deepcopy(next(c for c in boot['campaigns'] if c['id'] == trial['campaign_id']))
        campaign.update(selection_open=True, opens_at=None)
        if campaign['closes_at'] and campaign['closes_at'] <= now():
            campaign['closes_at'] = None
        records = []
        for i, title in enumerate(['Тест: хакатон — первое достижение', 'Тест: олимпиада — второе достижение']):
            records.append({'id': str(self.trial_id(user.id, trial['generation'], i)), 'campaign_id': campaign['id'], 'campaign_title': campaign['title'],
                            'student_id': str(self.trial_id(user.id, trial['generation'], 'student')), 'user_id': user.id, 'name': boot['name'],
                            'educational_group': boot['educational_group'], 'department': '', 'kind': 'achievement', 'parent_id': None, 'source': 'student',
                            'status': 'review' if i == 1 and campaign['config'].get('selection_before_review', False) else 'approved', 'version': 1, 'submitted_at': trial['created_at'].isoformat(), 'updated_at': trial['created_at'].isoformat(),
                            'data': {'name': boot['name'], 'educational_group': boot['educational_group'], 'competition': {'name': title},
                                     'result': 'Призовое место · тестовые данные', 'description': 'Личный тест выбора предметов. В реестр и распоряжения не попадает.', 'artifacts': []}})
        choices = json.loads(trial['choices']) if isinstance(trial['choices'], str) else trial['choices']
        records += choices
        for record in records:
            for field in ('submitted_at', 'updated_at'):
                if record.get(field):
                    record[field] = datetime.fromisoformat(record[field]).isoformat()
        return {'bootstrap': {**boot, 'campaigns': [campaign]}, 'records': records, 'generation': trial['generation']}

    async def start_trial(self, user, campaign_id):
        async with self.pool.acquire() as db, db.transaction():
            await self.service.require_staff(user, db, admin=True)
            campaign = await self.service.campaign(campaign_id, db)
            row = await db.fetchrow("""INSERT INTO ac_selection_trials(user_id,campaign_id) VALUES($1,$2)
                ON CONFLICT(user_id) DO UPDATE SET campaign_id=$2,generation=ac_selection_trials.generation+1,choices='[]',created_at=now(),updated_at=now() RETURNING *""", user.id, campaign_id)
            await self.service.notify(db, f"selection-trial:{campaign_id}:{row['generation']}", user.id,
                                      '🧪 Личный тест. Это демонстрация, рабочие заявки не создаются.\n\n' + selection_message(campaign, 2))
            await self.service.audit(db, user.id, 'selection.trial_started', data={'campaign_id': campaign_id, 'generation': row['generation']})
        return await self.trial_view(user)

    async def save_trial_subject(self, user, payload):
        from academic_credit.service import rowdict
        async with self.pool.acquire() as db, db.transaction():
            await db.fetchrow('SELECT user_id FROM ac_selection_trials WHERE user_id=$1 FOR UPDATE', user.id)
            trial = await self.trial(user, db)
            parents = [self.trial_id(user.id, trial['generation'], i) for i in range(2)]
            if payload.parent_id not in parents: raise CreditError('Тест обновился. Вернитесь к списку достижений.')
            campaign = await self.service.campaign(trial['campaign_id'], db)
            proposed = getattr(payload, 'proposed_course', None)
            if proposed is not None:
                if not proposed.teacher:
                    raise CreditError('Укажите преподавателя')
                course = {'id': payload.course_id, 'version': 1, 'data': proposed.model_dump(mode='json'), 'verified': False}
            else:
                course = rowdict(await db.fetchrow("SELECT * FROM ac_catalog WHERE id=$1 AND campaign_id=$2 AND kind='course'", payload.course_id, campaign['id']))
            boot = await self.service.bootstrap(user, db)
            validate_course_choice(campaign, course, payload, boot['educational_group'])
            choices = json.loads(trial['choices']) if isinstance(trial['choices'], str) else trial['choices']
            existing = next((r for r in choices if r['parent_id'] == str(payload.parent_id)), None)
            if existing:
                if existing['data']['course_id'] == str(payload.course_id): return existing
                raise CreditError('Для этого достижения предмет уже отправлен на согласование.')
            if any(key(r['data']['course']['name']) == key(course['data']['name']) for r in choices):
                raise CreditError('Этот предмет уже выбран по другому достижению. Выберите другой предмет.')
            if payload.version != 0: raise CreditError('Тестовая заявка изменилась. Обновите страницу.')
            parent_index = parents.index(payload.parent_id)
            saved = {'id': str(self.trial_id(user.id, trial['generation'], 'subject-' + str(parent_index))), 'parent_id': str(payload.parent_id),
                     'campaign_id': campaign['id'], 'campaign_title': campaign['title'], 'student_id': '', 'user_id': user.id, 'name': boot['name'],
                     'educational_group': boot['educational_group'], 'department': '', 'kind': 'subject', 'source': 'student', 'status': 'review',
                     'version': 1, 'submitted_at': now().isoformat(), 'updated_at': now().isoformat(), 'data': {'course_id': str(course['id']), 'course': course['data'],
                     'course_version': course['version'], 'evidence': payload.evidence, 'rules_snapshot': campaign['config']['rules'], 'accepted_rules_version': campaign['rules_version']}}
            choices.append(saved)
            await db.execute('UPDATE ac_selection_trials SET choices=$2::jsonb,updated_at=now() WHERE user_id=$1', user.id, json.dumps(choices, ensure_ascii=False))
            return saved
