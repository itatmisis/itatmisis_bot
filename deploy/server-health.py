#!/usr/bin/env python3
"""Read-only probes of all Docker daemons; expose bounded local health results."""
from __future__ import annotations

import argparse
import fcntl
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from html.parser import HTMLParser
import http.server
import json
import os
from pathlib import Path
import re
import shutil
import socket
import ssl
import subprocess
import time
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, urlopen

CONFIG = Path("/etc/itam-health/inventory.json")
REPORT = Path("/run/itam-health/report.json")
STATE = Path("/var/lib/itam-health/state.json")
WELCOME_BOTS = (
    "misis-welcome-bot-telegram_bot-1",
    "misis-welcome-bot-telegram_bot_en-1",
)
WELCOME_API_FAILURE_THRESHOLD = 3
COMMUNITY_MINI_APP_URL = "https://itatmisis.ru/community/app/"
INFO_ASSET_VERIFIER = Path("/usr/local/lib/itam/verify-info-assets.py")
COMMUNITY_CONTAINERS = {
    "api": (
        "itam-prod-bot-api_blue-1",
        "itam-prod-bot-api_green-1",
    ),
    "bot": ("itam-prod-bot-bot-1",),
}
COMMUNITY_NGINX_LOGS = (
    Path("/var/log/nginx/itam-community-access.log"),
    Path("/var/log/nginx/itam-community-access.log.1"),
)
OBSERVABILITY_WINDOW_SECONDS = 10 * 60
OBSERVABILITY_LOG_TAIL_BYTES = 8 * 1024 * 1024
NGINX_SERIES_THRESHOLD = 3
READINESS_FAILURE_MINUTES_THRESHOLD = 3
NGINX_SLOW_UPSTREAM_SECONDS = 1.0
NGINX_SLOW_SERIES_THRESHOLD = 5
TELEGRAM_POLL_FAILURE_THRESHOLD = 3
BOOT_FAILURE_THRESHOLD = 3
FALLBACK_FAILURE_MINUTES_THRESHOLD = 3
OBSERVABILITY_STARTUP_GRACE_SECONDS = 3 * 60


_FIELD_START = re.compile(r"(?:^|\s)([a-z][a-z0-9_]*)=")
_NUMBER = re.compile(r"-?\d+(?:\.\d+)?")


class _MiniAppAssetParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.references = []

    def handle_starttag(self, tag, attrs):
        attribute = "src" if tag == "script" else "href" if tag == "link" else None
        if attribute is None:
            return
        for name, value in attrs:
            if name != attribute or not value:
                continue
            path = urlsplit(value).path
            if "/assets/" in path or path.endswith(("/boot-recovery.js", "/telegram-bootstrap.js", "/telegram-web-app.js")):
                self.references.append(value)


def run(args, timeout=15):
    result = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    if result.returncode:
        raise RuntimeError(f"probe command failed ({result.returncode})")
    return result.stdout


def run_combined(args, timeout=15):
    """Return both process streams for log-only commands, without invoking a shell."""
    completed = subprocess.run(
        args,
        capture_output=True,
        text=True,
        timeout=timeout,
        shell=False,
    )
    if completed.returncode:
        raise RuntimeError(f"probe command failed ({completed.returncode})")
    return "\n".join(
        stream for stream in (completed.stdout, completed.stderr) if stream
    )


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.chmod(0o644)
    temporary.replace(path)


def result(ok, message, **metrics):
    return {"ok": bool(ok), "message": message, "metrics": metrics}


def structured_fields(line):
    """Parse key=value fields without assuming that values never contain spaces."""
    matches = list(_FIELD_START.finditer(line))
    fields = {}
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(line)
        fields[match.group(1)] = line[match.end():end].strip()
    return fields


def numeric_values(value):
    return [float(match.group()) for match in _NUMBER.finditer(value or "")]


