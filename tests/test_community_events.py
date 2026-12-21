from __future__ import annotations

import unittest
from datetime import UTC, datetime, timedelta

from community.access import ResourceScope, has_permission, has_permission_in_any_scope
from community.events import (
    EventCreate,
    EventDeletionBlocked,
    EventService,
    EventUpdate,
    MyActivity,
    OccurrenceCreate,
    OccurrenceView,
)
from community.models import AuthenticatedUser, RoleAssignment
from community.roles import RoleGrant


class FakeAudit:
    def __init__(self) -> None:
        self.entries: list[dict[str, object]] = []

    async def record(self, **entry: object) -> int:
        self.entries.append(entry)
        return len(self.entries)


class FakeEventRepository:
    def __init__(self) -> None:
        self.created: EventCreate | None = None
        self.updated: EventUpdate | None = None
        self.deleted = False
        self.deletion_blocked = False
        self.plans: set[tuple[int, int]] = set()

    async def list_events(self, **kwargs: object) -> list[object]:
        return []

    async def get_event(
        self,
        *,
        event_id: int,
        user_id: int,
        include_unpublished: bool = False,
    ) -> object:
        from community.events import EventDetails, OccurrenceView

        assert self.created is not None
        occurrence = self.created.occurrences[0]
        occurrence_view = OccurrenceView(
            id=10,
            starts_at=occurrence.starts_at,
            ends_at=occurrence.ends_at,
            place_name=occurrence.place_name,
            place_details=occurrence.place_details,
            status="scheduled",
        )
        return EventDetails(
            id=event_id,
            community_id=self.created.community_id,
            campaign_id=self.created.campaign_id,
            series_id=self.created.series_id,
            slug=self.created.slug,
            title=self.created.title,
            summary=self.created.summary,
            description=self.created.description,
            cover_image_url=self.created.cover_image_url,
            event_type=self.created.event_type,
            participation_policy=self.created.participation_policy,
            capacity=self.created.capacity,
            approval_required=self.created.approval_required,
            team_registration_enabled=self.created.team_registration_enabled,
            waitlist_enabled=self.created.waitlist_enabled,
            base_points=self.created.base_points,
            bonus_points_limit=self.created.bonus_points_limit,
            alumni_relevant=self.created.alumni_relevant,
            hidden_from_public=self.created.hidden_from_public,
            status="draft",
            next_occurrence=occurrence_view,
            occurrences=[occurrence_view],
        )

    async def create_event(self, *, payload: EventCreate, actor_id: int) -> int:
        self.created = payload
        return 1

    async def update_event(self, *, event_id: int, payload: EventUpdate) -> bool:
        self.updated = payload
        return True

    async def delete_event(self, *, event_id: int) -> bool:
        if self.deletion_blocked:
            raise EventDeletionBlocked("event has participant activity")
        self.deleted = True
        return True

    async def create_occurrence(
        self, *, event_id: int, payload: OccurrenceCreate
    ) -> OccurrenceView:
        return OccurrenceView(
            id=11,
            starts_at=payload.starts_at,
            ends_at=payload.ends_at,
            place_name=payload.place_name,
            place_details=payload.place_details,
            status="scheduled",
        )

    async def get_event_scope(self, event_id: int) -> tuple[int, None, None, None]:
        return 1, None, None, None

    async def get_approved_places(self, event_id: int) -> int:
        return 0

    async def set_plan(
        self,
        *,
        occurrence_id: int,
        user_id: int,
        planned: bool,
        source: str = "mini_app",
    ) -> bool:
        key = occurrence_id, user_id
        if planned:
            self.plans.add(key)
        else:
            self.plans.discard(key)
        return True

    async def get_my_activity(self, *, user_id: int) -> MyActivity:
        return MyActivity()


