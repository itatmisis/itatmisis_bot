from __future__ import annotations

import unittest
from datetime import UTC, datetime, timedelta

from community.attendance import (
    AttendanceDisplayLinkRecord,
    AttendanceDisplayLinkSigner,
    AttendanceResult,
    AttendanceService,
    AttendanceSession,
    PointsAccount,
    QrChallengeError,
    QrChallengeSigner,
)
from repositories.community.attendance import PostgresAttendanceRepository


class FakeAudit:
    async def record(self, **entry: object) -> int:
        return 1


class FakeAttendanceRepository:
    def __init__(self, session: AttendanceSession) -> None:
        self.session = session
        self.self_checkins: list[tuple[int, int]] = []
        self.open_session_calls = 0

    async def open_session(self, **kwargs: object) -> AttendanceSession:
        self.open_session_calls += 1
        return self.session

    async def close_session(self, **kwargs: object) -> bool:
        return True

    async def get_session(self, session_id: int) -> AttendanceSession | None:
        return self.session if session_id == self.session.id else None

    async def get_open_session(self, occurrence_id: int) -> AttendanceSession | None:
        return self.session if occurrence_id == self.session.occurrence_id else None

    async def get_occurrence_scope(
        self, occurrence_id: int
    ) -> tuple[int, int, None, None, None]:
        return 1, 2, None, None, None

    async def self_check_in(
        self, *, payload: object, user_id: int, now: datetime
    ) -> AttendanceResult:
        occurrence_id = getattr(payload, "occurrence_id")
        self.self_checkins.append((occurrence_id, user_id))
        return AttendanceResult(
            attendance_id=1,
            occurrence_id=occurrence_id,
            user_id=user_id,
            source="self_qr",
            checked_in_at=now,
            awarded_points=1,
            already_checked_in=False,
        )

    async def manual_check_in(self, **kwargs: object) -> AttendanceResult:
        raise NotImplementedError

    async def revoke_attendance(self, **kwargs: object) -> bool:
        return True

    async def grant_bonus(self, **kwargs: object) -> object:
        raise NotImplementedError

    async def get_points(self, **kwargs: object) -> PointsAccount:
        return PointsAccount(balance=0)

    async def get_leaderboard(self, **kwargs: object) -> list[object]:
        return []


class CapturingPool:
    def __init__(self) -> None:
        self.query = ""

    async def fetchrow(self, query: str, *_args: object) -> None:
        self.query = query
        return None


class QrChallengeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.now = datetime(2026, 9, 1, 15, 0, 1, tzinfo=UTC)
        self.session = AttendanceSession(
            id=7,
            occurrence_id=11,
            event_id=3,
            community_id=1,
            status="open",
            challenge_version=1,
            challenge_nonce="nonce-that-is-long-enough",
            opened_at=self.now - timedelta(minutes=5),
            closes_at=self.now + timedelta(hours=1),
        )
        self.signer = QrChallengeSigner("a-strong-application-secret", ttl_seconds=15)
        self.display_signer = AttendanceDisplayLinkSigner(
            "a-strong-application-secret"
        )

    def test_signed_challenge_is_short_lived_and_verifiable(self) -> None:
        challenge = self.signer.issue(self.session, now=self.now)
        payload = self.signer.verify(challenge.token, now=self.now)

        self.assertEqual(payload.session_id, self.session.id)
        self.assertEqual(payload.occurrence_id, self.session.occurrence_id)
        self.assertLessEqual((challenge.expires_at - self.now).total_seconds(), 15)

    def test_challenge_rotates_between_time_buckets(self) -> None:
        first = self.signer.issue(self.session, now=self.now)
        second = self.signer.issue(self.session, now=self.now + timedelta(seconds=15))

        self.assertNotEqual(first.token, second.token)

    def test_tampered_and_expired_challenge_is_rejected(self) -> None:
        challenge = self.signer.issue(self.session, now=self.now)
        with self.assertRaises(QrChallengeError):
            self.signer.verify(challenge.token + "x", now=self.now)
        with self.assertRaises(QrChallengeError):
            self.signer.verify(challenge.token, now=challenge.expires_at)

    def test_static_display_link_is_stable_and_tamper_proof(self) -> None:
        record = AttendanceDisplayLinkRecord(
            id=4,
            occurrence_id=self.session.occurrence_id,
            token_nonce="display-nonce-that-is-long-enough",
            created_at=self.now,
            expires_at=self.now + timedelta(hours=2),
        )
        first = self.display_signer.issue(record)
        second = self.display_signer.issue(record)

        self.assertEqual(first, second)
        payload = self.display_signer.verify(first, now=self.now)
        self.assertEqual(payload.link_id, record.id)
        self.assertEqual(payload.nonce, record.token_nonce)
        with self.assertRaises(QrChallengeError):
            self.display_signer.verify(first + "x", now=self.now)
        with self.assertRaises(QrChallengeError):
            self.display_signer.verify(first, now=self.now + timedelta(hours=2))

    async def test_self_check_in_does_not_require_a_plan(self) -> None:
        repository = FakeAttendanceRepository(self.session)
        service = AttendanceService(
            repository,  # type: ignore[arg-type]
            FakeAudit(),  # type: ignore[arg-type]
            self.signer,
            self.display_signer,
        )
        challenge = self.signer.issue(self.session, now=self.now)

        result = await service.self_check_in(challenge.token, user_id=42, now=self.now)

        self.assertEqual(result.awarded_points, 1)
        self.assertEqual(repository.self_checkins, [(11, 42)])

    async def test_open_session_resumes_an_existing_session(self) -> None:
        repository = FakeAttendanceRepository(self.session)
        service = AttendanceService(
            repository,  # type: ignore[arg-type]
            FakeAudit(),  # type: ignore[arg-type]
            self.signer,
            self.display_signer,
        )

        result = await service.open_session(
            self.session.occurrence_id,
            actor_id=1,
            duration_seconds=600,
            now=self.now,
        )

        self.assertEqual(result, self.session)
        self.assertEqual(repository.open_session_calls, 0)

    async def test_signed_display_link_can_resolve_for_hidden_stand_event(self) -> None:
        pool = CapturingPool()
        repository = PostgresAttendanceRepository(pool)  # type: ignore[arg-type]

        await repository.resolve_display_link(
            link_id=4,
            token_nonce="display-nonce-that-is-long-enough",
        )

        self.assertNotIn("event.hidden_from_public", pool.query)


if __name__ == "__main__":
    unittest.main()
