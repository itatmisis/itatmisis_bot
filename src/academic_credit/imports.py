from __future__ import annotations

import csv
import asyncio
import hashlib
import io
from uuid import UUID, uuid4
from zipfile import ZipFile

from openpyxl import load_workbook
from pydantic import Field

from academic_credit.models import CreditError, Input, key
from academic_credit.service import dump, rowdict


class ImportRow(Input):
    row_number: int
    name: str = Field(min_length=3, max_length=200)
    educational_group: str = Field(min_length=2, max_length=100)
    subject: str = Field(min_length=2, max_length=300)
    teacher: str = Field(min_length=3, max_length=200)
    student_id: UUID | None = None
    external_ref: str = Field(default="", max_length=200)


class ImportCommit(Input):
    campaign_id: int
    source: str = Field(pattern="^(acm|section|other)$")
    list_name: str = Field(min_length=3, max_length=300)
    source_sha256: str = Field(pattern="^[a-f0-9]{64}$")
    rows: list[ImportRow] = Field(min_length=1, max_length=2000)


def parse_list(data: bytes, filename: str) -> list[dict]:
    if len(data) > 10 * 1024 * 1024:
        raise CreditError("Список больше 10 МБ", 413)
    if filename.lower().endswith(".xlsx"):
        try:
            with ZipFile(io.BytesIO(data)) as archive:
                if sum(f.file_size for f in archive.infolist()) > 50 * 1024 * 1024:
                    raise CreditError("Слишком большой распакованный XLSX", 413)
            book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
            rows = []
            for i, row in enumerate(
                book.active.iter_rows(values_only=True, max_col=30)
            ):
                if i > 2000:
                    raise CreditError("В списке больше 2000 строк", 422)
                if any(v is not None for v in row):
                    rows.append(["" if v is None else str(v).strip() for v in row])
            book.close()
        except CreditError:
            raise
        except Exception as error:
            raise CreditError("Не удалось прочитать XLSX", 422) from error
    else:
        try:
            text = data.decode("utf-8-sig")
            dialect = csv.Sniffer().sniff(text[:4000], delimiters=",;\t")
            rows = list(csv.reader(io.StringIO(text), dialect))
        except (UnicodeError, csv.Error) as error:
            raise CreditError(
                "Нужен XLSX или CSV/TSV в UTF-8 с колонками ФИО, группа, предмет, преподаватель",
                422,
            ) from error
    if not rows or len(rows) > 2001:
        raise CreditError("Список пустой или содержит больше 2000 строк", 422)
    aliases = {
        "name": ("фио", "фио студента", "name"),
        "educational_group": ("группа", "академическая группа", "educational_group"),
        "subject": ("предмет", "дисциплина", "полное название предмета", "subject"),
        "teacher": (
            "преподаватель",
            "лектор",
            "фио преподавателя (лектора)",
            "teacher",
        ),
        "external_ref": ("идентификатор студента", "external_ref"),
    }
    header = [key(c) for c in rows[0]]
    has_header = any(c in aliases["name"] for c in header)
    mapping = (
        {
            name: next((i for i, c in enumerate(header) if c in variants), None)
            for name, variants in aliases.items()
        }
        if has_header
        else {
            "name": 0,
            "educational_group": 1,
            "subject": 2,
            "teacher": 3,
            "external_ref": None,
        }
    )
    result = []
    for n, row in enumerate(
        rows[1:] if has_header else rows, start=2 if has_header else 1
    ):
        if not any(row):
            continue
        item = {
            name: (row[i].strip() if i is not None and i < len(row) else "")
            for name, i in mapping.items()
        }
        item["row_number"] = n
        item["error"] = (
            "Заполните ФИО, группу, предмет и преподавателя"
            if not all(
                item[k] for k in ("name", "educational_group", "subject", "teacher")
            )
            else ""
        )
        result.append(item)
    return result


async def preview(service, user, data, filename):
    await service.require_staff(user, admin=True)
    rows = await asyncio.to_thread(parse_list, data, filename)
    sha = hashlib.sha256(data).hexdigest()
    await service.pool.execute(
        """INSERT INTO ac_import_sources(sha256,filename,content,created_by)
        VALUES($1,$2,$3,$4) ON CONFLICT(sha256) DO NOTHING""",
        sha,
        filename[:200],
        data,
        user.id,
    )
    students = await service.pool.fetch(
        "SELECT * FROM ac_students WHERE merged_into IS NULL"
    )
    for row in rows:
        matches = [
            dict(s)
            for s in students
            if (row["external_ref"] and s["external_ref"] == row["external_ref"])
            or (
                key(s["name"]) == key(row["name"])
                and key(s["educational_group"]) == key(row["educational_group"])
            )
        ]
        row["matches"] = matches
        row["student_id"] = None
    return {"rows": rows, "source_sha256": sha}