class EventDomainTests(unittest.IsolatedAsyncioTestCase):
    def payload(self, **overrides: object) -> EventCreate:
        starts_at = datetime(2026, 9, 1, 15, 0, tzinfo=UTC)
        values: dict[str, object] = {
            "community_id": 1,
            "slug": "open-lecture",
            "title": "Открытая лекция",
            "participation_policy": "open",
            "occurrences": [
                {
                    "starts_at": starts_at,
                    "ends_at": starts_at + timedelta(hours=2),
                    "place_name": "А-10",
                }
            ],
        }
        values.update(overrides)
        return EventCreate.model_validate(values)

    async def test_open_event_is_created_without_registration_requirement(self) -> None:
        repository = FakeEventRepository()
        audit = FakeAudit()
        service = EventService(repository, audit)  # type: ignore[arg-type]

        event = await service.create_event(self.payload(), actor_id=42)

        self.assertEqual(event.participation_policy, "open")
        self.assertIsNone(event.capacity)
        self.assertEqual(audit.entries[0]["action"], "event.created")

    async def test_plan_is_idempotent_and_separate_from_attendance(self) -> None:
        repository = FakeEventRepository()
        service = EventService(repository, FakeAudit())  # type: ignore[arg-type]

        await service.set_plan(10, user_id=42, planned=True)
        await service.set_plan(10, user_id=42, planned=True)

        self.assertEqual(repository.plans, {(10, 42)})

    def test_limited_event_requires_capacity(self) -> None:
        with self.assertRaises(ValueError):
            self.payload(participation_policy="limited")

    def test_application_event_can_accept_requests_without_a_capacity_limit(self) -> None:
        event = self.payload(
            participation_policy="application",
            approval_required=True,
        )

        self.assertIsNone(event.capacity)

    def test_application_requires_moderation_and_limited_keeps_both_modes(self) -> None:
        self.assertTrue(self.payload(participation_policy="application").approval_required)
        with self.assertRaisesRegex(ValueError, "require approval"):
            self.payload(participation_policy="application", approval_required=False)
        with self.assertRaisesRegex(ValueError, "cannot require approval"):
            self.payload(approval_required=True)
        for flag in (False, True):
            with self.subTest(approval_required=flag):
                event = self.payload(participation_policy="limited", capacity=4, approval_required=flag)
                self.assertEqual(event.approval_required, flag)

    def test_event_type_is_trimmed_before_length_checks(self) -> None:
        self.assertEqual(self.payload(event_type="  competition\t").event_type, "competition")
        self.assertEqual(EventUpdate(event_type=" " + "x" * 64).event_type, "x" * 64)
        for value in ("   ", "x" * 65, None):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.payload(event_type=value)
            with self.subTest(value=value), self.assertRaises(ValueError):
                EventUpdate.model_validate({"event_type": value})

    def test_create_does_not_ignore_unsupported_status(self) -> None:
        for value in ("cancelled", "archived", "completed"):
            with self.subTest(status=value), self.assertRaises(ValueError):
                self.payload(status=value, registration_open=True)

    def test_custom_application_form_is_validated_and_normalized(self) -> None:
        event = self.payload(
            participation_policy="limited",
            capacity=50,
            application_form=[
                {
                    "id": "misis_email",
                    "label": "Почта МИСИС",
                    "type": "email",
                    "email_domain": "@EDU.MISIS.RU",
                },
                {
                    "id": "role",
                    "label": "Роль",
                    "type": "select",
                    "options": ["Разработка", "Дизайн"],
                },
            ],
        )

        self.assertEqual(event.application_form[0].email_domain, "edu.misis.ru")
        self.assertEqual(event.application_form[1].options, ["Разработка", "Дизайн"])

    def test_open_event_cannot_have_an_application_form(self) -> None:
        with self.assertRaises(ValueError):
            self.payload(
                application_form=[{"id": "name", "label": "Имя"}],
            )

    def test_custom_application_form_rejects_duplicate_ids(self) -> None:
        with self.assertRaises(ValueError):
            self.payload(
                participation_policy="application",
                capacity=50,
                application_form=[
                    {"id": "role", "label": "Роль"},
                    {"id": "role", "label": "Другая роль"},
                ],
            )

    def test_naive_occurrence_time_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            self.payload(
                occurrences=[
                    {
                        "starts_at": datetime(2026, 9, 1, 15, 0),
                        "ends_at": datetime(2026, 9, 1, 16, 0),
                    }
                ]
            )

    async def test_every_event_setting_can_be_updated(self) -> None:
        repository = FakeEventRepository()
        audit = FakeAudit()
        service = EventService(repository, audit)  # type: ignore[arg-type]
        repository.created = self.payload(campaign_id=7, series_id=8)
        update = EventUpdate.model_validate(
            {
                "campaign_id": None,
                "series_id": None,
                "slug": "updated-lecture",
                "title": "Обновлённая лекция",
                "summary": "Новый анонс",
                "description": "Полное новое описание",
                "cover_image_url": "https://itatmisis.ru/uploads/event.webp",
                "event_type": "workshop",
                "participation_policy": "limited",
                "capacity": 60,
                "capacity_unit": "teams",
                "approval_required": True,
                "team_registration_enabled": True,
                "waitlist_enabled": True,
                "application_form": [
                    {"id": "experience", "label": "Опыт", "type": "textarea"}
                ],
                "base_points": 15,
                "bonus_points_limit": 25,
                "alumni_relevant": True,
                "status": "draft",
                "activity_origin": "own",
                "activity_type_id": 3,
                "semester_id": 2,
                "lead_club_id": 4,
                "participating_club_ids": [5, 6],
                "partner_ids": [],
            }
        )

        await service.update_event(1, update, actor_id=42)

        assert repository.updated is update
        self.assertIsNone(repository.updated.campaign_id)
        self.assertIsNone(repository.updated.series_id)
        self.assertEqual(repository.updated.slug, "updated-lecture")
        self.assertEqual(repository.updated.event_type, "workshop")
        self.assertEqual(
            repository.updated.cover_image_url,
            "https://itatmisis.ru/uploads/event.webp",
        )
        self.assertEqual(repository.updated.base_points, 15)
        self.assertEqual(repository.updated.bonus_points_limit, 25)
        self.assertEqual(repository.updated.application_form[0].id, "experience")
        self.assertTrue(repository.updated.alumni_relevant)
        self.assertEqual(audit.entries[-1]["action"], "event.updated")
        self.assertIn("base_points", audit.entries[-1]["details"]["fields"])

    def test_event_cover_requires_https(self) -> None:
        with self.assertRaises(ValueError):
            self.payload(cover_image_url="http://example.com/event.jpg")

    async def test_additional_occurrence_is_created_and_audited(self) -> None:
        repository = FakeEventRepository()
        audit = FakeAudit()
        service = EventService(repository, audit)  # type: ignore[arg-type]
        starts_at = datetime(2026, 9, 8, 15, 0, tzinfo=UTC)

        occurrence = await service.create_occurrence(
            1,
            OccurrenceCreate(
                starts_at=starts_at,
                ends_at=starts_at + timedelta(hours=2),
                place_name="Б-2",
                place_details="Второй этаж",
            ),
            actor_id=42,
        )

        self.assertIsNotNone(occurrence)
        self.assertEqual(occurrence.place_name, "Б-2")
        self.assertEqual(audit.entries[-1]["action"], "event_occurrence.created")

    async def test_unused_event_can_be_deleted_and_is_audited(self) -> None:
        repository = FakeEventRepository()
        repository.created = self.payload()
        audit = FakeAudit()
        service = EventService(repository, audit)  # type: ignore[arg-type]

        deleted = await service.delete_event(1, actor_id=42)

        self.assertTrue(deleted)
        self.assertTrue(repository.deleted)
        self.assertEqual(audit.entries[-1]["action"], "event.deleted")
        self.assertEqual(audit.entries[-1]["details"]["title"], "Открытая лекция")

    async def test_event_with_activity_is_not_deleted_or_audited(self) -> None:
        repository = FakeEventRepository()
        repository.created = self.payload()
        repository.deletion_blocked = True
        audit = FakeAudit()
        service = EventService(repository, audit)  # type: ignore[arg-type]

        with self.assertRaises(EventDeletionBlocked):
            await service.delete_event(1, actor_id=42)

        self.assertFalse(repository.deleted)
        self.assertEqual(audit.entries, [])


