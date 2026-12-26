from __future__ import annotations

import csv
import base64
import hashlib
import io
import re
import unicodedata
from copy import deepcopy
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4
from zipfile import ZIP_DEFLATED, ZipFile

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt
from docx.enum.text import WD_ALIGN_PARAGRAPH
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from pydantic import Field

from academic_credit.files import file_path
from academic_credit.models import CreditError, Input, appendix, achievement_label
from academic_credit.service import dump, rowdict


class ExportRequest(Input):
    campaign_id: int
    format: str = Field(pattern="^(docx|xlsx|csv|zip)$")
    status: str = Field(
        default="", pattern="^$|^(review|revision|approved|finalized|rejected)$"
    )
    source: str = Field(default="", pattern="^$|^(student|acm|section|other)$")
    all_campaigns: bool = False
    student_ids: list[UUID] = Field(default_factory=list, max_length=500)
    groups: list[str] = Field(default_factory=list, max_length=500)
    directions: list[str] = Field(default_factory=list, max_length=100)


def normalized_group(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).upper()
    value = re.sub(r"[‐‑‒–—−]", "-", value)
    value = re.sub(r"\s+", "", value)
    return re.sub(r"^([^\W\d_]+)(?=\d)", r"\1-", value)


def group_direction(value: str) -> str:
    match = re.match(r"[^\W\d_]+", normalized_group(value))
    return match[0] if match else ""


def matches_selection(record: dict, payload: ExportRequest) -> bool:
    group = record["data"].get("educational_group") or record["educational_group"]
    return (
        (not payload.student_ids or str(record["student_id"]) in {str(s) for s in payload.student_ids})
        and (not payload.groups or normalized_group(group) in {normalized_group(g) for g in payload.groups})
        and (not payload.directions or group_direction(group) in {normalized_group(d) for d in payload.directions})
    )


