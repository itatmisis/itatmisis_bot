from __future__ import annotations

import asyncio
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
import secrets
import threading

from PIL import Image, ImageOps, UnidentifiedImageError


MAX_IMAGE_DIMENSION = 1600
Image.MAX_IMAGE_PIXELS = 32_000_000
IMAGE_DECODE_SEMAPHORE = asyncio.Semaphore(2)
_THREAD_DECODE_SEMAPHORE = threading.BoundedSemaphore(2)


@dataclass(frozen=True)
class ImageFormat:
    extension: str
    content_type: str


def detect_image_format(data: bytes) -> ImageFormat:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ImageFormat("png", "image/png")
    if data.startswith(b"\xff\xd8\xff"):
        return ImageFormat("jpg", "image/jpeg")
    if data.startswith((b"GIF87a", b"GIF89a")):
        return ImageFormat("gif", "image/gif")
    if len(data) >= 12 and data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return ImageFormat("webp", "image/webp")
    raise ValueError("Поддерживаются JPG, PNG, WebP и GIF")


def store_image(data: bytes, directory: Path) -> tuple[str, ImageFormat]:
    source_format = detect_image_format(data)
    try:
        with _THREAD_DECODE_SEMAPHORE:
            with Image.open(BytesIO(data)) as source:
                source.load()
                if source_format.extension == "gif" and getattr(source, "is_animated", False):
                    optimized = data
                    image_format = source_format
                else:
                    normalized = ImageOps.exif_transpose(source)
                    if normalized.mode not in {"RGB", "RGBA"}:
                        normalized = normalized.convert(
                            "RGBA" if "transparency" in normalized.info else "RGB"
                        )
                    normalized.thumbnail(
                        (MAX_IMAGE_DIMENSION, MAX_IMAGE_DIMENSION),
                        Image.Resampling.LANCZOS,
                    )
                    output = BytesIO()
                    normalized.save(
                        output,
                        format="WEBP",
                        quality=82,
                        method=6,
                    )
                    optimized = output.getvalue()
                    image_format = ImageFormat("webp", "image/webp")
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as error:
        raise ValueError("Файл повреждён или содержит недопустимое изображение") from error

    filename = f"{sha256(optimized).hexdigest()}.{image_format.extension}"
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / filename
    if target.exists():
        return filename, image_format

    temporary = directory / f".{filename}.{secrets.token_hex(6)}.tmp"
    try:
        temporary.write_bytes(optimized)
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    return filename, image_format


async def store_image_async(data: bytes, directory: Path) -> tuple[str, ImageFormat]:
    async with IMAGE_DECODE_SEMAPHORE:
        return await asyncio.to_thread(store_image, data, directory)