class ScopedAccessTests(unittest.TestCase):
    def test_user_can_combine_roles_and_scope_is_enforced(self) -> None:
        user = AuthenticatedUser(
            id=42,
            first_name="Даниил",
            roles=[
                RoleAssignment(
                    role="content_editor", scope_type="community", scope_id=1
                ),
                RoleAssignment(role="event_organizer", scope_type="event", scope_id=99),
            ],
        )

        self.assertTrue(
            has_permission(user, "events.write", ResourceScope(community_id=1))
        )
        self.assertTrue(
            has_permission(user, "attendance.manage", ResourceScope(event_id=99))
        )
        self.assertFalse(
            has_permission(user, "attendance.manage", ResourceScope(event_id=100))
        )

    def test_course_teacher_can_check_in_only_their_course_lessons(self) -> None:
        user = AuthenticatedUser(
            id=43,
            first_name="Преподаватель",
            roles=[
                RoleAssignment(
                    role="course_teacher", scope_type="series", scope_id=7
                )
            ],
        )

        self.assertTrue(
            has_permission(user, "attendance.manage", ResourceScope(series_id=7))
        )
        self.assertTrue(
            has_permission(user, "points.manage", ResourceScope(series_id=7))
        )
        self.assertFalse(
            has_permission(user, "attendance.manage", ResourceScope(series_id=8))
        )
        self.assertTrue(has_permission_in_any_scope(user, "events.write"))

    def test_course_roles_require_course_scopes(self) -> None:
        teacher = RoleGrant(
            user_id=43,
            role="course_teacher",
            scope_type="series",
            scope_id=7,
        )
        admin = RoleGrant(
            user_id=44,
            role="course_admin",
            scope_type="community",
            scope_id=1,
        )

        self.assertEqual(teacher.scope_id, 7)
        self.assertEqual(admin.scope_id, 1)
        with self.assertRaises(ValueError):
            RoleGrant(
                user_id=43,
                role="course_teacher",
                scope_type="community",
                scope_id=1,
            )


if __name__ == "__main__":
    unittest.main()
