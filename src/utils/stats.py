from __future__ import annotations

import csv
import io
import tempfile

import aiofiles

from repositories.users.models import TelegramUser


_CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r", "\n")


def _sanitize_csv_text(text: str) -> str:
    if text.startswith(_CSV_FORMULA_PREFIXES) or text.lstrip().startswith(
        _CSV_FORMULA_PREFIXES
    ):
        return "'" + text
    return text


def _sanitize_csv_value(value: object) -> object:
    if value is None or isinstance(value, bool | int | float):
        return value
    if isinstance(value, list):
        sanitized_items = [_sanitize_csv_text(str(item)) for item in value]
        return _sanitize_csv_text(", ".join(sanitized_items))
    return _sanitize_csv_text(str(value))


# TODO: create stats service
async def users_table(admin_id: int, users: list[TelegramUser]) -> str:
    with tempfile.NamedTemporaryFile(
        prefix=f"itam-users-{admin_id}-", suffix=".csv", delete=False
    ) as temporary_file:
        filename = temporary_file.name
    fieldnames = [
        "timestamp",
        "tg_id",
        "first_name",
        "last_name",
        "username",
        "language_code",
        "is_premium",
        "fio",
        "email",
        "educational_group",
        "portfolio_link",
        "majors",
        "external_links",
        "skills",
        "mentor_status",
        "company",
        "is_alumni",
        "public_name",
    ]

    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(
        buffer,
        fieldnames,
        extrasaction="ignore",
    )
    writer.writeheader()
    for u in users:
        data = u.model_dump()
        profile = data.pop("profile", None) or {}
        data.update(profile)
        data.pop("is_admin", None)
        data.pop("admin_rights", None)
        sanitized = {key: _sanitize_csv_value(data.get(key)) for key in fieldnames}
        writer.writerow(sanitized)

    async with aiofiles.open(filename, "w", encoding="utf-8-sig", newline="") as file:
        await file.write(buffer.getvalue())
    return filename