async def commit(service, user, payload: ImportCommit):
    result = []
    async with service.pool.acquire() as db, db.transaction():
        await service.require_staff(user, db, admin=True)
        if not await db.fetchval(
            "SELECT 1 FROM ac_import_sources WHERE sha256=$1", payload.source_sha256
        ):
            raise CreditError("Сначала загрузите и проверьте исходный список")
        campaign = await service.campaign(payload.campaign_id, db, True)
        for item in payload.rows:
            identity = (
                item.external_ref
                or hashlib.sha256(
                    (key(item.name) + "|" + key(item.educational_group)).encode()
                ).hexdigest()
            )
            if item.student_id:
                student = rowdict(
                    await db.fetchrow(
                        "SELECT * FROM ac_students WHERE id=$1", item.student_id
                    )
                )
            else:
                # A deliberate new unmatched student; never attach a Telegram account by name.
                student = rowdict(
                    await db.fetchrow(
                        """INSERT INTO ac_students(id,external_ref,name,educational_group)
                    VALUES($1,$2,$3,$4) ON CONFLICT(external_ref) DO UPDATE SET external_ref=EXCLUDED.external_ref RETURNING *""",
                        uuid4(),
                        "list:" + identity,
                        item.name,
                        item.educational_group,
                    )
                )
            if student["merged_into"]:
                student = rowdict(
                    await db.fetchrow(
                        "SELECT * FROM ac_students WHERE id=$1", student["merged_into"]
                    )
                )
            import_key = f"{payload.campaign_id}:{payload.source}:{key(payload.list_name)}:{identity}:{key(item.subject)}"
            existing = await db.fetchval(
                "SELECT id FROM ac_records WHERE import_key=$1", import_key
            )
            if existing:
                result.append({"id": str(existing), "outcome": "existing"})
                continue
            course = await db.fetchrow(
                "SELECT * FROM ac_catalog WHERE campaign_id=$1 AND kind='course' AND canonical_key=$2",
                campaign["id"],
                key(item.subject) + "|" + key(item.teacher),
            )
            if not course:
                from academic_credit.models import Catalog

                data = Catalog(name=item.subject, teacher=item.teacher).model_dump(
                    mode="json"
                )
                course = await db.fetchrow(
                    "INSERT INTO ac_catalog(id,campaign_id,kind,canonical_key,data,created_by) VALUES($1,$2,'course',$3,$4::jsonb,$5) RETURNING *",
                    uuid4(),
                    campaign["id"],
                    key(item.subject) + "|" + key(item.teacher),
                    dump(data),
                    user.id,
                )
            data = {
                "name": item.name,
                "educational_group": item.educational_group,
                "competition": {
                    "name": payload.list_name,
                    "event_type": "sport"
                    if payload.source in ("acm", "section")
                    else "other",
                },
                "result": "Утверждённый список секции"
                if payload.source == "section"
                else "Утверждённое основание",
                "description": "Основание подтверждено предоставленным окончательным списком.",
                "file_ids": [],
                "artifacts": [],
                "source_sha256": payload.source_sha256,
                "source_row": item.row_number,
                "source_list": payload.list_name,
                "proposed_course_id": str(course["id"]),
                "won_on": None,
            }
            identifier = uuid4()
            await db.execute(
                "INSERT INTO ac_records(id,campaign_id,student_id,kind,source,import_key,status,data,submitted_at) VALUES($1,$2,$3,'achievement',$4,$5,'approved',$6::jsonb,now())",
                identifier,
                campaign["id"],
                student["id"],
                payload.source,
                import_key,
                dump(data),
            )
            record = await service.record(identifier, db)
            await service.store_version(db, record, user.id, [])
            await service.audit(
                db,
                user.id,
                "list.imported",
                identifier,
                {
                    "list": payload.list_name,
                    "row": item.row_number,
                    "source_sha256": payload.source_sha256,
                },
            )
            await service.notify(
                db,
                f"import:{identifier}",
                student["user_id"],
                f"Ваше основание для перезачёта подтверждено списком «{payload.list_name}». Предмет требует проверки условий и согласования.",
                record,
                "approved",
            )
            result.append({"id": str(identifier), "outcome": "created"})
    return result
