from __future__ import annotations

import asyncio
import io
import json
import logging
import os
import re
import sys
from collections.abc import Buffer
from pathlib import Path

from aiogram import Bot
from aiogram.types import Document, PhotoSize
from redis.asyncio import Redis
from redis.exceptions import RedisError

from community.attendance import AttendanceResult, AttendanceService
from services.qr_photo_worker import MAX_PHOTO_BYTES


log = logging.getLogger(__name__)


class PhotoCheckinError(ValueError):
    """The reason is a fixed internal code, never image or QR contents."""


class LimitedPhotoBuffer(io.BytesIO):
    def write(self, data: Buffer, /) -> int:
        if self.tell() + memoryview(data).nbytes > MAX_PHOTO_BYTES:
            raise PhotoCheckinError("too_large")
        return super().write(data)


def checkin_token(codes: list[str]) -> str:
    if not codes:
        raise PhotoCheckinError("no_qr")
    unique = set(codes)
    if len(unique) != 1:
        raise PhotoCheckinError("multiple_qr")
    value = unique.pop()
    # The exact format displayed by both admin QR screens. Do not visit URLs:
    # fetching a display link would turn an old photo into a fresh challenge.
    prefix = "itam-checkin:"
    if not value.startswith(prefix):
        raise PhotoCheckinError("not_checkin")
    token = value[len(prefix) :]
    if len(token) > 1024 or not re.fullmatch(r"[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+", token):
        raise PhotoCheckinError("not_checkin")
    return token


async def decode_photo_isolated(data: bytes) -> list[str]:
    # Launch the file directly: -m would import services.__init__ and the whole
    # bot before applying resource limits, wasting the decoder's CPU budget.
    # Do not pass bot, database or proxy secrets to the native image decoder.
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-I",
        "-B",
        str(Path(__file__).with_name("qr_photo_worker.py").resolve()),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        env={
            "PATH": os.defpath,
            "LANG": "C.UTF-8",
        },
    )
    try:
        output, _ = await asyncio.wait_for(process.communicate(data), timeout=5)
    except TimeoutError as error:
        raise PhotoCheckinError("unreadable") from error
    finally:
        if process.returncode is None:
            try:
                process.kill()
            except ProcessLookupError:
                pass
            await process.wait()
    if process.returncode != 0:
        raise PhotoCheckinError("unreadable")
    try:
        result = json.loads(output)
        if result.get("error") == "unavailable":
            raise PhotoCheckinError("unavailable")
        codes = result["codes"]
        if not isinstance(codes, list) or not all(
            isinstance(code, str) for code in codes
        ):
            raise ValueError
        return codes
    except (ValueError, KeyError, TypeError) as error:
        if isinstance(error, PhotoCheckinError):
            raise
        raise PhotoCheckinError("unreadable") from error


class PhotoCheckinService:
    def __init__(self, attendance: AttendanceService, redis: Redis) -> None:
        self.attendance = attendance
        self.redis = redis
        self._active = 0

    async def check_in(
        self, bot: Bot, media: PhotoSize | Document, *, user_id: int
    ) -> AttendanceResult:
        if media.file_size and media.file_size > MAX_PHOTO_BYTES:
            raise PhotoCheckinError("too_large")
        # Reserve before the first await: no growing queue of photos in memory.
        if self._active >= 2:
            raise PhotoCheckinError("busy")
        self._active += 1
        try:
            try:
                allowed = await self.redis.set(
                    f"photo-checkin:{user_id}", "1", nx=True, ex=3
                )
            except RedisError as error:
                log.warning(
                    "event=photo_checkin_rate_limit outcome=degraded error_type=%s",
                    type(error).__name__,
                )
                allowed = True
            if not allowed:
                raise PhotoCheckinError("rate_limited")
            async with asyncio.timeout(12):
                file = await bot.get_file(media.file_id)
                if file.file_size and file.file_size > MAX_PHOTO_BYTES:
                    raise PhotoCheckinError("too_large")
                if not file.file_path:
                    raise PhotoCheckinError("download")
                with LimitedPhotoBuffer() as destination:
                    await bot.download_file(
                        file.file_path, destination=destination, timeout=10
                    )
                    codes = await decode_photo_isolated(destination.getvalue())
            # Verify against the current time, not message.date or photo metadata.
            # This is the same transactional path used by the Mini App scanner.
            return await self.attendance.self_check_in(
                checkin_token(codes), user_id=user_id
            )
        finally:
            self._active -= 1
