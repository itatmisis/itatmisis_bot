from __future__ import annotations

import asyncio
import hashlib
import io
import logging
from pathlib import Path
from uuid import uuid4

from PIL import Image, UnidentifiedImageError
from pypdf import PdfReader

from academic_credit.models import CreditError, MAX_ACHIEVEMENT_FILES


MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_IMAGE_PIXELS = 40_000_000
IMAGE_EXTENSIONS = {"PNG": "png", "JPEG": "jpg", "MPO": "jpg", "WEBP": "webp"}
IMAGE_DECODE_SEMAPHORE = asyncio.Semaphore(2)
log = logging.getLogger("uvicorn.error")


def inspect_file(data: bytes) -> tuple[str, str, str]:
    if not data:
        raise CreditError("Файл пустой. Сохраните его заново и выберите новую копию.", 413)
    if len(data) > MAX_FILE_BYTES:
        raise CreditError("Файл больше 20 МБ. Уменьшите его размер и выберите файл заново.", 413)
    if data.startswith(b"%PDF-"):
        try:
            # Accept recoverable producer quirks, as PDF viewers do.
            pdf = PdfReader(io.BytesIO(data), strict=False)
            # Encryption metadata can be present without an opening password.
            if pdf.is_encrypted and not pdf.decrypt(""):
                raise ValueError("password")
            if not 0 < len(pdf.pages) <= 200:
                raise ValueError("pages")
        except Exception as error:
            raise CreditError(
                "PDF повреждён, защищён паролем или содержит больше 200 страниц", 422
            ) from error
        return "pdf", "application/pdf", hashlib.sha256(data).hexdigest()
    try:
        with Image.open(io.BytesIO(data)) as image:
            if image.format not in IMAGE_EXTENSIONS:
                log.warning("credit_image_rejected reason=unsupported_format format=%s size_bytes=%s", image.format, len(data))
                raise CreditError(
                    "Формат изображения не поддерживается. Сохраните его как JPEG или PNG и выберите новую копию. Можно также загрузить скриншот или PDF.", 422
                )
            if image.width * image.height > MAX_IMAGE_PIXELS:
                log.warning("credit_image_rejected reason=pixel_limit format=%s width=%s height=%s size_bytes=%s", image.format, image.width, image.height, len(data))
                raise CreditError(
                    "Разрешение изображения больше 40 мегапикселей. Уменьшите его и повторите загрузку.", 422
                )
            extension = IMAGE_EXTENSIONS[image.format]
            if image.format == "MPO":
                # JPEG viewers display the primary frame of a multi-picture file.
                image.load()
            else:
                image.verify()
    except UnidentifiedImageError as error:
        log.warning("credit_image_rejected reason=unrecognized_format size_bytes=%s", len(data))
        raise CreditError(
            "Не удалось распознать файл. Сохраните изображение заново в PNG или JPEG и повторите загрузку.", 422
        ) from error
    except Image.DecompressionBombError as error:
        log.warning("credit_image_rejected reason=pixel_limit size_bytes=%s", len(data))
        raise CreditError(
            "Разрешение изображения больше 40 мегапикселей. Уменьшите его и повторите загрузку.", 422
        ) from error
    except (
        ValueError,
        OSError,
        SyntaxError,
    ) as error:
        log.warning("credit_image_rejected reason=unreadable_image error_type=%s size_bytes=%s", type(error).__name__, len(data))
        raise CreditError(
            "Не удалось прочитать изображение. Сохраните его заново в PNG или JPEG и повторите загрузку.",
            422,
        ) from error
    return (
        extension,
        "image/" + ("jpeg" if extension == "jpg" else extension),
        hashlib.sha256(data).hexdigest(),
    )


