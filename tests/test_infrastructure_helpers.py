import importlib.util
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]


def module(name, filename):
    spec = importlib.util.spec_from_file_location(name, ROOT / "deploy" / filename)
    assert spec is not None and spec.loader is not None
    injected_fcntl = False
    if "fcntl" not in sys.modules and importlib.util.find_spec("fcntl") is None:
        stub = types.ModuleType("fcntl")
        stub.LOCK_EX = 2  # type: ignore[attr-defined]
        stub.LOCK_NB = 4  # type: ignore[attr-defined]
        stub.LOCK_UN = 8  # type: ignore[attr-defined]
        stub.flock = lambda *_args, **_kwargs: None  # type: ignore[attr-defined]
        sys.modules["fcntl"] = stub
        injected_fcntl = True
    try:
        loaded = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(loaded)
        return loaded
    finally:
        if injected_fcntl:
            sys.modules.pop("fcntl", None)


assets = module("static_assets", "preserve-static-assets.py")
health = module("server_health", "server-health.py")


class InfrastructureHelpersTests(unittest.TestCase):
    def test_old_hashed_chunks_survive_and_mutable_aliases_are_excluded(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = root / "first"
            second = root / "second"
            first.mkdir()
            second.mkdir()
            (first / "index-abc.js").write_text("old")
            (first / "index.js").write_text("alias old")
            (second / "index-def.js").write_text("new")
            (second / "index.js").write_text("alias new")
            assets.merge_assets(first, root / "output", "release1", community=True)
            assets.merge_assets(second, root / "output", "release2", community=True)
            served = root / "output/assets"
            self.assertEqual((served / "index-abc.js").read_text(), "old")
            self.assertEqual((served / "index-def.js").read_text(), "new")
            self.assertFalse((served / "index.js").exists())
            (second / "index-abc.js").write_text("collision")
            with self.assertRaises(ValueError):
                assets.merge_assets(second, root / "output", "release3", community=True)
            self.assertEqual((served / "index-abc.js").read_text(), "old")

    def test_frontend_index_references_must_exist_in_export(self):
        with tempfile.TemporaryDirectory() as directory:
            assets_dir = Path(directory)
            (assets_dir / "index-abc.js").write_text("js")
            (assets_dir / "index-def.css").write_text("css")
            index = (
                '<script type="module" src="/community/app/assets/index-abc.js"></script>'
                '<link rel="stylesheet" href="/community/app/assets/index-def.css?release=1">'
            )
            self.assertEqual(
                assets.verify_index_assets(index, assets_dir),
                ["index-abc.js", "index-def.css"],
            )
            (assets_dir / "index-def.css").unlink()
            with self.assertRaisesRegex(ValueError, "index-def.css"):
                assets.verify_index_assets(index, assets_dir)

    def test_frontend_index_rejects_unsafe_asset_reference(self):
        index = '<script src="/community/app/assets/../secret.js"></script>'
        with self.assertRaisesRegex(ValueError, "Unsafe asset reference"):
            assets.referenced_assets(index)

    def test_public_mini_app_probe_checks_entry_assets(self):
        class Headers:
            def __init__(self, content_type):
                self.content_type = content_type

            def get_content_type(self):
                return self.content_type

        class Response:
            def __init__(self, content_type, body=b""):
                self.headers = Headers(content_type)
                self.body = body

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def read(self):
                return self.body

        html = (
            b'<script src="/community/app/assets/index-test.js"></script>'
            b'<link rel="stylesheet" href="/community/app/assets/index-test.css">'
        )
        responses = [
            Response("text/html", html),
            Response("text/css"),
            Response("application/javascript"),
        ]
        with patch.object(health, "urlopen", side_effect=responses) as probe:
            self.assertEqual(health.community_mini_app_asset_issues(), [])
            self.assertEqual(probe.call_count, 3)

    def test_public_mini_app_probe_reports_failure_without_details(self):
        with patch.object(health, "urlopen", side_effect=TimeoutError("private")):
            self.assertEqual(
                health.community_mini_app_asset_issues(),
                ["public Mini App entry assets unavailable: TimeoutError"],
            )

    def test_reviewed_exits_are_ignored_but_missing_and_unknown_are_reported(self):
        actual = {
            "api": {"State": {"Running": True, "Status": "running", "Health": {"Status": "healthy"}}},
            "migrate": {"State": {"Running": False, "Status": "exited"}},
            "unknown": {"State": {"Running": False, "Status": "exited"}},
        }
        issues = health.container_issues(["api", "worker"], actual, {"migrate": "successful one-shot"})
        self.assertEqual(issues, ["worker: missing", "unknown: absent from reviewed inventory"])
        actual["api"]["State"]["Health"]["Status"] = "unhealthy"
        self.assertIn("api: unhealthy", health.container_issues(["api"], actual, ["migrate", "unknown"]))

    def test_running_welcome_bot_with_broken_telegram_route_is_reported(self):
        name = "misis-welcome-bot-telegram_bot-1"
        actual = {name: {"State": {"Running": True, "Status": "running"}}}
        self.assertEqual(health.container_issues([name], actual, {}), [])
        with patch.object(health, "run", side_effect=RuntimeError("private diagnostic")):
            self.assertEqual(
                health.welcome_api_issues({}, actual),
                [name + ": Telegram HTTPS unavailable"],
            )
        with patch.object(health, "run", return_value=""):
            self.assertEqual(health.welcome_api_issues({}, actual), [])

    def test_transient_welcome_bot_network_failure_does_not_alert(self):
        name = "misis-welcome-bot-telegram_bot-1"
        issue = name + ": Telegram HTTPS unavailable"

        sustained, counts = health.sustained_welcome_api_issues([issue], {})
        self.assertEqual(sustained, [])
        self.assertEqual(counts[name], 1)

        sustained, counts = health.sustained_welcome_api_issues([issue], counts)
        self.assertEqual(sustained, [])
        self.assertEqual(counts[name], 2)

        sustained, counts = health.sustained_welcome_api_issues([issue], counts)
        self.assertEqual(sustained, [issue])
        self.assertEqual(counts[name], 3)

        sustained, counts = health.sustained_welcome_api_issues([], counts)
        self.assertEqual(sustained, [])
        self.assertEqual(counts[name], 0)

    def test_runtime_log_probe_emits_only_fixed_aggregate_counters(self):
        actual = {
            name: {"State": {"Running": True}}
            for names in health.COMMUNITY_CONTAINERS.values()
            for name in names
        }
        api_log = "\n".join(
            (
                "2026-09-17 level=ERROR service=api http_request_failed request_id=safe "
                "error_type=RuntimeError secret=must-not-be-returned",
                "2026-09-17 level=WARNING service=api readiness_check dependency=redis "
                "outcome=error error_type=TimeoutError",
                "2026-09-17 service=api mini_app_boot request_id=safe event=boot_started "
                "stage=bootstrap outcome=ok",
                "2026-09-17 service=api mini_app_boot request_id=safe event=recovery_shown "
                "stage=watchdog outcome=shown",
            )
        )
        bot_log = "\n".join(
            (
                "2026-09-17 service=bot event=telegram_poll stage=request outcome=retry "
                "failure_count=4 error_type=TimeoutError",
                "2026-09-17 service=bot event=scheduler_task outcome=unhandled_failure "
                "error_type=RuntimeError",
                "2026-09-17 service=bot event=mentorship_delivery stage=finish "
                "outcome=failed attempt=3",
            )
        )

        def logs(command, timeout=15):
            del timeout
            return bot_log if command[-1].endswith("-bot-1") else api_log

        with patch.object(health, "run_combined", side_effect=logs):
            check = health.community_runtime_probe(actual)

        self.assertFalse(check["ok"])
        self.assertEqual(check["metrics"]["api_exceptions"], 2)
        self.assertEqual(check["metrics"]["readiness_errors"], 2)
        self.assertEqual(check["metrics"]["worker_failures"], 1)
        self.assertEqual(check["metrics"]["terminal_deliveries"], 1)
        self.assertEqual(check["metrics"]["polling_failure_count"], 4)
        self.assertEqual(check["metrics"]["boot_started"], 2)
        self.assertEqual(check["metrics"]["recovery_shown"], 2)
        self.assertNotIn("must-not-be-returned", json.dumps(check))
        self.assertNotIn("request_id", json.dumps(check))

    def test_log_command_combines_stdout_and_stderr_without_shell(self):
        completed = health.subprocess.CompletedProcess(
            ["docker", "logs"],
            0,
            stdout="stdout-record\n",
            stderr="stderr-record\n",
        )
        with patch.object(health.subprocess, "run", return_value=completed) as run:
            output = health.run_combined(["docker", "logs", "container"])

        self.assertIn("stdout-record", output)
        self.assertIn("stderr-record", output)
        self.assertFalse(run.call_args.kwargs["shell"])
        self.assertEqual(run.call_args.args[0], ["docker", "logs", "container"])

    def test_empty_runtime_log_window_has_bounded_startup_grace(self):
        now = datetime(2026, 9, 17, 16, 0, tzinfo=timezone.utc)
        container = health.COMMUNITY_CONTAINERS["api"][0]

        def actual(started_at):
            return {
                container: {
                    "State": {"Running": True, "StartedAt": started_at.isoformat()}
                }
            }

        with patch.object(health, "run_combined", return_value=""):
            grace = health.community_runtime_probe(
                actual(now - timedelta(seconds=30)), now.timestamp()
            )
            expired = health.community_runtime_probe(
                actual(now - timedelta(minutes=4)), now.timestamp()
            )

        self.assertTrue(grace["ok"])
        self.assertTrue(grace["metrics"]["startup_grace"])
        self.assertFalse(expired["ok"])
        self.assertFalse(expired["metrics"]["startup_grace"])

    def test_polling_recovery_clears_runtime_alert(self):
        metrics = health._count_runtime_signals(
            "",
            "\n".join(
                (
                    "event=telegram_poll outcome=retry failure_count=8",
                    "event=telegram_poll outcome=recovered failure_count=8",
                )
            ),
        )
        self.assertEqual(metrics["polling_failure_count"], 0)

    def test_repeated_mini_app_recovery_triggers_runtime_alert(self):
        container = health.COMMUNITY_CONTAINERS["api"][0]
        actual = {container: {"State": {"Running": True}}}
        recovery = (
            "service=api logger=test mini_app_boot event=recovery_shown "
            "stage=recovery outcome=timeout"
        )
        below_threshold = "\n".join(
            [recovery] * (health.BOOT_FAILURE_THRESHOLD - 1)
        )
        at_threshold = "\n".join([recovery] * health.BOOT_FAILURE_THRESHOLD)

        with patch.object(health, "run_combined", return_value=below_threshold):
            healthy = health.community_runtime_probe(actual)
        with patch.object(health, "run_combined", return_value=at_threshold):
            unhealthy = health.community_runtime_probe(actual)

        self.assertTrue(healthy["ok"])
        self.assertFalse(unhealthy["ok"])
        self.assertEqual(
            unhealthy["metrics"]["recovery_shown"],
            health.BOOT_FAILURE_THRESHOLD,
        )

    def test_nginx_probe_parses_retry_timings_without_exposing_targets(self):
        now = datetime(2026, 9, 17, 16, 0, tzinfo=timezone.utc)
        recent = now - timedelta(minutes=1)
        legacy = recent - timedelta(seconds=30)
        old = now - timedelta(minutes=20)
        log = "\n".join(
            (
                f"{recent.isoformat()} request_id=a route_class=api method=GET "
                "status=200 upstream=127.0.0.1:8008, 127.0.0.1:8009 "
                "upstream_status=502, 200 rt=1.400 uct=0.001, 0.001 "
                "uht=1.200, 0.020 urt=1.200, 0.020",
                f"{recent.isoformat()} request_id=b route_class=app_asset_js "
                "method=GET status=404 upstream=- upstream_status=- rt=0.001 "
                "uct=- uht=- urt=-",
                f"{legacy.isoformat()} method=GET uri=/private?token=secret "
                "status=200 bytes=1 rt=0.001 urt=0.001",
                f"{old.isoformat()} request_id=c route_class=api method=GET "
                "status=503 upstream=127.0.0.1:8008 upstream_status=503 "
                "rt=3.000 uct=0.001 uht=3.000 urt=3.000",
            )
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "community.log"
            path.write_text(log, encoding="utf-8")
            check = health.community_nginx_probe(now.timestamp(), (path,))

        self.assertTrue(check["ok"])
        self.assertEqual(check["metrics"]["requests"], 3)
        self.assertEqual(check["metrics"]["upstream_failures"], 1)
        self.assertEqual(check["metrics"]["slow_upstream"], 1)
        self.assertEqual(check["metrics"]["asset_404"], 1)
        self.assertEqual(check["metrics"]["unsafe_target_fields"], 1)
        self.assertEqual(check["metrics"]["latest_format_safe"], 1)
        serialized = json.dumps(check)
        self.assertNotIn("/private", serialized)
        self.assertNotIn("token", serialized)

    def test_latest_legacy_nginx_format_is_unhealthy(self):
        now = datetime(2026, 9, 17, 16, 0, tzinfo=timezone.utc)
        line = (
            f"{(now - timedelta(seconds=5)).isoformat()} method=GET "
            "uri=/community/app/?token=secret status=200 bytes=1 rt=0.010 urt=0.009"
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "community.log"
            path.write_text(line, encoding="utf-8")
            check = health.community_nginx_probe(now.timestamp(), (path,))

        self.assertFalse(check["ok"])
        self.assertEqual(check["metrics"]["latest_format_safe"], 0)
        self.assertNotIn("secret", json.dumps(check))

    def test_empty_nginx_window_has_bounded_startup_grace(self):
        now = datetime(2026, 9, 17, 16, 0, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "community.log"
            path.write_text("", encoding="utf-8")
            recent = now.timestamp() - 30
            os.utime(path, (recent, recent))
            grace = health.community_nginx_probe(now.timestamp(), (path,))

            old = now.timestamp() - 4 * 60
            os.utime(path, (old, old))
            expired = health.community_nginx_probe(now.timestamp(), (path,))

        self.assertTrue(grace["ok"])
        self.assertTrue(grace["metrics"]["startup_grace"])
        self.assertFalse(expired["ok"])
        self.assertFalse(expired["metrics"]["startup_grace"])

    def test_safe_nginx_timing_log_is_healthy_below_series_thresholds(self):
        now = datetime(2026, 9, 17, 16, 0, tzinfo=timezone.utc)
        line = (
            f"{(now - timedelta(seconds=5)).isoformat()} request_id=a "
            "route_class=app_shell method=GET status=200 upstream=127.0.0.1:8009 "
            "upstream_status=200 rt=0.010 uct=0.001 uht=0.005 urt=0.009"
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "community.log"
            path.write_text(line, encoding="utf-8")
            check = health.community_nginx_probe(now.timestamp(), (path,))

        self.assertTrue(check["ok"])
        self.assertEqual(check["metrics"]["requests"], 1)

    def test_tls_certificate_alert_routes_failure_to_containers_system(self):
        checks = {
            "containers_system": health.result(True, "All expected containers are running"),
            "tls_certificate": health.result(False, "TLS certificate expires in 5d (< 14d)"),
        }
        health.apply_tls_certificate_alert(checks)
        self.assertFalse(checks["containers_system"]["ok"])
        self.assertIn("TLS certificate expires in 5d", checks["containers_system"]["message"])

    def test_community_sql_tracks_10_minute_stuck_job_threshold(self):
        self.assertIn("interval '10 minutes'", health.COMMUNITY_SQL)
        self.assertNotIn("interval '65 minutes'", health.COMMUNITY_SQL)


if __name__ == "__main__":
    unittest.main()
