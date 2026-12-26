from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import secrets
from datetime import UTC, datetime, timedelta
from typing import Literal, Protocol
from uuid import UUID

from pydantic import BaseModel, Field

from services.audit import AdminAuditService


log = logging.getLogger(__name__)


class AttendanceError(ValueError):
    def __init__(self, message: str, *, code: str = "attendance_error",
                 occurrence_id: int | None = None,
                 expired_by_seconds: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.occurrence_id = occurrence_id
        self.expired_by_seconds = expired_by_seconds


class AttendanceNotFound(AttendanceError):
    pass


class AttendanceConflict(AttendanceError):
    pass


class QrChallengeError(AttendanceError):
    pass


class AttendanceSession(BaseModel):
    id: int
    occurrence_id: int
    event_id: int
    community_id: int
    campaign_id: int | None = None
    series_id: int | None = None
    status: Literal["open", "closed"]
    challenge_version: int
    challenge_nonce: str
    opened_at: datetime
    closes_at: datetime
    closed_at: datetime | None = None


class QrChallenge(BaseModel):
    token: str
    expires_at: datetime
    refresh_after_seconds: int
    issued_at: datetime | None = None


class AttendanceDisplayLinkRecord(BaseModel):
    id: int
    occurrence_id: int
    token_nonce: str
    created_at: datetime
    expires_at: datetime


class AttendanceDisplayLink(BaseModel):
    occurrence_id: int
    token: str
    created_at: datetime
    expires_at: datetime
    url: str = ""



class CheckinSchedule(BaseModel):
    label: str = Field(min_length=1, max_length=80, pattern=r"\S")
    anchor: Literal["start", "end"] = "start"
    offset_minutes: int = Field(default=0, ge=-1440, le=1440)
    duration_minutes: int = Field(ge=1, le=1440)


class ScheduledCheckin(CheckinSchedule):
    key: UUID
    opened_at: datetime
    closes_at: datetime
    url: str = ""


class NamedCheckinDisplay(BaseModel):
    session: AttendanceSession
    title: str
    label: str
    place: str | None
    lesson_start: datetime
    lesson_end: datetime
    duration_minutes: int


class AttendanceDisplaySnapshot(BaseModel):
    occurrence_id: int
    event_title: str
    starts_at: datetime
    ends_at: datetime
    place_name: str | None = None
    schedule_label: str | None = None
    control_version: int | None = None
    duration_minutes: int | None = None
    accepting_until: datetime | None = None
    checkin_open: bool
    challenge: QrChallenge | None = None


class QrPayload(BaseModel):
    session_id: int = Field(alias="s")
    occurrence_id: int = Field(alias="o")
    version: int = Field(alias="v")
    nonce: str = Field(alias="n")
    expires_at: int = Field(alias="e")


class AttendanceDisplayTokenPayload(BaseModel):
    link_id: int = Field(alias="i")
    nonce: str = Field(alias="n")
    expires_at: int = Field(alias="e")


class AttendanceResult(BaseModel):
    attendance_id: int
    occurrence_id: int
    user_id: int
    source: Literal["self_qr", "manual", "import"]
    checked_in_at: datetime
    awarded_points: int
    already_checked_in: bool
    # Snapshotted with the mutation, never exposed in the public API response.
    tracking_community_id: int | None = Field(default=None, exclude=True)
    has_active_application: bool = Field(default=False, exclude=True)


class PointsEntry(BaseModel):
    id: int
    campaign_id: int | None = None
    event_id: int | None = None
    occurrence_id: int | None = None
    delta: int
    reason: str
    source_type: str
    created_at: datetime


class PointsAccount(BaseModel):
    balance: int
    achievement_count: int = 0
    entries: list[PointsEntry] = Field(default_factory=list)


class LeaderboardEntry(BaseModel):
    place: int
    user_id: int
    display_name: str
    educational_group: str | None = None
    points: int


class GroupLeaderboardEntry(BaseModel):
    place: int
    educational_group: str
    participants: int
    points: int


class AttendanceParticipant(BaseModel):
    occurrence_id: int
    user_id: int
    display_name: str
    username: str | None = None
    educational_group: str | None = None
    source: str
    status: str


class AttendanceRecordView(AttendanceParticipant):
    checkins: list[str] = Field(default_factory=list)
    id: int
    checked_in_at: datetime


AttendanceExportScope = Literal["occurrence", "event", "series"]


class AttendanceExportRecord(AttendanceParticipant):
    id: int | None
    checked_in_at: datetime | None
    registration_kind: str | None = None
    event_title: str
    starts_at: datetime


class UserLookup(BaseModel):
    id: int
    display_name: str
    username: str | None = None
    educational_group: str | None = None


class AttendanceRepository(Protocol):

    async def list_scheduled_checkins(self, occurrence_id: int) -> list[ScheduledCheckin]:
        ...

    async def save_scheduled_checkin(self, occurrence_id: int, key: UUID, schedule: CheckinSchedule, actor_id: int) -> None:
        ...

    async def remove_scheduled_checkin(self, occurrence_id: int, key: UUID) -> bool:
        ...

    async def change_display_state(self, key: UUID, *, opened: bool, version: int) -> bool:
        ...

    async def scheduled_display(self, key: UUID) -> NamedCheckinDisplay | None:
        ...


    async def open_session(
        self,
        *,
        occurrence_id: int,
        opened_by: int,
        challenge_nonce: str,
        closes_at: datetime,
    ) -> AttendanceSession:
        ...

    async def close_session(
        self,
        *,
        session_id: int,
        closed_by: int,
        closed_at: datetime,
    ) -> bool:
        ...

    async def get_session(self, session_id: int) -> AttendanceSession | None:
        ...

    async def get_open_session(self, occurrence_id: int) -> AttendanceSession | None:
        ...

    async def create_display_link(
        self,
        *,
        occurrence_id: int,
        created_by: int,
        token_nonce: str,
        expires_at: datetime,
    ) -> AttendanceDisplayLinkRecord:
        ...

    async def get_display_link(
        self, occurrence_id: int
    ) -> AttendanceDisplayLinkRecord | None:
        ...

    async def revoke_display_link(
        self, *, occurrence_id: int, revoked_by: int, revoked_at: datetime
    ) -> bool:
        ...

    async def resolve_display_link(
        self, *, link_id: int, token_nonce: str
    ) -> tuple[AttendanceDisplayLinkRecord, str, datetime, datetime, str | None, AttendanceSession | None] | None:
        ...

    async def get_occurrence_scope(
        self,
        occurrence_id: int,
    ) -> tuple[int, int, int | None, int | None, int | None] | None:
        ...

    async def self_check_in(
        self,
        *,
        payload: QrPayload,
        user_id: int,
        now: datetime,
    ) -> AttendanceResult:
        ...

    async def manual_check_in(
        self,
        *,
        occurrence_id: int,
        user_id: int,
        checked_in_by: int,
        now: datetime,
    ) -> AttendanceResult:
        ...

    async def revoke_attendance(
        self,
        *,
        attendance_id: int,
        revoked_by: int,
        reason: str,
        now: datetime,
    ) -> bool:
        ...

    async def get_attendance_occurrence_id(self, attendance_id: int) -> int | None:
        ...

    async def list_attendance(
        self, *, occurrence_id: int
    ) -> list[AttendanceRecordView]:
        ...

    async def list_attendance_for_export(
        self, *, scope: AttendanceExportScope, resource_id: int
    ) -> list[AttendanceExportRecord]:
        ...

    async def search_users(self, *, query: str, limit: int) -> list[UserLookup]:
        ...

    async def grant_bonus(
        self,
        *,
        occurrence_id: int,
        user_id: int,
        points: int,
        reason: str,
        idempotency_key: str,
        created_by: int,
        now: datetime,
    ) -> PointsEntry:
        ...

    async def get_points(
        self, *, user_id: int, campaign_id: int | None
    ) -> PointsAccount:
        ...

    async def get_leaderboard(
        self,
        *,
        campaign_id: int,
        limit: int,
    ) -> list[LeaderboardEntry]:
        ...

    async def get_group_leaderboard(
        self,
        *,
        campaign_id: int,
        limit: int,
    ) -> list[GroupLeaderboardEntry]:
        ...


def _b64encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def _b64decode(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    try:
        return base64.b64decode(
            value + padding,
            altchars=b"-_",
            validate=True,
        )
    except (ValueError, TypeError) as error:
        raise QrChallengeError("QR challenge encoding is invalid") from error


class QrChallengeSigner:
    def __init__(self, secret: str, ttl_seconds: int = 45,
                 grace_seconds: int = 0) -> None:
        if len(secret) < 16:
            raise ValueError("application secret must contain at least 16 characters")
        if not 5 <= ttl_seconds <= 60:
            raise ValueError("QR challenge TTL must be between 5 and 60 seconds")
        if not 0 <= grace_seconds <= 30:
            raise ValueError("QR challenge grace must be between 0 and 30 seconds")
        self.ttl_seconds = ttl_seconds
        self.grace_seconds = grace_seconds
        self.key = hmac.new(
            secret.encode("utf-8"),
            b"itam-attendance-qr-v1",
            hashlib.sha256,
        ).digest()

    def issue(
        self,
        session: AttendanceSession,
        *,
        now: datetime | None = None,
    ) -> QrChallenge:
        current_time = now or datetime.now(UTC)
        if current_time.tzinfo is None:
            current_time = current_time.replace(tzinfo=UTC)
        if session.status != "open" or not session.opened_at <= current_time < session.closes_at:
            raise QrChallengeError("attendance session is closed")

        timestamp = int(current_time.timestamp())
        expires_at = min(
            datetime.fromtimestamp(timestamp + self.ttl_seconds, tz=UTC),
            session.closes_at,
        )
        payload = QrPayload(
            s=session.id,
            o=session.occurrence_id,
            v=session.challenge_version,
            n=session.challenge_nonce,
            e=int(expires_at.timestamp()),
        )
        encoded_payload = _b64encode(
            json.dumps(
                payload.model_dump(by_alias=True),
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        )
        signature = _b64encode(
            hmac.new(self.key, encoded_payload.encode("ascii"), hashlib.sha256).digest()
        )
        # Keep the displayed code valid while it is scanned and delivered.
        refresh_after = max(1, min(10, int((expires_at - current_time).total_seconds()) // 3))
        return QrChallenge(
            token=f"{encoded_payload}.{signature}",
            expires_at=expires_at,
            refresh_after_seconds=refresh_after,
            issued_at=current_time,
        )

    def verify(
        self,
        token: str,
        *,
        now: datetime | None = None,
    ) -> QrPayload:
        if not token or len(token) > 1024 or token.count(".") != 1:
            raise QrChallengeError("QR challenge is malformed")
        encoded_payload, encoded_signature = token.split(".", 1)
        supplied_signature = _b64decode(encoded_signature)
        expected_signature = hmac.new(
            self.key,
            encoded_payload.encode("ascii"),
            hashlib.sha256,
        ).digest()
        if not hmac.compare_digest(expected_signature, supplied_signature):
            raise QrChallengeError("QR challenge signature is invalid")
        try:
            payload = QrPayload.model_validate_json(_b64decode(encoded_payload))
        except Exception as error:
            raise QrChallengeError("QR challenge payload is invalid") from error

        current_time = now or datetime.now(UTC)
        if current_time.tzinfo is None:
            current_time = current_time.replace(tzinfo=UTC)
        if payload.expires_at + self.grace_seconds <= int(current_time.timestamp()):
            raise QrChallengeError(
                "QR challenge has expired", code="qr_expired",
                occurrence_id=payload.occurrence_id,
                expired_by_seconds=int(current_time.timestamp()) - payload.expires_at,
            )
        if payload.expires_at > int(current_time.timestamp()) + self.ttl_seconds + 1:
            raise QrChallengeError("QR challenge expiry is invalid")
        return payload


class AttendanceDisplayLinkSigner:
    def __init__(self, secret: str) -> None:
        if len(secret) < 16:
            raise ValueError("application secret must contain at least 16 characters")
        self.key = hmac.new(
            secret.encode("utf-8"),
            b"itam-attendance-display-v1",
            hashlib.sha256,
        ).digest()

    def control_token(self, key: UUID) -> str:
        # Issued only through the attendance.manage endpoint. Scope it to one screen.
        return _b64encode(hmac.digest(self.key, b"page-control:" + key.bytes, "sha256"))

    def issue(self, record: AttendanceDisplayLinkRecord) -> str:
        payload = AttendanceDisplayTokenPayload(
            i=record.id,
            n=record.token_nonce,
            e=int(record.expires_at.timestamp()),
        )
        encoded_payload = _b64encode(
            json.dumps(
                payload.model_dump(by_alias=True),
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        )
        signature = _b64encode(
            hmac.new(self.key, encoded_payload.encode("ascii"), hashlib.sha256).digest()
        )
        return f"{encoded_payload}.{signature}"

    def verify(
        self, token: str, *, now: datetime | None = None
    ) -> AttendanceDisplayTokenPayload:
        if not token or len(token) > 512 or token.count(".") != 1:
            raise QrChallengeError("display link is malformed")
        encoded_payload, encoded_signature = token.split(".", 1)
        supplied_signature = _b64decode(encoded_signature)
        expected_signature = hmac.new(
            self.key,
            encoded_payload.encode("ascii"),
            hashlib.sha256,
        ).digest()
        if not hmac.compare_digest(expected_signature, supplied_signature):
            raise QrChallengeError("display link signature is invalid")
        try:
            payload = AttendanceDisplayTokenPayload.model_validate_json(
                _b64decode(encoded_payload)
            )
        except Exception as error:
            raise QrChallengeError("display link payload is invalid") from error
        if payload.link_id <= 0 or not 20 <= len(payload.nonce) <= 128:
            raise QrChallengeError("display link payload is invalid")
        current_time = now or datetime.now(UTC)
        if current_time.tzinfo is None:
            current_time = current_time.replace(tzinfo=UTC)
        if payload.expires_at <= int(current_time.timestamp()):
            raise QrChallengeError("display link has expired")
        return payload


class AttendanceService:
    def __init__(
        self,
        repository: AttendanceRepository,
        audit: AdminAuditService,
        signer: QrChallengeSigner,
        display_signer: AttendanceDisplayLinkSigner,
        max_session_seconds: int = 14_400,
    ) -> None:
        self.repository = repository
        self.audit = audit
        self.signer = signer
        self.display_signer = display_signer
        self.max_session_seconds = max_session_seconds

    async def open_session(
        self,
        occurrence_id: int,
        *,
        actor_id: int,
        duration_seconds: int,
        now: datetime | None = None,
    ) -> AttendanceSession:
        if not 60 <= duration_seconds <= self.max_session_seconds:
            raise AttendanceError("attendance session duration is out of range")
        current_time = now or datetime.now(UTC)
        if current_time.tzinfo is None:
            current_time = current_time.replace(tzinfo=UTC)
        existing = await self.repository.get_open_session(occurrence_id)
        if existing is not None:
            return existing
        try:
            session = await self.repository.open_session(
                occurrence_id=occurrence_id,
                opened_by=actor_id,
                challenge_nonce=secrets.token_urlsafe(18),
                closes_at=current_time + timedelta(seconds=duration_seconds),
            )
        except AttendanceConflict:
            # Two organizers may press the button at the same time. The one
            # that lost the race should resume the winning session.
            existing = await self.repository.get_open_session(occurrence_id)
            if existing is not None:
                return existing
            raise
        await self.audit.record(
            actor_id=actor_id,
            action="attendance_session.opened",
            entity_type="attendance_session",
            entity_id=str(session.id),
            details={
                "occurrence_id": occurrence_id,
                "closes_at": session.closes_at.isoformat(),
            },
        )
        return session

    async def create_display_link(
        self,
        occurrence_id: int,
        *,
        actor_id: int,
        expires_at: datetime,
        now: datetime | None = None,
    ) -> AttendanceDisplayLink:
        current_time = now or datetime.now(UTC)
        if current_time.tzinfo is None:
            current_time = current_time.replace(tzinfo=UTC)
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=UTC)
        if expires_at < current_time + timedelta(minutes=5):
            raise AttendanceError("display link must remain valid for at least 5 minutes")
        if expires_at > current_time + timedelta(days=30):
            raise AttendanceError("display link cannot remain valid for more than 30 days")
        record = await self.repository.create_display_link(
            occurrence_id=occurrence_id,
            created_by=actor_id,
            token_nonce=secrets.token_urlsafe(24),
            expires_at=expires_at,
        )
        await self.audit.record(
            actor_id=actor_id,
            action="attendance_display_link.created",
            entity_type="attendance_display_link",
            entity_id=str(record.id),
            details={
                "occurrence_id": occurrence_id,
                "expires_at": expires_at.isoformat(),
            },
        )
        return AttendanceDisplayLink(
            occurrence_id=record.occurrence_id,
            token=self.display_signer.issue(record),
            created_at=record.created_at,
            expires_at=record.expires_at,
        )

    async def get_display_link(
        self, occurrence_id: int
    ) -> AttendanceDisplayLink | None:
        record = await self.repository.get_display_link(occurrence_id)
        if record is None:
            return None
        return AttendanceDisplayLink(
            occurrence_id=record.occurrence_id,
            token=self.display_signer.issue(record),
            created_at=record.created_at,
            expires_at=record.expires_at,
        )

    async def revoke_display_link(
        self,
        occurrence_id: int,
        *,
        actor_id: int,
        now: datetime | None = None,
    ) -> bool:
        revoked = await self.repository.revoke_display_link(
            occurrence_id=occurrence_id,
            revoked_by=actor_id,
            revoked_at=now or datetime.now(UTC),
        )
        if revoked:
            await self.audit.record(
                actor_id=actor_id,
                action="attendance_display_link.revoked",
                entity_type="event_occurrence",
                entity_id=str(occurrence_id),
            )
        return revoked

    async def change_display_state(self, key: UUID, control: str, *, opened: bool, version: int) -> None:
        if not hmac.compare_digest(self.display_signer.control_token(key), control):
            raise AttendanceNotFound("Ссылка управления недействительна")
        if not await self.repository.change_display_state(key, opened=opened, version=version):
            raise AttendanceConflict("Состояние чекина изменилось. Обновите экран.")

    async def display_snapshot(self, token: str) -> AttendanceDisplaySnapshot:
        if token.startswith("schedule-"):
            try:
                key = UUID(token.removeprefix("schedule-"))
            except ValueError as error:
                raise AttendanceNotFound("scheduled check-in not found") from error
            display = await self.repository.scheduled_display(key)
            if display is None:
                raise AttendanceNotFound("scheduled check-in not found")
            session = display.session
            now = datetime.now(UTC)
            active = session.status == "open" and session.opened_at <= now < session.closes_at
            return AttendanceDisplaySnapshot(
                occurrence_id=session.occurrence_id, event_title=display.title, schedule_label=display.label,
                starts_at=display.lesson_start, ends_at=display.lesson_end, place_name=display.place,
                duration_minutes=display.duration_minutes, control_version=session.challenge_version,
                accepting_until=session.closes_at if active else None,
                checkin_open=active, challenge=self.signer.issue(session, now=now) if active else None,
            )
        payload = self.display_signer.verify(token)
        resolved = await self.repository.resolve_display_link(
            link_id=payload.link_id,
            token_nonce=payload.nonce,
        )
        if resolved is None:
            raise AttendanceNotFound("display link not found or revoked")
        record, title, starts_at, ends_at, place_name, linked_session = resolved
        challenge = self.signer.issue(linked_session) if linked_session is not None else None
        return AttendanceDisplaySnapshot(
            occurrence_id=record.occurrence_id,
            event_title=title,
            starts_at=starts_at,
            ends_at=ends_at,
            place_name=place_name,
            checkin_open=linked_session is not None,
            challenge=challenge,
        )

    async def close_session(
        self,
        session_id: int,
        *,
        actor_id: int,
        now: datetime | None = None,
    ) -> None:
        current_time = now or datetime.now(UTC)
        if not await self.repository.close_session(
            session_id=session_id,
            closed_by=actor_id,
            closed_at=current_time,
        ):
            raise AttendanceNotFound("attendance session not found")
        await self.audit.record(
            actor_id=actor_id,
            action="attendance_session.closed",
            entity_type="attendance_session",
            entity_id=str(session_id),
        )

    async def revoke_attendance(
        self,
        attendance_id: int,
        *,
        actor_id: int,
        reason: str,
        now: datetime | None = None,
    ) -> bool:
        if len(reason.strip()) < 2:
            raise AttendanceError("revoke reason is required")
        revoked = await self.repository.revoke_attendance(
            attendance_id=attendance_id,
            revoked_by=actor_id,
            reason=reason.strip(),
            now=now or datetime.now(UTC),
        )
        if revoked:
            await self.audit.record(
                actor_id=actor_id,
                action="attendance.revoked",
                entity_type="attendance_record",
                entity_id=str(attendance_id),
                details={"reason": reason.strip()},
            )
        return revoked

    async def issue_challenge(
        self,
        session_id: int,
        *,
        now: datetime | None = None,
    ) -> QrChallenge:
        session = await self.repository.get_session(session_id)
        if session is None:
            raise AttendanceNotFound("attendance session not found")
        return self.signer.issue(session, now=now)

    async def self_check_in(
        self,
        token: str,
        *,
        user_id: int,
        now: datetime | None = None,
    ) -> AttendanceResult:
        current_time = now or datetime.now(UTC)
        payload = None
        try:
            payload = self.signer.verify(token, now=current_time)
            result = await self.repository.self_check_in(
                payload=payload, user_id=user_id, now=current_time,
            )
        except AttendanceError as error:
            if payload is not None:
                error.occurrence_id = payload.occurrence_id
            if error.code == "attendance_error":
                error.code = (
                    "invalid_qr" if isinstance(error, QrChallengeError)
                    else "attendance_not_found" if isinstance(error, AttendanceNotFound)
                    else "attendance_revoked" if str(error) == "attendance was revoked and requires manual correction"
                    else "session_unavailable"
                )
            # No token, signature, nonce, user identity or free-form exception text.
            log.warning("attendance_checkin outcome=rejected reason=%s occurrence_id=%s expired_by_seconds=%s",
                        error.code, error.occurrence_id, error.expired_by_seconds)
            raise
        log.info("attendance_checkin outcome=accepted occurrence_id=%s grace_used=%s already_checked_in=%s",
                 payload.occurrence_id, payload.expires_at <= int(current_time.timestamp()), result.already_checked_in)
        return result

    async def manual_check_in(
        self,
        occurrence_id: int,
        *,
        user_id: int,
        actor_id: int,
        now: datetime | None = None,
    ) -> AttendanceResult:
        result = await self.repository.manual_check_in(
            occurrence_id=occurrence_id,
            user_id=user_id,
            checked_in_by=actor_id,
            now=now or datetime.now(UTC),
        )
        await self.audit.record(
            actor_id=actor_id,
            action="attendance.manual_check_in",
            entity_type="attendance",
            entity_id=str(result.attendance_id),
            details={"occurrence_id": occurrence_id, "user_id": user_id},
        )
        return result
