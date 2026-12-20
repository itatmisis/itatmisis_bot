import ast
from datetime import datetime, timezone
from html import escape
from pathlib import Path
import re
from types import SimpleNamespace
import unittest

from pydantic import BaseModel

REPO_ROOT = Path(__file__).resolve().parents[1]


def _read_and_parse(rel_path: str) -> tuple[str, ast.Module]:
    source = (REPO_ROOT / rel_path).read_text(encoding="utf-8")
    return source, ast.parse(source, filename=rel_path)


def _exec_ast_nodes(nodes: list[ast.stmt], namespace: dict) -> dict:
    module = ast.Module(body=nodes, type_ignores=[])
    ast.fix_missing_locations(module)
    exec(compile(module, "<ast_extract>", "exec"), namespace)
    return namespace


def _assign_target_name(stmt: ast.stmt) -> str | None:
    if (
        isinstance(stmt, ast.Assign)
        and len(stmt.targets) == 1
        and isinstance(stmt.targets[0], ast.Name)
    ):
        return stmt.targets[0].id
    return None


def _load_notification_symbols() -> tuple[type[BaseModel], object, list[ast.stmt]]:
    _, tree = _read_and_parse("src/community/notifications.py")

    wanted_names = {
        "_SAFE_URL_RE",
        "_normalize_http_url",
        "_extract_stream_url",
        "NotificationOccurrence",
    }
    extracted: list[ast.stmt] = []
    for node in tree.body:
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.name in wanted_names:
                extracted.append(node)
        elif _assign_target_name(node) in wanted_names:
            extracted.append(node)

    ns = {
        "BaseModel": BaseModel,
        "datetime": datetime,
        "escape": escape,
        "re": re,
    }
    _exec_ast_nodes(extracted, ns)

    reminder_stmts: dict[str, ast.stmt] = {}
    for node in ast.walk(tree):
        if (
            isinstance(node, (ast.AsyncFunctionDef, ast.FunctionDef))
            and node.name == "schedule_user_reminders"
        ):
            for stmt in ast.walk(node):
                name = _assign_target_name(stmt)
                if name == "stream_url" and "_extract_stream_url" in ast.unparse(stmt):
                    reminder_stmts["stream_url"] = stmt
                elif name == "stream_line" and "Трансляция:" in ast.unparse(stmt):
                    reminder_stmts["stream_line"] = stmt
                elif name == "message" and "stream_line" in ast.unparse(stmt):
                    reminder_stmts["message"] = stmt
            break

    ordered = [
        reminder_stmts[k]
        for k in ("stream_url", "stream_line", "message")
        if k in reminder_stmts
    ]
    return ns["NotificationOccurrence"], ns["_extract_stream_url"], ordered


class CoworkingHtmlMentionTests(unittest.TestCase):
    def test_no_markdown_link_and_escape_imported(self) -> None:
        source, tree = _read_and_parse("src/controllers/coworking.py")
        self.assertNotIn("](tg://user?id=", source)
        self.assertIn('<a href="tg://user?id=', source)

        has_html_escape = any(
            isinstance(node, ast.ImportFrom)
            and node.module == "html"
            and any(alias.name == "escape" for alias in node.names)
            for node in ast.walk(tree)
        )
        self.assertTrue(
            has_html_escape,
            "src/controllers/coworking.py must import escape from html",
        )

    def test_html_mention_escapes_first_name_and_username(self) -> None:
        _, tree = _read_and_parse("src/controllers/coworking.py")
        found: dict[str, ast.stmt] = {}
        for node in ast.walk(tree):
            name = _assign_target_name(node)
            if name == "display_name" and "user.first_name" in ast.unparse(node):
                found["display_name"] = node
            elif name == "mention" and "tg://user?id=" in ast.unparse(node):
                found["mention"] = node

        self.assertEqual(sorted(found.keys()), ["display_name", "mention"])
        target_stmts = [found["display_name"], found["mention"]]

        xss_user = SimpleNamespace(
            username=None,
            first_name='<script>alert("xss")</script>',
            tg_id=123456,
        )
        ns = _exec_ast_nodes(target_stmts, {"escape": escape, "user": xss_user})
        self.assertEqual(
            ns["mention"],
            '<a href="tg://user?id=123456">&lt;script&gt;alert(&quot;xss&quot;)&lt;/script&gt;</a>',
        )
        self.assertNotIn("<script>", ns["mention"])
        self.assertNotIn("](tg://", ns["mention"])

        empty_name_user = SimpleNamespace(username=None, first_name="", tg_id=77)
        ns_fallback = _exec_ast_nodes(
            target_stmts, {"escape": escape, "user": empty_name_user}
        )
        self.assertEqual(
            ns_fallback["mention"], '<a href="tg://user?id=77">администратор</a>'
        )

        named_user = SimpleNamespace(username="admin_user", first_name="Admin", tg_id=88)
        ns_username = _exec_ast_nodes(
            target_stmts, {"escape": escape, "user": named_user}
        )
        self.assertEqual(ns_username["mention"], "@admin_user")


class NotificationStreamUrlTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        (
            self.NotificationOccurrence,
            self.extract_stream_url,
            self.reminder_stmts,
        ) = _load_notification_symbols()
        self.assertEqual(
            [_assign_target_name(s) for s in self.reminder_stmts],
            ["stream_url", "stream_line", "message"],
        )

    def _render_reminder(self, occurrence) -> str:
        fake_self = SimpleNamespace(
            _event_url=lambda event_id, *, delivery_id, content: (
                f"https://itam.misis.ru/events/{event_id}?d={delivery_id}&c={content}"
            )
        )
        ns = _exec_ast_nodes(
            self.reminder_stmts,
            {
                "_extract_stream_url": self.extract_stream_url,
                "escape": escape,
                "self": fake_self,
                "occurrence": occurrence,
                "local_starts_at": datetime(2026, 12, 20, 18, 30),
                "delivery_id": 99,
                "minutes": 30,
            },
        )
        return ns["message"]

    def _make_occurrence(self, *, place_name: str = "Аудитория Б-607", **extra):
        now = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)
        payload = {
            "id": 1,
            "event_id": 10,
            "title": "ITAM Meetup",
            "starts_at": now,
            "place_name": place_name,
            "status": "scheduled",
            "updated_at": now,
            **extra,
        }
        return self.NotificationOccurrence(**payload)

    async def test_reminder_includes_stream_link_from_online_url(self) -> None:
        occ = self._make_occurrence(
            place_name="Онлайн",
            online_url="https://telemost.yandex.ru/j/12345?a=1&b=2",
        )
        self.assertEqual(
            self.extract_stream_url(occ),
            "https://telemost.yandex.ru/j/12345?a=1&b=2",
        )
        msg = self._render_reminder(occ)
        self.assertIn(
            'Трансляция: <a href="https://telemost.yandex.ru/j/12345?a=1&amp;b=2">подключиться</a>\n\n<a href="',
            msg,
        )
        self.assertIn("Открыть событие</a>", msg)

    async def test_reminder_extracts_stream_link_from_place_name(self) -> None:
        occ = self._make_occurrence(
            place_name="Онлайн (https://meet.google.com/abc-defg-hij).",
        )
        self.assertEqual(
            self.extract_stream_url(occ),
            "https://meet.google.com/abc-defg-hij",
        )
        msg = self._render_reminder(occ)
        self.assertIn(
            'Трансляция: <a href="https://meet.google.com/abc-defg-hij">подключиться</a>\n\n<a href="',
            msg,
        )

    async def test_reminder_ignores_javascript_urls(self) -> None:
        occ_online = self._make_occurrence(
            place_name="Аудитория Б-607",
            online_url="javascript:alert(1)",
        )
        self.assertIsNone(self.extract_stream_url(occ_online))
        msg_online = self._render_reminder(occ_online)
        self.assertNotIn("Трансляция:", msg_online)
        self.assertNotIn("javascript:", msg_online)

        occ_place = self._make_occurrence(place_name="javascript:alert(1)")
        self.assertIsNone(self.extract_stream_url(occ_place))
        msg_place = self._render_reminder(occ_place)
        self.assertNotIn("Трансляция:", msg_place)

    async def test_reminder_keeps_normal_format_without_url(self) -> None:
        occ = self._make_occurrence(place_name="Аудитория Б-607")
        self.assertIsNone(occ.online_url)
        self.assertIsNone(self.extract_stream_url(occ))
        msg = self._render_reminder(occ)
        self.assertNotIn("Трансляция:", msg)
        self.assertIn('Место: Аудитория Б-607\n\n<a href="', msg)