def _write_file_bytes(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        tmp.write_bytes(content)
        tmp.replace(path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def file_path(root: Path, file: dict) -> Path:
    # Only database UUIDs and validated extensions form storage paths.
    if file["extension"] not in ("pdf", "png", "jpg", "webp"):
        raise CreditError("Неверный формат файла", 404)
    return root / "files" / f"{file['id']}.{file['extension']}"


async def upload(
    service, user, record_id, content: bytes, name: str, category: str, root: Path
):
    if category not in ("diploma", "presentation", "photo", "other"):
        raise CreditError("Неверный тип материала", 422)
    preview = await service.record(record_id)
    if preview["user_id"] != user.id or preview["kind"] != "achievement":
        raise CreditError("Заявка не найдена", 404)
    if preview["status"] not in ("draft", "revision"):
        raise CreditError("Материалы отправленной версии нельзя изменять")
    async with IMAGE_DECODE_SEMAPHORE:
        extension, content_type, digest = await asyncio.to_thread(inspect_file, content)
    # Fast read-only dedup before writing up to 20 MB to disk on client retry.
    async with service.pool.acquire() as db:
        existing = await db.fetchrow(
            """SELECT id,name,category,content_type,size_bytes,extension FROM ac_files
            WHERE record_id=$1 AND owner_id=$2 AND sha256=$3 AND category=$4
            ORDER BY created_at LIMIT 1""",
            record_id, user.id, digest, category,
        )
    if existing:
        if not await asyncio.to_thread(file_path(root, existing).is_file):
            raise CreditError("Материал временно недоступен. Сообщите администратору.", 404)
        return {key: existing[key] for key in ("id", "name", "category", "content_type", "size_bytes")}
    identifier = uuid4()
    file = {"id": identifier, "extension": extension}
    path = file_path(root, file)
    committed = False
    try:
        # Perform disk I/O outside the FOR UPDATE DB transaction to keep locks short.
        await asyncio.to_thread(_write_file_bytes, path, content)
        async with service.pool.acquire() as db, db.transaction():
            record = await service.record(record_id, db, True)
            if record["user_id"] != user.id or record["kind"] != "achievement":
                raise CreditError("Заявка не найдена", 404)
            if record["status"] not in ("draft", "revision"):
                raise CreditError("Материалы отправленной версии нельзя изменять")
            # Re-check dedup under FOR UPDATE lock in case of concurrent identical retries.
            existing = await db.fetchrow(
                """SELECT id,name,category,content_type,size_bytes,extension FROM ac_files
                WHERE record_id=$1 AND owner_id=$2 AND sha256=$3 AND category=$4
                ORDER BY created_at LIMIT 1""",
                record_id, user.id, digest, category,
            )
            if existing:
                if not await asyncio.to_thread(file_path(root, existing).is_file):
                    raise CreditError("Материал временно недоступен. Сообщите администратору.", 404)
                return {key: existing[key] for key in ("id", "name", "category", "content_type", "size_bytes")}
            if len(record.get("data", {}).get("file_ids", [])) >= MAX_ACHIEVEMENT_FILES:
                raise CreditError("К заявке можно прикрепить до 20 файлов. Уберите лишние и повторите загрузку.", 422)
            # Bound uploads awaiting attachment. Files retained by previous versions
            # must not consume a lifetime quota when the student replaces materials.
            count = await db.fetchval(
                """SELECT count(*) FROM ac_files f WHERE f.record_id=$1
                AND NOT EXISTS (SELECT 1 FROM ac_versions v WHERE v.record_id=f.record_id
                    AND v.data->'file_ids' ? f.id::text)""", record_id
            )
            if count >= 60:
                raise CreditError("Слишком много файлов ожидают прикрепления. Сохраните загруженные файлы в черновике и повторите загрузку.")
            result = await db.fetchrow(
                """INSERT INTO ac_files(id,record_id,owner_id,name,category,content_type,size_bytes,sha256,extension)
                VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9) RETURNING id,name,category,content_type,size_bytes""",
                identifier,
                record_id,
                user.id,
                Path(name.replace("\\", "/")).name[:200] or f"file.{extension}",
                category,
                content_type,
                len(content),
                digest,
                extension,
            )
            await service.audit(
                db, user.id, "file.uploaded", record_id, {"file_id": str(identifier)}
            )
        committed = True
        return dict(result)
    except BaseException:
        if not committed:
            path.unlink(missing_ok=True)
        raise
    finally:
        if not committed:
            path.unlink(missing_ok=True)