async def _prepare_export_records(
    service,
    db,
    access: dict[str, Any],
    payload: ExportRequest,
    *,
    is_docx: bool,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    campaign = (
        await service.campaign(payload.campaign_id, db, lock_mode="SHARE")
        if is_docx
        else await service.campaign(payload.campaign_id, db)
    )
    if is_docx and not all(
        campaign["config"].get(k)
        for k in ("order_date", "order_number", "signatory", "session_label")
    ):
        raise CreditError(
            "Заполните дату, номер, подписанта и наименование сессии в настройках семестра"
        )
    raw = await db.fetch(
        """SELECT r.*, s.user_id, s.name, s.educational_group, s.department,
                  c.title AS campaign_title
        FROM ac_records r
        JOIN ac_students s ON s.id = r.student_id
        JOIN ac_campaigns c ON c.id = r.campaign_id
        WHERE ($1::bigint IS NULL OR r.campaign_id = $1)
          AND r.kind = $2
          AND r.status <> 'draft'
        ORDER BY s.name, r.id"""
        + (" FOR UPDATE OF r" if is_docx else ""),
        None if payload.all_campaigns else payload.campaign_id,
        "subject" if is_docx else "achievement",
    )
    candidates: list[dict[str, Any]] = []
    for raw_row in raw:
        record = rowdict(raw_row)
        if not service.in_scope(access, record):
            continue
        if (
            access["role"] == "reader"
            and not access.get("all_submissions", False)
            and record["status"] not in ("approved", "finalized")
        ):
            continue
        if is_docx and record["status"] not in ("approved", "finalized"):
            continue
        if (
            payload.status
            and record["status"] != payload.status
            or payload.source
            and record["source"] != payload.source
        ):
            continue
        candidates.append(record)
    published_candidates = await service.published_many(candidates, db)
    records = [r for r in published_candidates if matches_selection(r, payload)]
    if not records:
        raise CreditError("Нет подходящих записей для выгрузки")

    if is_docx:
        parent_ids = list({r["parent_id"] for r in records})
        parent_rows = await db.fetch(
            """SELECT p.id, p.status, p.source, p.data->>'achievement_type' AS achievement_type,
                      ch.participation, ch.attendance, ch.practice
               FROM ac_records p LEFT JOIN ac_acm_checks ch
                 ON ch.campaign_id=p.campaign_id AND ch.student_id=p.student_id
               WHERE p.id = ANY($1::uuid[])""",
            parent_ids,
        )
        parents = {str(row["id"]): row for row in parent_rows}

        to_finalize = [r for r in records if r["status"] != "finalized"]
        course_ids = list({UUID(str(r["data"]["course_id"])) for r in to_finalize})
        course_rows = (
            await db.fetch(
                "SELECT id, verified, version FROM ac_catalog WHERE id = ANY($1::uuid[])",
                course_ids,
            )
            if course_ids
            else []
        )
        courses_by_id = {str(row["id"]): dict(row) for row in course_rows}

        restricted = [r for r in to_finalize if r["data"]["course"]["restricted"]]
        if restricted:
            check_rows = await db.fetch(
                """SELECT c.record_id, c.version
                FROM ac_checks c
                JOIN unnest($1::uuid[], $2::integer[]) AS req(id, version)
                  ON c.record_id = req.id AND c.version = req.version""",
                [r["id"] for r in restricted],
                [r["version"] for r in restricted],
            )
            checked_keys = {
                (str(row["record_id"]), row["version"]) for row in check_rows
            }
        else:
            checked_keys = set()

        for record in records:
            parent = parents.get(str(record["parent_id"]))
            if parent is None:
                raise CreditError("Запись не найдена", 404)
            if parent["status"] != "approved":
                raise CreditError("В реестре есть неподтверждённое основание")
            if record["status"] != "finalized":
                from academic_credit.acm import condition_gate
                gate = condition_gate(record, {
                    "kind": "achievement", "source": parent["source"],
                    "data": {"achievement_type": parent["achievement_type"]},
                }, parent)
                if gate and gate["blocked"]:
                    raise CreditError(record["name"] + ": " + gate["message"])
                course = courses_by_id.get(str(UUID(str(record["data"]["course_id"]))))
                if (
                    not course
                    or not course["verified"]
                    or course["version"] != record["data"]["course_version"]
                ):
                    raise CreditError(
                        "Перед выпуском проверьте актуальность условий предмета"
                    )
                if (
                    record["data"]["course"]["restricted"]
                    and (str(record["id"]), record["version"]) not in checked_keys
                ):
                    raise CreditError(
                        "Не подтверждено выполнение специальных условий"
                    )
            record["appendix"] = appendix(record["source"], record["data"])

        await db.execute(
            "UPDATE ac_records SET status='finalized' WHERE id = ANY($1::uuid[])",
            [r["id"] for r in records],
        )
    else:
        linked_rows = await db.fetch(
            """SELECT DISTINCT ON (parent_id) *
            FROM ac_records
            WHERE parent_id = ANY($1::uuid[])
              AND status NOT IN ('draft', 'cancelled', 'rejected')
            ORDER BY parent_id, updated_at DESC""",
            [r["id"] for r in records],
        )
        if linked_rows:
            linked_records = await service.published_many(
                [rowdict(row) for row in linked_rows], db
            )
            linked_by_parent = {
                str(item["parent_id"]): item for item in linked_records
            }
            for record in records:
                linked = linked_by_parent.get(str(record["id"]))
                if linked and (
                    access["role"] != "reader"
                    or access.get("all_submissions", False)
                    or linked["status"] in ("approved", "finalized")
                ):
                    record["data"] = {
                        **record["data"],
                        "course": linked["data"].get("course", {}),
                    }

    all_file_ids: list[UUID] = []
    seen_file_ids: set[UUID] = set()
    for record in records:
        for raw_file_id in record["data"].get("file_ids", []):
            file_uuid = UUID(str(raw_file_id))
            if file_uuid not in seen_file_ids:
                seen_file_ids.add(file_uuid)
                all_file_ids.append(file_uuid)
    if all_file_ids:
        file_rows = await db.fetch(
            "SELECT * FROM ac_files WHERE id = ANY($1::uuid[])",
            all_file_ids,
        )
        files_by_id = {str(f["id"]): dict(f) for f in file_rows}
    else:
        files_by_id = {}
    for record in records:
        categories = record["data"].get("file_categories", {})
        record_file_keys = dict.fromkeys(
            str(UUID(str(raw_id))) for raw_id in record["data"].get("file_ids", [])
        )
        record["files"] = [
            {
                **files_by_id[file_key],
                "category": categories.get(
                    file_key, files_by_id[file_key]["category"]
                ),
            }
            for file_key in record_file_keys
            if file_key in files_by_id
        ]

    if not is_docx:
        await service.attach_ai_recommendations(records, db)
    return campaign, records


async def _persist_export_job(
    service,
    db,
    user,
    payload: ExportRequest,
    campaign: dict[str, Any],
    records: list[dict[str, Any]],
) -> dict[str, Any]:
    identifier = uuid4()
    snapshot: dict[str, Any] = {
        "campaign": campaign,
        "records": records,
        "template_version": 1,
        "filters": payload.model_dump(mode="json"),
    }
    if payload.format == "docx":
        template = (Path(__file__).parent / "templates" / "order.docx").read_bytes()
        snapshot["template_base64"] = base64.b64encode(template).decode("ascii")
        snapshot["template_sha256"] = hashlib.sha256(template).hexdigest()
    await db.execute(
        "INSERT INTO ac_exports(id,campaign_id,actor_id,format,snapshot) VALUES($1,$2,$3,$4,$5::jsonb)",
        identifier,
        payload.campaign_id,
        user.id,
        payload.format,
        dump(snapshot),
    )
    await service.audit(
        db,
        user.id,
        "export.requested",
        data={
            "export_id": str(identifier),
            "format": payload.format,
            "count": len(records),
        },
    )
    return {"id": identifier, "state": "pending", "count": len(records)}


async def request_export(service, user, payload: ExportRequest):
    access = await service.require_staff(user, admin=payload.format == "docx")
    if payload.format == "docx" and payload.all_campaigns:
        raise CreditError("Распоряжение формируется для одного семестра")
    if (
        payload.format == "zip"
        and access["role"] == "reader"
        and not access["can_download"]
    ):
        raise CreditError("Нет права скачивать материалы", 403)
    is_docx = payload.format == "docx"
    async with service.pool.acquire() as db:
        if is_docx:
            # Build and freeze order data within a single write transaction.
            async with db.transaction():
                campaign, records = await _prepare_export_records(
                    service, db, access, payload, is_docx=True
                )
                return await _persist_export_job(
                    service, db, user, payload, campaign, records
                )
        # Read-only exports take a consistent MVCC snapshot without row locks.
        async with db.transaction(isolation="repeatable_read", readonly=True):
            campaign, records = await _prepare_export_records(
                service, db, access, payload, is_docx=False
            )
        async with db.transaction():
            return await _persist_export_job(
                service, db, user, payload, campaign, records
            )


def safe_name(value: str) -> str:
    return (
        re.sub(r"[^\w .-]+", "_", value, flags=re.UNICODE).strip(" .")[:90]
        or "document"
    )


def records_xlsx(records: list[dict]) -> bytes:
    book = Workbook()
    sheet = book.active
    sheet.title = "Достижения"
    headers = [
        "ID",
        "ФИО",
        "Группа",
        "Соревнование / основание",
        "Дата мероприятия",
        "Результат",
        "Статус",
        "Источник",
        "Дипломы",
        "Артефакты",
        "Предмет",
        "Преподаватель",
        "Семестр",
        "Направление (код группы)",
        "Описание",
        "Личная роль",
        "Команда",
        "Трек / номинация",
        "Сайт соревнования",
        "Количество участников",
        "Призовой фонд",
        "Пояснение к ссылкам",
        "Почта",
        "Telegram",
        "Тип достижения",
        "Рекомендация от ИИ",
        "Основание рекомендации ИИ",
        "Дата проверки ИИ",
    ]
    sheet.append(headers)
    for r in records:
        d = r["data"]
        sheet.append(
            [
                str(r["id"]),
                d.get("name", r["name"]),
                d.get("educational_group", r["educational_group"]),
                d.get("competition", {}).get("name") or d.get("source_list", ""),
                d.get("won_on", ""),
                d.get("result", ""),
                r["status"],
                r["source"],
                "\n".join(f["name"] for f in r["files"]),
                "\n".join(d.get("artifacts", [])),
                d.get("course", {}).get("name", ""),
                d.get("course", {}).get("teacher", ""),
                r.get("campaign_title", ""),
                group_direction(d.get("educational_group") or r["educational_group"]),
                d.get("description", ""),
                d.get("role", ""),
                d.get("team", ""),
                d.get("track", ""),
                d.get("competition", {}).get("website", ""),
                d.get("competition", {}).get("participants", ""),
                d.get("competition", {}).get("prize_pool", ""),
                d.get("artifact_text", ""),
                d.get("email", ""),
                d.get("telegram_username", ""),
                achievement_label(r["source"], d),
                (r.get("ai_recommendation") or {}).get("conclusion", "Ещё не проверено"),
                "\n".join((r.get("ai_recommendation") or {}).get("details", {}).get("checks", [])),
                str((r.get("ai_recommendation") or {}).get("checked_at", "")),
            ]
        )
        for cell in sheet[sheet.max_row]:
            if isinstance(cell.value, str):
                cell.data_type = "s"
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="283A4D")
    for col, width in zip(
        "ABCDEFGHIJKL", (38, 32, 20, 40, 16, 35, 18, 16, 40, 45, 35, 30)
    ):
        sheet.column_dimensions[col].width = width
    from openpyxl.utils import get_column_letter
    for column in range(13, len(headers) + 1):
        sheet.column_dimensions[get_column_letter(column)].width = 38
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def records_csv(records: list[dict]) -> bytes:
    from openpyxl import load_workbook

    book = load_workbook(
        io.BytesIO(records_xlsx(records)), read_only=True, data_only=True
    )
    output = io.StringIO()
    writer = csv.writer(output, delimiter=";")
    for row in book.active.iter_rows(values_only=True):
        writer.writerow(
            [
                ("'" + str(v))
                if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@"))
                else v
                for v in row
            ]
        )
    book.close()
    return output.getvalue().encode("utf-8-sig")


