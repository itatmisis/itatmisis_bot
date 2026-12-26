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
    result: list[dict[str, str]] = []
    async with service.pool.acquire() as db, db.transaction():
        await service.require_staff(user, db, admin=True)
        if not await db.fetchval(
            "SELECT 1 FROM ac_import_sources WHERE sha256=$1", payload.source_sha256
        ):
            raise CreditError("Сначала загрузите и проверьте исходный список")
        campaign = await service.campaign(payload.campaign_id, db, lock_mode="SHARE")

        list_key = key(payload.list_name)
        prepared_rows: list[tuple[ImportRow, str, str, str]] = []
        for item in payload.rows:
            identity = (
                item.external_ref
                or hashlib.sha256(
                    (key(item.name) + "|" + key(item.educational_group)).encode()
                ).hexdigest()
            )
            import_key = (
                f"{payload.campaign_id}:{payload.source}:{list_key}:"
                f"{identity}:{key(item.subject)}"
            )
            course_key = key(item.subject) + "|" + key(item.teacher)
            prepared_rows.append((item, identity, import_key, course_key))

        # 1. Preload explicit students and bulk-upsert unmatched students.
        explicit_student_ids = list(
            dict.fromkeys(
                item.student_id
                for item, _, _, _ in prepared_rows
                if item.student_id is not None
            )
        )
        students_by_id: dict[str, dict] = {}
        if explicit_student_ids:
            student_rows = await db.fetch(
                "SELECT * FROM ac_students WHERE id = ANY($1::uuid[])",
                explicit_student_ids,
            )
            students_by_id = {str(row["id"]): rowdict(row) for row in student_rows}
            if len(students_by_id) != len(explicit_student_ids):
                raise CreditError("Запись не найдена", 404)

        unmatched_by_ref: dict[str, tuple[UUID, str, str, str]] = {}
        for item, identity, _, _ in prepared_rows:
            if item.student_id is None:
                ext_ref = "list:" + identity
                if ext_ref not in unmatched_by_ref:
                    # A deliberate new unmatched student; never attach a Telegram account by name.
                    unmatched_by_ref[ext_ref] = (
                        uuid4(),
                        ext_ref,
                        item.name,
                        item.educational_group,
                    )
        students_by_ref: dict[str, dict] = {}
        if unmatched_by_ref:
            entries = list(unmatched_by_ref.values())
            upserted_rows = await db.fetch(
                """INSERT INTO ac_students(id, external_ref, name, educational_group)
                SELECT * FROM unnest($1::uuid[], $2::text[], $3::text[], $4::text[])
                ON CONFLICT(external_ref) DO UPDATE SET external_ref = EXCLUDED.external_ref
                RETURNING *""",
                [entry[0] for entry in entries],
                [entry[1] for entry in entries],
                [entry[2] for entry in entries],
                [entry[3] for entry in entries],
            )
            students_by_ref = {
                row["external_ref"]: rowdict(row) for row in upserted_rows
            }

        merged_ids = list(
            dict.fromkeys(
                student["merged_into"]
                for student in (*students_by_id.values(), *students_by_ref.values())
                if student.get("merged_into")
                and str(student["merged_into"]) not in students_by_id
            )
        )
        if merged_ids:
            merged_rows = await db.fetch(
                "SELECT * FROM ac_students WHERE id = ANY($1::uuid[])",
                merged_ids,
            )
            for row in merged_rows:
                students_by_id[str(row["id"])] = rowdict(row)

        resolved_students: list[dict] = []
        for item, identity, _, _ in prepared_rows:
            student = (
                students_by_id[str(item.student_id)]
                if item.student_id is not None
                else students_by_ref["list:" + identity]
            )
            if student.get("merged_into"):
                target = students_by_id.get(str(student["merged_into"]))
                if target is None:
                    raise CreditError("Запись не найдена", 404)
                student = target
            resolved_students.append(student)

        # 2. Preload existing records by import_key.
        all_import_keys = list(dict.fromkeys(ik for _, _, ik, _ in prepared_rows))
        existing_rows = await db.fetch(
            "SELECT import_key, id FROM ac_records WHERE import_key = ANY($1::text[])",
            all_import_keys,
        )
        existing_by_key: dict[str, UUID] = {
            row["import_key"]: row["id"] for row in existing_rows
        }

        # 3. Preload & bulk-insert missing courses only for rows being created.
        needed_courses: dict[str, tuple[str, str]] = {}
        seen_new_keys: set[str] = set()
        for item, _, import_key, course_key in prepared_rows:
            if import_key in existing_by_key or import_key in seen_new_keys:
                continue
            seen_new_keys.add(import_key)
            if course_key not in needed_courses:
                needed_courses[course_key] = (item.subject, item.teacher)

        courses_by_key: dict[str, dict] = {}
        if needed_courses:
            course_keys = list(needed_courses.keys())
            course_rows = await db.fetch(
                """SELECT * FROM ac_catalog
                WHERE campaign_id = $1 AND kind = 'course'
                  AND canonical_key = ANY($2::text[])""",
                campaign["id"],
                course_keys,
            )
            courses_by_key = {row["canonical_key"]: rowdict(row) for row in course_rows}
            missing_keys = [k for k in course_keys if k not in courses_by_key]
            if missing_keys:
                from academic_credit.models import Catalog

                new_course_ids = [uuid4() for _ in missing_keys]
                new_course_data = [
                    dump(
                        Catalog(
                            name=needed_courses[k][0],
                            teacher=needed_courses[k][1],
                        ).model_dump(mode="json")
                    )
                    for k in missing_keys
                ]
                inserted_courses = await db.fetch(
                    """INSERT INTO ac_catalog(
                        id, campaign_id, kind, canonical_key, data, created_by
                    )
                    SELECT req.id, $1, 'course', req.canonical_key, req.data::jsonb, $2
                    FROM unnest($3::uuid[], $4::text[], $5::text[])
                        AS req(id, canonical_key, data)
                    ON CONFLICT(campaign_id, kind, canonical_key) DO NOTHING
                    RETURNING *""",
                    campaign["id"],
                    user.id,
                    new_course_ids,
                    missing_keys,
                    new_course_data,
                )
                for row in inserted_courses:
                    courses_by_key[row["canonical_key"]] = rowdict(row)
                still_missing = [k for k in missing_keys if k not in courses_by_key]
                if still_missing:
                    refetched = await db.fetch(
                        """SELECT * FROM ac_catalog
                        WHERE campaign_id = $1 AND kind = 'course'
                          AND canonical_key = ANY($2::text[])""",
                        campaign["id"],
                        still_missing,
                    )
                    for row in refetched:
                        courses_by_key[row["canonical_key"]] = rowdict(row)

        # 4. Prepare batched inserts for ac_records, ac_versions, ac_audit, ac_outbox.
        record_params: list[tuple] = []
        version_params: list[tuple] = []
        audit_params: list[tuple] = []
        outbox_params: list[tuple] = []
        notify_text = (
            f"Ваше основание для перезачёта подтверждено списком «{payload.list_name}». "
            "Предмет требует проверки условий и согласования."
        )
        event_type = "sport" if payload.source in ("acm", "section") else "other"
        result_label = (
            "Утверждённый список секции"
            if payload.source == "section"
            else "Утверждённое основание"
        )

        for (item, _, import_key, course_key), student in zip(
            prepared_rows, resolved_students, strict=True
        ):
            existing_id = existing_by_key.get(import_key)
            if existing_id is not None:
                result.append({"id": str(existing_id), "outcome": "existing"})
                continue
            course = courses_by_key[course_key]
            data = {
                "name": item.name,
                "educational_group": item.educational_group,
                "competition": {
                    "name": payload.list_name,
                    "event_type": event_type,
                },
                "result": result_label,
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
            existing_by_key[import_key] = identifier
            dumped_data = dump(data)
            record_params.append(
                (
                    identifier,
                    campaign["id"],
                    student["id"],
                    payload.source,
                    import_key,
                    dumped_data,
                )
            )
            version_params.append((identifier, dumped_data, user.id))
            audit_params.append(
                (
                    user.id,
                    identifier,
                    dump(
                        {
                            "list": payload.list_name,
                            "row": item.row_number,
                            "source_sha256": payload.source_sha256,
                        }
                    ),
                )
            )
            if student["user_id"]:
                outbox_params.append(
                    (
                        f"import:{identifier}:{student['user_id']}",
                        student["user_id"],
                        identifier,
                        notify_text,
                    )
                )
            result.append({"id": str(identifier), "outcome": "created"})

        if record_params:
            await db.executemany(
                """INSERT INTO ac_records(
                    id, campaign_id, student_id, kind, source, import_key,
                    status, data, submitted_at
                ) VALUES($1, $2, $3, 'achievement', $4, $5, 'approved', $6::jsonb, now())""",
                record_params,
            )
            await db.executemany(
                """INSERT INTO ac_versions(record_id, version, data, actor_id)
                VALUES($1, 1, $2::jsonb, $3)""",
                version_params,
            )
            await db.executemany(
                """INSERT INTO ac_audit(actor_id, action, record_id, data)
                VALUES($1, 'list.imported', $2, $3::jsonb)""",
                audit_params,
            )
            if outbox_params:
                await db.executemany(
                    """INSERT INTO ac_outbox(
                        event_key, user_id, record_id, record_version,
                        expected_status, message, target
                    ) VALUES($1, $2, $3, 1, 'approved', $4, 'student')
                    ON CONFLICT(event_key) DO NOTHING""",
                    outbox_params,
                )
    return result