def _signal_minute(line):
    """Docker timestamps provide a bounded minute bucket for sustained failures."""
    try:
        stamp = datetime.fromisoformat(line.split()[0].replace("Z", "+00:00"))
        return int(stamp.timestamp() // 60)
    except (ValueError, IndexError):
        return None


def _count_runtime_signals(api_logs, bot_logs):
    """Reduce privacy-safe application logs to fixed, non-identifying counters."""
    metrics = {
        "api_exceptions": 0,
        "readiness_errors": 0,
        "readiness_failure_minutes": 0,
        "rate_limit_errors": 0,
        "boot_aggregate_errors": 0,
        "rate_limit_failure_minutes": 0,
        "boot_aggregate_failure_minutes": 0,
        "boot_unhealthy_attempts": 0,
        "boot_started": 0,
        "boot_succeeded": 0,
        "boot_failed": 0,
        "recovery_shown": 0,
        "bot_runtime_failures": 0,
        "bot_dependency_failures": 0,
        "bot_update_failures": 0,
        "worker_failures": 0,
        "terminal_deliveries": 0,
        "recipient_unavailable": 0,
        "scheduler_saturation": 0,
        "polling_failure_count": 0,
        "runtime_log_lines": 0,
        "structured_log_lines": 0,
    }
    for line in (api_logs + "\n" + bot_logs).splitlines():
        if not line.strip():
            continue
        metrics["runtime_log_lines"] += 1
        fields = structured_fields(line)
        if fields.get("service") in {"api", "bot"}:
            metrics["structured_log_lines"] += 1
    boot_events = {key: set() for key in (
        "boot_started", "boot_succeeded", "boot_failed", "recovery_shown"
    )}
    fallback_minutes = {"rate_limit": set(), "boot_aggregate": set(), "readiness": set()}
    fallback_undated = {"rate_limit": 0, "boot_aggregate": 0, "readiness": 0}
    for line_number, line in enumerate(api_logs.splitlines()):
        fields = structured_fields(line)
        if "http_request_failed " in line:
            metrics["api_exceptions"] += 1
        if "readiness_check " in line and fields.get("outcome") == "error":
            metrics["readiness_errors"] += 1
            minute = _signal_minute(line)
            if minute is None:
                fallback_undated["readiness"] += 1
            else:
                fallback_minutes["readiness"].add(minute)
        if (
            "rate_limit_unavailable " in line
            or "authenticated_rate_limit_unavailable " in line
        ):
            metrics["rate_limit_errors"] += 1
            minute = _signal_minute(line)
            if minute is None:
                fallback_undated["rate_limit"] += 1
            else:
                fallback_minutes["rate_limit"].add(minute)
        if (
            "mini_app_boot_aggregate " in line
            and fields.get("outcome") == "error"
        ):
            metrics["boot_aggregate_errors"] += 1
            minute = _signal_minute(line)
            if minute is None:
                fallback_undated["boot_aggregate"] += 1
            else:
                fallback_minutes["boot_aggregate"].add(minute)
        if "mini_app_boot " in line:
            event = fields.get("event")
            if event in {
                "boot_started",
                "boot_succeeded",
                "boot_failed",
                "recovery_shown",
            }:
                # A page can emit SDK, auth and watchdog failures, possibly
                # through both API instances. Keep its identity only in memory.
                client_id = fields.get("client_request_id")
                identity = ("client", client_id) if client_id else ("line", line_number)
                boot_events[event].add(identity)

    for event, identities in boot_events.items():
        metrics[event] = len(identities)
    metrics["boot_unhealthy_attempts"] = len(
        (boot_events["boot_failed"] | boot_events["recovery_shown"])
        - boot_events["boot_succeeded"]
    )
    for kind in fallback_minutes:
        metrics[kind + "_failure_minutes"] = (
            len(fallback_minutes[kind]) + fallback_undated[kind]
        )

    polling_failure_count = 0
    for line in bot_logs.splitlines():
        fields = structured_fields(line)
        event = fields.get("event")
        outcome = fields.get("outcome")
        if event == "broadcast_delivery" and outcome == "unavailable":
            metrics["recipient_unavailable"] += 1
        elif event == "bot_runtime" and outcome == "failure":
            metrics["bot_runtime_failures"] += 1
        elif event == "bot_dependency" and outcome == "failure":
            metrics["bot_dependency_failures"] += 1
        elif event in {
            "bot_update",
            "telegram_update_dispatch",
            "telegram_answer",
        } and outcome == "failure":
            metrics["bot_update_failures"] += 1
        elif event in {
            "bot_shutdown",
            "scheduler",
            "scheduler_claim",
            "scheduler_task",
            "mentorship_worker",
            "asyncio_runtime",
            "runtime_exception_log",
            "broadcast_state",
        } and outcome in {
            "failure",
            "unhandled_failure",
            "partial_failure",
            "mark_failed_error",
        }:
            metrics["worker_failures"] += 1
        elif event in {
            "scheduler_job",
            "mentorship_delivery",
            "broadcast_delivery",
            "broadcast",
            "telegram_delivery",
            "legacy_broadcast",
        } and outcome in {"failed", "completed_with_errors"}:
            metrics["terminal_deliveries"] += 1
        elif event == "scheduler_capacity" and outcome == "saturated":
            metrics["scheduler_saturation"] += 1

        if event == "telegram_poll":
            values = numeric_values(fields.get("failure_count"))
            if outcome == "recovered":
                polling_failure_count = 0
            elif outcome == "retry" and values:
                polling_failure_count = max(polling_failure_count, int(values[0]))
    metrics["polling_failure_count"] = polling_failure_count
    return metrics


def _recently_started(actual, targets, now):
    for _role, name in targets:
        started_at = actual.get(name, {}).get("State", {}).get("StartedAt", "")
        try:
            started = datetime.fromisoformat(started_at.replace("Z", "+00:00"))
        except (AttributeError, ValueError):
            continue
        age = now - started.timestamp()
        if 0 <= age <= OBSERVABILITY_STARTUP_GRACE_SECONDS:
            return True
    return False


def community_runtime_probe(actual, now=None):
    """Inspect recent structured logs without returning any original log line."""
    now = time.time() if now is None else now
    logs = {"api": [], "bot": []}
    targets = []
    for role, names in COMMUNITY_CONTAINERS.items():
        for name in names:
            state = actual.get(name, {}).get("State", {})
            if state.get("Running"):
                targets.append((role, name))
    if not targets:
        return result(
            False,
            "No running Community containers available for runtime log probe",
            window_seconds=OBSERVABILITY_WINDOW_SECONDS,
        )
    try:
        with ThreadPoolExecutor(max_workers=len(targets)) as pool:
            futures = {
                (role, name): pool.submit(
                    run_combined,
                    [
                        "docker",
                        "logs",
                        "--timestamps",
                        "--since",
                        f"{OBSERVABILITY_WINDOW_SECONDS}s",
                        "--tail",
                        "20000",
                        name,
                    ],
                    10,
                )
                for role, name in targets
            }
            for (role, _name), future in futures.items():
                logs[role].append(future.result())
    except Exception as error:
        return result(
            False,
            "Structured runtime log probe failed: " + type(error).__name__,
            window_seconds=OBSERVABILITY_WINDOW_SECONDS,
        )

    metrics = _count_runtime_signals("\n".join(logs["api"]), "\n".join(logs["bot"]))
    startup_grace = (
        metrics["structured_log_lines"] == 0
        and _recently_started(actual, targets, now)
    )
    critical_keys = (
        "api_exceptions",
        "bot_runtime_failures",
        "bot_dependency_failures",
        "bot_update_failures",
        "worker_failures",
        "terminal_deliveries",
    )
    healthy = (
        (metrics["structured_log_lines"] > 0 or startup_grace)
        and all(metrics[key] == 0 for key in critical_keys)
        and metrics["boot_unhealthy_attempts"] < BOOT_FAILURE_THRESHOLD
        and metrics["rate_limit_failure_minutes"] < FALLBACK_FAILURE_MINUTES_THRESHOLD
        and metrics["boot_aggregate_failure_minutes"] < FALLBACK_FAILURE_MINUTES_THRESHOLD
        and metrics["readiness_failure_minutes"] < READINESS_FAILURE_MINUTES_THRESHOLD
        and metrics["polling_failure_count"] < TELEGRAM_POLL_FAILURE_THRESHOLD
    )
    check = result(
        healthy,
        (
            "Structured runtime log startup grace"
            if startup_grace
            else (
                ("Transient readiness errors; runtime available"
                 if metrics["readiness_errors"] else "No critical structured runtime signals")
                if healthy
                else "Critical structured runtime signals detected"
            )
        ),
        window_seconds=OBSERVABILITY_WINDOW_SECONDS,
        startup_grace=startup_grace,
        observed_containers=len(targets),
        **metrics,
    )
    if healthy and metrics["readiness_errors"]:
        check["severity"] = "warning"
    return check


def _read_tail(path, maximum_bytes=OBSERVABILITY_LOG_TAIL_BYTES):
    with path.open("rb") as source:
        size = source.seek(0, os.SEEK_END)
        start = max(0, size - maximum_bytes)
        source.seek(start)
        data = source.read()
    if start:
        _, separator, data = data.partition(b"\n")
        if not separator:
            data = b""
    return data.decode("utf-8", errors="replace"), bool(start)


def _nginx_timing_metrics(lines, now, window_seconds=OBSERVABILITY_WINDOW_SECONDS):
    metrics = {
        "requests": 0,
        "http_5xx": 0,
        "upstream_failures": 0,
        "recovered_upstream_failures": 0,
        "unrecovered_upstream_failures": 0,
        "slow_requests": 0,
        "slow_upstream": 0,
        "asset_404": 0,
        "unsafe_target_fields": 0,
        "safe_format_requests": 0,
        "latest_format_safe": 0,
    }
    latest_created = float("-inf")
    for line in lines.splitlines():
        timestamp = line.partition(" ")[0]
        try:
            created = datetime.fromisoformat(timestamp).timestamp()
        except ValueError:
            continue
        age = now - created
        if age < 0 or age > window_seconds:
            continue
        fields = structured_fields(line)
        status_values = numeric_values(fields.get("status"))
        if not status_values:
            continue
        status = int(status_values[0])
        metrics["requests"] += 1
        if status >= 500:
            metrics["http_5xx"] += 1
        upstream_statuses = numeric_values(fields.get("upstream_status"))
        if any(status >= 500 for status in upstream_statuses):
            metrics["upstream_failures"] += 1
            # A successful retry is degraded redundancy, not a failed request.
            # Keep the original counter for diagnosis; a final error (including
            # an error page returned as 200) still counts as unrecovered.
            recovered = (
                200 <= status < 400
                and 200 <= upstream_statuses[-1] < 400
            )
            key = ("recovered_upstream_failures" if recovered
                   else "unrecovered_upstream_failures")
            metrics[key] += 1
        request_times = numeric_values(fields.get("rt"))
        if request_times and max(request_times) >= NGINX_SLOW_UPSTREAM_SECONDS:
            metrics["slow_requests"] += 1
        upstream_times = numeric_values(fields.get("uht"))
        if upstream_times and max(upstream_times) >= NGINX_SLOW_UPSTREAM_SECONDS:
            metrics["slow_upstream"] += 1
        if status == 404 and fields.get("route_class", "").startswith("app_asset_"):
            metrics["asset_404"] += 1
        # Never copy these values into the report. Their presence only proves
        # that an obsolete, privacy-unsafe Nginx log format is still active.
        if "uri" in fields or "request_uri" in fields:
            metrics["unsafe_target_fields"] += 1
            format_safe = False
        else:
            format_safe = "route_class" in fields
            if format_safe:
                metrics["safe_format_requests"] += 1
        if created > latest_created:
            latest_created = created
            metrics["latest_format_safe"] = int(format_safe)
        elif created == latest_created and format_safe:
            metrics["latest_format_safe"] = 1
    return metrics


def community_nginx_probe(now, paths=COMMUNITY_NGINX_LOGS):
    """Aggregate the safe timing log into bounded counters for local alerting."""
    chunks = []
    truncated = False
    try:
        for index, path in enumerate(paths):
            if not path.exists():
                continue
            if index and now - path.stat().st_mtime > OBSERVABILITY_WINDOW_SECONDS:
                continue
            chunk, was_truncated = _read_tail(path)
            chunks.append(chunk)
            truncated = truncated or was_truncated
    except Exception as error:
        return result(
            False,
            "Community Nginx timing-log probe failed: " + type(error).__name__,
            window_seconds=OBSERVABILITY_WINDOW_SECONDS,
        )
    metrics = _nginx_timing_metrics("\n".join(chunks), now)
    startup_grace = False
    if metrics["requests"] == 0 and paths:
        active_path = paths[0]
        try:
            startup_grace = (
                active_path.exists()
                and 0 <= now - active_path.stat().st_mtime
                <= OBSERVABILITY_STARTUP_GRACE_SECONDS
            )
        except OSError:
            startup_grace = False
    healthy = startup_grace or (
        metrics["requests"] > 0
        and metrics["http_5xx"] < NGINX_SERIES_THRESHOLD
        and metrics["unrecovered_upstream_failures"] < NGINX_SERIES_THRESHOLD
        and metrics["asset_404"] < NGINX_SERIES_THRESHOLD
        and metrics["latest_format_safe"] == 1
    )
    slow = metrics["slow_upstream"] >= NGINX_SLOW_SERIES_THRESHOLD
    recovered_failures = metrics["recovered_upstream_failures"] >= NGINX_SERIES_THRESHOLD
    check = result(
        healthy,
        (
            "Community HTTP log startup grace"
            if startup_grace
            else (
                ("Community HTTP available; upstream retries recovered"
                 if recovered_failures else
                 "Community HTTP available; elevated response latency"
                 if slow else "Community HTTP signals are within thresholds")
                if healthy
                else "Community HTTP signal threshold or log-safety check failed"
            )
        ),
        window_seconds=OBSERVABILITY_WINDOW_SECONDS,
        startup_grace=startup_grace,
        tail_truncated=truncated,
        **metrics,
    )
    if healthy and (slow or recovered_failures):
        check["severity"] = "warning"
    return check


def inventory_probe(daemon):
    prefix = daemon.get("prefix", [])
    ids = run(prefix + ["docker", "ps", "-aq"]).split()
    containers = json.loads(run(prefix + ["docker", "inspect", *ids])) if ids else []
    by_name = {c["Name"].lstrip("/"): c for c in containers}
    return by_name


def container_issues(expected, actual, ignored):
    problems = []
    for name in expected:
        container = actual.get(name)
        if container is None:
            problems.append(name + ": missing")
            continue
        state = container["State"]
        if not state.get("Running") or state.get("Restarting"):
            problems.append(name + ": " + state["Status"])
        elif state.get("Health", {}).get("Status") == "unhealthy":
            problems.append(name + ": unhealthy")
        elif state.get("OOMKilled"):
            problems.append(name + ": OOM")
    # Intentional migration jobs and reviewed legacy containers have explicit
    # exclusions. Unexpected stopped/unhealthy containers remain visible.
    for name in set(actual) - set(expected) - set(ignored):
        labels = actual[name].get("Config", {}).get("Labels") or {}
        if not name.startswith(("itam-infra-test-", "runner-")) and not labels.get("itam.temporary"):
            problems.append(name + ": absent from reviewed inventory")
    return problems


def welcome_api_issues(daemon, actual):
    """Check the bots' real TLS route without tokens, messages or redirects."""
    probe = (
        "import http.client; "
        "c=http.client.HTTPSConnection('api.telegram.org',timeout=8); "
        "c.request('HEAD','/'); r=c.getresponse(); "
        "status=r.status; c.close(); "
        "raise SystemExit(0 if 200<=status<400 else 1)"
    )
    problems = []
    for name in WELCOME_BOTS:
        state = actual.get(name, {}).get("State", {})
        if not state.get("Running") or state.get("Restarting"):
            continue  # The container inventory already reports this failure.
        try:
            run(daemon.get("prefix", []) + ["docker", "exec", name, "python", "-c", probe], timeout=10)
        except Exception:
            problems.append(name + ": Telegram HTTPS unavailable")
    return problems


def sustained_welcome_api_issues(current, previous_counts, threshold=WELCOME_API_FAILURE_THRESHOLD):
    failing_names = {problem.partition(":")[0] for problem in current}
    counts = {
        name: int(previous_counts.get(name, 0)) + 1 if name in failing_names else 0
        for name in WELCOME_BOTS
    }
    sustained = [
        problem
        for problem in current
        if counts.get(problem.partition(":")[0], 0) >= threshold
    ]
    return sustained, counts


def community_mini_app_asset_issues(url=COMMUNITY_MINI_APP_URL):
    """Check that the public HTML and every entry asset can be loaded."""
    try:
        request = Request(url, headers={"User-Agent": "itam-health/1.0"})
        with urlopen(request, timeout=10) as response:
            if response.headers.get_content_type() != "text/html":
                raise RuntimeError("unexpected HTML content type")
            body = response.read().decode("utf-8")
        parser = _MiniAppAssetParser()
        parser.feed(body)
        asset_urls = sorted(set(urljoin(url, reference) for reference in parser.references))
        if not asset_urls:
            raise RuntimeError("no entry assets")
        page_origin = urlsplit(url)
        for asset_url in asset_urls:
            asset_origin = urlsplit(asset_url)
            if (asset_origin.scheme, asset_origin.netloc) != (page_origin.scheme, page_origin.netloc):
                raise RuntimeError("cross-origin entry asset")
            head = Request(asset_url, method="HEAD", headers={"User-Agent": "itam-health/1.0"})
            with urlopen(head, timeout=10) as response:
                content_type = response.headers.get_content_type()
            if asset_origin.path.endswith(".js") and content_type not in {"application/javascript", "text/javascript"}:
                raise RuntimeError("unexpected JavaScript content type")
            if asset_origin.path.endswith(".css") and content_type != "text/css":
                raise RuntimeError("unexpected CSS content type")
        return []
    except Exception as error:
        return ["public Mini App entry assets unavailable: " + type(error).__name__]


def pg_metrics(container, query):
    output = run([
        "docker", "exec", "-e", "PGOPTIONS=-c statement_timeout=8000 -c default_transaction_read_only=on",
        container, "sh", "-c",
        'exec psql -X -U "$POSTGRES_USER" -d "$POSTGRES_DB" -At -v ON_ERROR_STOP=1 -c "$1"',
        "sh", query,
    ])
    return json.loads(output)


COMMUNITY_SQL = """
SELECT json_build_object(
 'pending_jobs', (SELECT count(*) FROM scheduled_jobs WHERE status='pending' AND run_at<=now()),
 'oldest_due_seconds', (SELECT COALESCE(EXTRACT(epoch FROM now()-min(run_at)),0) FROM scheduled_jobs WHERE status='pending' AND run_at<=now()),
 'stuck_jobs', (SELECT count(*) FROM scheduled_jobs WHERE status='running' AND locked_at<now()-interval '10 minutes'),
 'failed_jobs_24h', (SELECT count(*) FROM scheduled_jobs WHERE status='failed' AND updated_at>now()-interval '24 hours'),
 'late_broadcasts', (SELECT count(*) FROM broadcasts WHERE status='queued' AND scheduled_at<now()-interval '5 minutes'),
 'broadcast_errors_24h', (SELECT count(*) FROM broadcasts b
     WHERE b.updated_at>now()-interval '24 hours'
       AND (b.status='failed' OR (b.status='completed_with_errors'
         AND (b.failed_count=0 OR b.failed_count>(
           SELECT count(*) FROM broadcast_deliveries d
           WHERE d.broadcast_id=b.id AND d.status='failed'
             AND (d.last_error='TelegramForbiddenError'
                  OR d.last_error LIKE 'terminal:recipient_unavailable:%')))))),
 'recipient_unavailable_24h', (SELECT count(*) FROM broadcast_deliveries d
     JOIN broadcasts b ON b.id=d.broadcast_id
     WHERE b.updated_at>now()-interval '24 hours' AND d.status='failed'
       AND (d.last_error='TelegramForbiddenError'
            OR d.last_error LIKE 'terminal:recipient_unavailable:%')),
 'mentorship_late', (SELECT count(*) FROM mentorship_notification_outbox WHERE (status='pending' AND available_at<now()-interval '5 minutes') OR (status='processing' AND locked_at<now()-interval '10 minutes')),
 'mentorship_failed_24h', (SELECT count(*) FROM mentorship_notification_outbox WHERE status='failed' AND updated_at>now()-interval '24 hours')
);
"""


def _apply_community_alert_ownership(checks, mini_app_problems, dedicated_alerts):
    """Use dedicated monitors when verified; preserve the legacy alert route."""
    system_check = checks.get("containers_system")
    if system_check is None:
        return
    inherited = list(mini_app_problems)
    if not dedicated_alerts:
        inherited.extend(
            key + " failed"
            for key in ("community_runtime", "community_http")
            if not checks[key]["ok"]
        )
    if inherited:
        system_check["ok"] = False
        system_check["message"] = "; ".join(
            part for part in (system_check["message"], *inherited) if part
        )


def community_worker_probe(command):
    """Keep container startup delay separate from a stale worker heartbeat."""
    started = time.monotonic()
    try:
        run(["docker", "exec", *command], timeout=20)
        return result(True, "Recent successful worker heartbeat",
                      probe_duration_ms=round((time.monotonic() - started) * 1000))
    except subprocess.TimeoutExpired:
        return result(False, "Worker heartbeat check timed out; worker state was not verified",
                      probe_error="deadline_exceeded", probe_timeout_seconds=20)
    except Exception as error:
        return result(False, "Worker heartbeat missing, stale or process unavailable",
                      probe_error=type(error).__name__)


def info_asset_probe():
    """Check real CMS entry assets within a collector-wide time budget."""
    try:
        report = json.loads(run([
            "python3", str(INFO_ASSET_VERIFIER), "--json", "--timeout", "3",
            "--workers", "6", "--require-versioned-assets",
            "--static-root", "/var/lib/itam-static/info",
        ], timeout=25))
        return result(
            report.get("ok") is True,
            "CMS HTML, versioned scripts, styles and anonymous access verified"
            if report.get("ok") is True else "CMS frontend verification failed",
            assets=len(report.get("assets", [])),
            pages=len(report.get("pages", [])),
            errors=len(report.get("errors", [])),
        )
    except subprocess.TimeoutExpired:
        return result(False, "CMS frontend verification timed out", probe_error="deadline_exceeded")
    except Exception as error:
        return result(False, "CMS frontend unavailable or asset verification failed", probe_error=type(error).__name__)


def apply_info_asset_alert(checks):
    """Keep the existing infrastructure monitor responsible for CMS failures."""
    if not checks["info_assets"]["ok"] and "containers_system" in checks:
        check = checks["containers_system"]
        check["ok"] = False
        check["message"] += "; CMS frontend assets failed"


def apply_tls_certificate_alert(checks):
    """Route TLS certificate expiry/probe failures through containers_system."""
    tls_check = checks.get("tls_certificate")
    if tls_check is not None and not tls_check["ok"] and "containers_system" in checks:
        check = checks["containers_system"]
        check["ok"] = False
        check["message"] = "; ".join(
            part for part in (check["message"], tls_check["message"]) if part
        )


def tls_certificate_probe(
    hostname: str = "itatmisis.ru",
    port: int = 443,
    warn_days: int = 14,
    timeout: int = 8,
    now: float | int | datetime | None = None,
    _fetch_not_after=None,
) -> dict:
    """Check peer TLS certificate expiry so renewals fail loudly before outage."""
    if now is None:
        now_ts = datetime.now(timezone.utc).timestamp()
    elif isinstance(now, datetime):
        if now.tzinfo is None:
            now_ts = now.replace(tzinfo=timezone.utc).timestamp()
        else:
            now_ts = now.timestamp()
    else:
        now_ts = float(now)

    try:
        if _fetch_not_after is not None:
            not_after_raw = _fetch_not_after(hostname, port, timeout)
        else:
            context = ssl.create_default_context()
            with socket.create_connection((hostname, port), timeout=timeout) as sock:
                with context.wrap_socket(sock, server_hostname=hostname) as tls_sock:
                    cert = tls_sock.getpeercert()
            not_after_raw = (cert or {}).get("notAfter")
            if not not_after_raw:
                raise ssl.SSLError("Missing notAfter in peer certificate")

        if isinstance(not_after_raw, str):
            not_after_ts = float(ssl.cert_time_to_seconds(not_after_raw))
        elif isinstance(not_after_raw, datetime):
            if not_after_raw.tzinfo is None:
                not_after_ts = not_after_raw.replace(tzinfo=timezone.utc).timestamp()
            else:
                not_after_ts = not_after_raw.timestamp()
        else:
            not_after_ts = float(not_after_raw)
    except (OSError, ssl.SSLError, ValueError) as exc:
        return result(False, f"TLS probe failed: {type(exc).__name__}", hostname=hostname)

    days_remaining = int((not_after_ts - now_ts) // 86400)
    not_after_iso = datetime.fromtimestamp(not_after_ts, tz=timezone.utc).isoformat()

    if days_remaining < 0:
        return result(
            False,
            "TLS certificate expired",
            hostname=hostname,
            days_remaining=days_remaining,
            not_after=not_after_iso,
        )
    if days_remaining < warn_days:
        return result(
            False,
            f"TLS certificate expires in {days_remaining}d (< {warn_days}d)",
            hostname=hostname,
            days_remaining=days_remaining,
            not_after=not_after_iso,
        )
    return result(
        True,
        "TLS certificate valid",
        hostname=hostname,
        days_remaining=days_remaining,
        not_after=not_after_iso,
    )


def collect(config, previous):
    now = time.time()
    checks = {}
    snapshots = {}
    welcome_api_failure_counts = {}
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = {key: pool.submit(inventory_probe, value) for key, value in config["daemons"].items()}
        for key, future in futures.items():
            try:
                snapshots[key] = future.result()
                problems = container_issues(config["daemons"][key]["expected"], snapshots[key], config["daemons"][key].get("ignored", {}))
                if key == "misis_bot":
                    sustained, welcome_api_failure_counts = sustained_welcome_api_issues(
                        welcome_api_issues(config["daemons"][key], snapshots[key]),
                        previous.get("welcome_api_failures", {}),
                    )
                    problems.extend(sustained)
                checks["containers_" + key] = result(not problems, "; ".join(problems) or "All expected containers are running", count=len(snapshots[key]))
            except Exception as error:
                checks["containers_" + key] = result(False, type(error).__name__)
    mini_app_problems = community_mini_app_asset_issues()
    checks["community_mini_app"] = result(
        not mini_app_problems,
        "; ".join(mini_app_problems) or "Public HTML and entry assets are available",
    )
    checks["community_runtime"] = community_runtime_probe(
        snapshots.get("system", {})
    )
    checks["community_http"] = community_nginx_probe(now)
    checks["tls_certificate"] = tls_certificate_probe(
        hostname=config.get("tls_hostname", "itatmisis.ru"),
        warn_days=int(config.get("tls_warn_days", 14)),
        now=now,
    )

    _apply_community_alert_ownership(
        checks, mini_app_problems, config.get("dedicated_community_alerts", False)
    )
    checks["info_assets"] = info_asset_probe()
    apply_info_asset_alert(checks)
    apply_tls_certificate_alert(checks)
    current = {}
    restarts = []
    events = [e for e in previous.get("events", []) if e["at"] > now - 900]
    for key, items in snapshots.items():
        for name in config["daemons"][key]["expected"]:
            if name not in items:
                continue
            c = items[name]
            current[c["Id"]] = c["RestartCount"]
            delta = c["RestartCount"] - previous.get("containers", {}).get(c["Id"], c["RestartCount"])
            if delta > 0:
                events.append({"at": now, "name": key + "/" + name, "delta": delta})
    totals = {}
    for event in events:
        totals[event["name"]] = totals.get(event["name"], 0) + event["delta"]
    restarts = [name for name, count in totals.items() if count >= 3]
    checks["restarts"] = result(not restarts, ", ".join(restarts) or "No restart storm", restarts_15m=totals)

    worker_commands = {
        "teamfinder_prod": ["teamfinder-prod-scheduler-1", "python", "-m", "jobs.healthcheck"],
        "teamfinder_dev": ["teamfinder-dev-scheduler-1", "python", "-m", "jobs.healthcheck"],
        "community_worker": ["itam-prod-bot-bot-1", "python3", "src/utils/worker_heartbeat.py"],
    }
    for key, command in worker_commands.items():
        if key == "community_worker":
            checks[key] = community_worker_probe(command)
            continue
        try:
            run(["docker", "exec", *command], timeout=8)
            checks[key] = result(True, "Recent successful worker heartbeat")
        except Exception:
            checks[key] = result(False, "Worker heartbeat missing, stale or process unavailable")
    try:
        metrics = pg_metrics("itam-prod-bot-postgres-1", COMMUNITY_SQL)
        delivery_keys = ("broadcast_errors_24h", "mentorship_failed_24h")
        healthy = metrics["oldest_due_seconds"] < 300 and all(metrics[k] == 0 for k in metrics if k not in ("pending_jobs", "oldest_due_seconds", "recipient_unavailable_24h", *delivery_keys))
        checks["community_queue"] = result(healthy, "Queue latency and failure counts", **metrics)
        checks["delivery_errors"] = {
            **result(all(metrics[k] == 0 for k in delivery_keys), "Actionable delivery failures; unavailable recipients are retained separately without automatic resend", **{k: metrics[k] for k in (*delivery_keys, "recipient_unavailable_24h")}),
            "severity": "warning",
        }
    except Exception as error:
        checks["community_queue"] = result(False, "Queue probe failed: " + type(error).__name__)

    backup_root = Path(config.get("backup_root", "/var/backups/server-apps"))
    try:
        backups = sorted(p for p in backup_root.glob("20??-??-??T??????Z") if p.is_dir())
        latest = backups[-1]
        created = datetime.strptime(latest.name, "%Y-%m-%dT%H%M%SZ").replace(tzinfo=timezone.utc).timestamp()
        age = now - created
        files = list(latest.glob("postgres/*.gz"))
        local_ok = 0 <= age <= 26 * 3600 and len(files) >= 5 and all(p.stat().st_size > 100 for p in files) and (latest / "SHA256SUMS").is_file()
        checks["backup_local"] = result(local_ok, "Age of original database backup", data_age_seconds=int(age), databases=len(files))
        uploaded = [p for p in backups if (p / ".yc-database-uploaded.json").is_file()]
        remote_latest = uploaded[-1]
        remote_created = datetime.strptime(remote_latest.name, "%Y-%m-%dT%H%M%SZ").replace(tzinfo=timezone.utc).timestamp()
        receipt = json.loads((remote_latest / ".yc-database-uploaded.json").read_text())
        upload_time = datetime.fromisoformat(receipt["uploaded_at"].replace("Z", "+00:00")).timestamp()
        remote_age = now - remote_created
        pending_too_long = remote_latest != latest and age > 7200
        checks["backup_offsite"] = result(0 <= remote_age <= 27 * 3600 and not pending_too_long, "Local receipt of offsite upload; not a restore verification", data_age_seconds=int(remote_age), upload_delay_seconds=int(upload_time-remote_created))
    except Exception as error:
        checks.setdefault("backup_local", result(False, "Backup probe failed: " + type(error).__name__))
        checks["backup_offsite"] = result(False, "Missing or invalid offsite receipt")
    disk = shutil.disk_usage("/")
    disk_percent = 100 * disk.used / disk.total
    stat = os.statvfs("/")
    inode_percent = 100 * (1 - stat.f_favail / stat.f_files)
    memory = {line.split(":")[0]: int(line.split()[1]) for line in Path("/proc/meminfo").read_text().splitlines()}
    available_percent = 100 * memory["MemAvailable"] / memory["MemTotal"]
    checks["resources"] = result(disk_percent < 85 and inode_percent < 85 and available_percent > 5, "Disk, inodes and available RAM", disk_percent=round(disk_percent, 1), inode_percent=round(inode_percent, 1), memory_available_percent=round(available_percent, 1))
    return {"generated_at": now, "checks": checks, "reviewed_exclusions": {k: v.get("ignored", {}) for k, v in config["daemons"].items()}}, {"containers": current, "events": events, "welcome_api_failures": welcome_api_failure_counts}


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        try:
            report = json.loads(REPORT.read_text())
            fresh = 0 <= time.time() - report["generated_at"] < 180
            if self.path.startswith("/health/"):
                key = self.path.removeprefix("/health/")
                check = report["checks"].get(key)
                if check is None:
                    self.send_error(404)
                    return
                payload = {**check, "collector_fresh": fresh}
                code = 200 if fresh and check["ok"] else 503
            elif self.path in ("/", "/status.json"):
                payload = report
                code = 200 if fresh else 503
            else:
                self.send_error(404)
                return
        except (OSError, ValueError, KeyError):
            code, payload = 503, {"ok": False, "message": "Collector unavailable"}
        data = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--serve", action="store_true")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.serve:
        http.server.ThreadingHTTPServer(("127.0.0.1", 18181), Handler).serve_forever()
        return
    STATE.parent.mkdir(parents=True, exist_ok=True)
    # A manual/reboot check may overlap the timer. Serialize snapshot/state
    # writes so restart deltas and atomic temporary files cannot race.
    with (STATE.parent / "collector.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        previous = json.loads(STATE.read_text()) if STATE.exists() else {}
        report, state = collect(json.loads(CONFIG.read_text()), previous)
        atomic_json(REPORT, report)
        atomic_json(STATE, state)
    for key, check in report["checks"].items():
        print(("OK " if check["ok"] else "FAIL ") + key + ": " + check["message"])
    if args.check:
        raise SystemExit(0 if all(c["ok"] or c.get("severity") == "warning" for c in report["checks"].values()) else 1)


if __name__ == "__main__":
    main()