def order_docx(snapshot: dict) -> bytes:
    template = Path(__file__).parent / "templates" / "order.docx"
    doc = Document(
        io.BytesIO(base64.b64decode(snapshot["template_base64"]))
        if snapshot.get("template_base64")
        else str(template)
    )
    config = snapshot["campaign"]["config"]
    substitutions = {
        "{{DATE}}": config.get("order_date", ""),
        "{{NUMBER}}": config.get("order_number", ""),
        "{{SIGNATORY}}": config.get("signatory", ""),
        "{{SESSION}}": config.get("session_label", "сессии"),
    }
    for paragraph in doc.paragraphs:
        for marker, value in substitutions.items():
            if marker in paragraph.text:
                for run in paragraph.runs:
                    if marker in run.text:
                        run.text = run.text.replace(marker, value)
    labels = {
        1: "Список участников, победителей и призёров соревнований по спортивному программированию и студентов секции ACM MISIS.",
        2: "Список победителей и призёров хакатонов и ИТ-соревнований.",
        3: "Список студентов, для которых действуют специальные условия учёта достижений.",
    }
    for number in (1, 2, 3):
        doc.add_page_break()
        for text in (
            f"Приложение {number}",
            f"к распоряжению от {config.get('order_date','')} № {config.get('order_number','')}",
            labels[number],
            config["restricted_wording"]
            if number == 3
            else "Рекомендовать лекторам учесть результаты и поставить «Отлично» на экзамене, зачёте с оценкой / «Зачтено» на зачёте.",
        ):
            paragraph = doc.add_paragraph(text)
            paragraph.paragraph_format.keep_with_next = True
            for run in paragraph.runs:
                run.font.name = "Times New Roman"
                run.font.size = Pt(14)
        records = [r for r in snapshot["records"] if r["appendix"] == number]
        groups: dict[str, list[dict[str, Any]]] = {}
        for r in records:
            course = r["data"]["course"]
            condition = (
                (course["benefit"] + "\n" + course["conditions"]) if number == 3 else ""
            )
            groups.setdefault(condition, []).append(r)
        index = 0
        if not records:
            doc.add_paragraph("Записей нет.")
        for condition, items in groups.items():
            if condition:
                for line in condition.split("\n"):
                    paragraph = doc.add_paragraph(line)
                    paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT
                    paragraph.paragraph_format.first_line_indent = Cm(0)
                    paragraph.paragraph_format.keep_with_next = True
                    for run in paragraph.runs:
                        run.font.name = "Times New Roman"
                        run.font.size = Pt(14)
            table = doc.add_table(rows=1, cols=5)
            table.autofit = False
            borders = OxmlElement("w:tblBorders")
            for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
                border = OxmlElement("w:" + edge)
                border.set(qn("w:val"), "single")
                border.set(qn("w:sz"), "4")
                border.set(qn("w:color"), "000000")
                borders.append(border)
            table._tbl.tblPr.append(borders)
            for cell, label in zip(
                table.rows[0].cells, ["№", "ФИО", "Группа", "Дисциплина", "Лектор"]
            ):
                cell.text = label
            repeat = OxmlElement("w:tblHeader")
            table.rows[0]._tr.get_or_add_trPr().append(repeat)
            for record in items:
                index += 1
                d = record["data"]
                cells = table.add_row().cells
                for cell, value in zip(
                    cells,
                    [
                        str(index),
                        d.get("name", record["name"]),
                        d.get("educational_group", record["educational_group"]),
                        d["course"]["name"],
                        d["course"]["teacher"],
                    ],
                ):
                    cell.text = value
                    for p in cell.paragraphs:
                        p.paragraph_format.space_after = Pt(4)
                        p.paragraph_format.space_before = Pt(4)
                        for run in p.runs:
                            run.font.name = "Times New Roman"
                            run.font.size = Pt(12)
                no_split = OxmlElement("w:cantSplit")
                table.rows[-1]._tr.get_or_add_trPr().append(no_split)
            for row in table.rows:
                for cell, width in zip(row.cells, (0.8, 4.6, 2.6, 5.3, 3.7)):
                    cell.width = Cm(width)
                    for paragraph in cell.paragraphs:
                        paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT
                        paragraph.paragraph_format.first_line_indent = Cm(0)
                        paragraph.paragraph_format.left_indent = Cm(0)
                        paragraph.paragraph_format.right_indent = Cm(0)
                        for run in paragraph.runs:
                            run.font.name = "Times New Roman"
                            run.font.size = Pt(12)
            for column, width in zip(table.columns, (0.8, 4.6, 2.6, 5.3, 3.7)):
                column.width = Cm(width)
    output = io.BytesIO()
    doc.save(output)
    return output.getvalue()