class ProfileCancelStateFilterTests(unittest.TestCase):
    def test_cancel_handler_restricted_to_profile_form_state(self) -> None:
        _, tree = _read_and_parse("src/bot/handlers/profile_user.py")

        imports_state_filter = any(
            isinstance(node, ast.ImportFrom)
            and node.module == "aiogram.filters"
            and any(alias.name == "StateFilter" for alias in node.names)
            for node in ast.walk(tree)
        )
        self.assertTrue(
            imports_state_filter,
            "src/bot/handlers/profile_user.py must import StateFilter from aiogram.filters",
        )

        cancel_fn = next(
            (
                node
                for node in ast.walk(tree)
                if isinstance(node, (ast.AsyncFunctionDef, ast.FunctionDef))
                and node.name == "cancel_handler"
            ),
            None,
        )
        self.assertIsNotNone(cancel_fn, "cancel_handler not found")

        message_decorators = [
            dec
            for dec in cancel_fn.decorator_list
            if isinstance(dec, ast.Call)
            and isinstance(dec.func, ast.Attribute)
            and dec.func.attr == "message"
        ]
        self.assertGreaterEqual(len(message_decorators), 2)

        for dec in message_decorators:
            has_profile_form_filter = any(
                isinstance(arg, ast.Call)
                and isinstance(arg.func, ast.Name)
                and arg.func.id == "StateFilter"
                and any(
                    isinstance(inner, ast.Name) and inner.id == "ProfileForm"
                    for inner in arg.args
                )
                for arg in dec.args
            )
            self.assertTrue(
                has_profile_form_filter,
                f"Decorator {ast.unparse(dec)} on cancel_handler must include StateFilter(ProfileForm)",
            )


class BotMainPoolServerSettingsTests(unittest.TestCase):
    def test_create_pool_sets_server_settings_timeouts(self) -> None:
        _, tree = _read_and_parse("src/bot/main.py")
        create_pool_calls = [
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "create_pool"
        ]
        self.assertTrue(
            create_pool_calls, "asyncpg.create_pool call not found in src/bot/main.py"
        )

        found_settings: dict[str, str] = {}
        for call in create_pool_calls:
            for kw in call.keywords:
                if kw.arg == "server_settings" and isinstance(kw.value, ast.Dict):
                    for k, v in zip(kw.value.keys, kw.value.values):
                        if isinstance(k, ast.Constant) and isinstance(v, ast.Constant):
                            found_settings[str(k.value)] = str(v.value)

        self.assertEqual(found_settings.get("application_name"), "itam-bot")
        self.assertEqual(found_settings.get("lock_timeout"), "5000")
        self.assertEqual(
            found_settings.get("idle_in_transaction_session_timeout"), "15000"
        )
        self.assertEqual(found_settings.get("jit"), "off")


class AdminSeriesPublishProgramScopeTests(unittest.TestCase):
    def test_publish_program_passes_club_id_in_resource_scope(self) -> None:
        _, tree = _read_and_parse("src/web/routes/admin_series.py")
        publish_fn = next(
            (
                node
                for node in ast.walk(tree)
                if isinstance(node, (ast.AsyncFunctionDef, ast.FunctionDef))
                and node.name == "publish_series_program"
            ),
            None,
        )
        self.assertIsNotNone(
            publish_fn, "publish_series_program not found in src/web/routes/admin_series.py"
        )

        scope_calls = [
            node
            for node in ast.walk(publish_fn)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "ResourceScope"
        ]
        self.assertTrue(scope_calls, "ResourceScope call not found in publish_program")

        has_club_id = any(
            kw.arg == "club_id" and ast.unparse(kw.value) == "current.attribution.lead_club_id"
            for call in scope_calls
            for kw in call.keywords
        )
        self.assertTrue(
            has_club_id,
            "publish_program must pass club_id=current.attribution.lead_club_id to ResourceScope",
        )


if __name__ == "__main__":
    unittest.main()
