from __future__ import annotations

import csv
from datetime import UTC, datetime
from io import BytesIO, StringIO
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from openpyxl import load_workbook

from community.attendance import AttendanceExportRecord
from community.events import ApplicationFormField
from community.participation import Application
from web.routes.admin_attendance import attendance_csv
from web.routes.admin_participation import (
    event_applications_csv,
    event_applications_xlsx,
)


def response_rows(response: object) -> list[list[str]]:
    body = response.body.decode("utf-8").removeprefix("\ufeff")
    return list(csv.reader(StringIO(body)))


class AdminEventExportTests(unittest.IsolatedAsyncioTestCase):
    async def test_application_export_includes_custom_fields_and_neutralizes_formulas(
        self,
    ) -> None:
        submitted_at = datetime(2026, 9, 5, 12, 30, tzinfo=UTC)
        application = Application(
            id=11,
            event_id=13,
            user_id=42,
            application_type="individual",
            status="submitted",
            note='=HYPERLINK("bad")',
            form_answers={
                "full_name": "Иван Иванович Иванов",
                "telegram": "@ivan_new",
                "educational_group": "БИВТ-25-1",
                "role": "+developer",
            },
            form_snapshot=[
                ApplicationFormField(
                    id="full_name",
                    label="ФИО",
                    prefill="full_name",
                ),
                ApplicationFormField(
                    id="telegram",
                    label="Телеграм",
                    prefill="telegram",
                ),
                ApplicationFormField(
                    id="educational_group",
                    label="Учебная группа",
                    prefill="educational_group",
                ),
                ApplicationFormField(id="role", label="Роль"),
            ],
            user_display_name="Устаревшее Имя",
            user_username="ivan_old",
            user_educational_group=None,
            created_at=submitted_at,
        )
        repository = SimpleNamespace(
            get_event_scope=AsyncMock(return_value=(1, None, None, None)),
            list_event_applications=AsyncMock(return_value=[application]),
        )
        service = SimpleNamespace(repository=repository)

        with patch("web.routes.admin_participation.has_permission", return_value=True):
            response = await event_applications_csv(
                event_id=13,
                user=SimpleNamespace(id=7),
                service=service,
            )

        rows = response_rows(response)
        self.assertEqual(rows[0][-1], "Роль")
        self.assertEqual(rows[0].count("ФИО"), 0)
        self.assertEqual(rows[1][1:5], [
            "Иван Иванович Иванов",
            "'@ivan_new",
            "42",
            "БИВТ-25-1",
        ])
        self.assertEqual(rows[1][9], '\'=HYPERLINK("bad")')
        self.assertEqual(rows[1][-1], "'+developer")
        self.assertIn(
            "itam-event-13-applications.csv", response.headers["content-disposition"]
        )

    async def test_application_export_creates_readable_excel_workbook(self) -> None:
        application = Application(
            id=11,
            event_id=13,
            user_id=42,
            team_name="Byte Force",
            application_type="individual",
            status="rejected",
            note='=HYPERLINK("bad")',
            review_message="Попробуйте снова",
            form_answers={
                "full_name": "Иван Иванович Иванов",
                "telegram": "@ivan_new",
                "educational_group": "БИВТ-25-1",
                "role": "+developer",
            },
            form_snapshot=[
                ApplicationFormField(
                    id="full_name",
                    label="ФИО",
                    prefill="full_name",
                ),
                ApplicationFormField(
                    id="telegram",
                    label="Телеграм",
                    prefill="telegram",
                ),
                ApplicationFormField(
                    id="educational_group",
                    label="Учебная группа",
                    prefill="educational_group",
                ),
                ApplicationFormField(id="role", label="Роль"),
            ],
            user_display_name="Устаревшее Имя",
            user_username="ivan_old",
            user_educational_group=None,
            created_at=datetime(2026, 9, 5, 12, 30, tzinfo=UTC),
        )
        repository = SimpleNamespace(
            get_event_scope=AsyncMock(return_value=(1, None, None, None)),
            list_event_applications=AsyncMock(return_value=[application]),
        )
        service = SimpleNamespace(repository=repository)

        with patch("web.routes.admin_participation.has_permission", return_value=True):
            response = await event_applications_xlsx(
                event_id=13,
                user=SimpleNamespace(id=7),
                service=service,
            )

        workbook = load_workbook(BytesIO(response.body), data_only=False)
        worksheet = workbook["Заявки"]
        self.assertEqual(worksheet.freeze_panes, "A2")
        self.assertEqual(worksheet["B2"].value, "Иван Иванович Иванов")
        self.assertEqual(worksheet["C2"].value, "'@ivan_new")
        self.assertEqual(worksheet["E2"].value, "БИВТ-25-1")
        self.assertEqual(
            [cell.value for cell in worksheet[1]].count("ФИО"),
            1,
        )
        self.assertEqual(
            [cell.value for cell in worksheet[1]].count("Учебная группа"),
            1,
        )
        self.assertEqual(worksheet["I2"].value, "Byte Force")
        self.assertEqual(worksheet["J2"].value, '\'=HYPERLINK("bad")')
        self.assertEqual(worksheet.cell(row=2, column=14).value, "'+developer")
        self.assertIn(
            "itam-event-13-applications.xlsx",
            response.headers["content-disposition"],
        )

    async def test_attendance_export_contains_current_status(self) -> None:
        checked_in_at = datetime(2026, 9, 5, 13, 0, tzinfo=UTC)
        record = AttendanceExportRecord(
            id=9,
            occurrence_id=21,
            user_id=42,
            display_name="Мария Петрова",
            username="maria",
            educational_group="БИВТ-2",
            source="self_qr",
            status="confirmed",
            checked_in_at=checked_in_at,
            event_title="Мастер-класс",
            starts_at=checked_in_at,
        )
        repository = SimpleNamespace(
            get_occurrence_scope=AsyncMock(return_value=(1, 13, None, None, None)),
            list_attendance_for_export=AsyncMock(return_value=[record]),
        )
        service = SimpleNamespace(repository=repository)

        with patch("web.routes.admin_attendance.has_permission", return_value=True):
            response = await attendance_csv(
                occurrence_id=21,
                user=SimpleNamespace(id=7),
                service=service,
            )

        rows = response_rows(response)
        repository.list_attendance_for_export.assert_awaited_once_with(
            scope="occurrence", resource_id=21
        )
        self.assertEqual(rows[1][1], "Мария Петрова")
        self.assertEqual(rows[1][5:7], ["confirmed", "self_qr"])
        self.assertIn(
            "itam-occurrence-21-attendance.csv", response.headers["content-disposition"]
        )


if __name__ == "__main__":
    unittest.main()