def build_export(job: dict, root: Path) -> Path:
    target = root / "exports" / f"{job['id']}.{job['format']}"
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".tmp")
    records = job["snapshot"]["records"]
    try:
        if job["format"] == "docx":
            temporary.write_bytes(order_docx(job["snapshot"]))
        elif job["format"] == "xlsx":
            temporary.write_bytes(records_xlsx(records))
        elif job["format"] == "csv":
            temporary.write_bytes(records_csv(records))
        else:
            with ZipFile(temporary, "w", ZIP_DEFLATED) as archive:
                archive.writestr("Реестр.xlsx", records_xlsx(records))
                for r in records:
                    d = r["data"]
                    folder = f"{safe_name(d.get('name',r['name']))}__{safe_name(d.get('competition',{}).get('name','Основание'))}__{r['id']}"
                    for i, f in enumerate(r["files"], start=1):
                        file = {**f, "id": UUID(str(f["id"]))}
                        source = file_path(root, file)
                        if not source.is_file() or hashlib_file(source) != f["sha256"]:
                            raise ValueError(
                                f"Не найден или повреждён оригинал: {f['name']} ({f['id']})"
                            )
                        archive.write(
                            source, f"{folder}/{i:02d}_{safe_name(f['name'])}"
                        )
                    archive.writestr(
                        f"{folder}/Артефакты.txt", "\n".join(d.get("artifacts", [])) + ("\n\nПояснение:\n" + d["artifact_text"] if d.get("artifact_text") else "")
                    )
                    if not r["files"]:
                        archive.writestr(
                            f"{folder}/Основание.txt",
                            d.get("result", "Утверждённый список"),
                        )
        temporary.replace(target)
        return target
    finally:
        temporary.unlink(missing_ok=True)


def hashlib_file(path):
    import hashlib

    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()
