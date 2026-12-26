#!/usr/bin/env python3
"""Bounded, privacy-safe post-deploy concurrency smoke for the Mini App.

The smoke deliberately does not call Telegram or `/auth/telegram`: generating
valid initData would require the bot secret and would create production users
and sessions. Instead it exercises the public shell, local boot scripts,
anonymous boot telemetry, Redis-backed rate limiting and a read-only public API
that performs PostgreSQL queries.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import re
import sys
import time
import uuid
from collections import Counter
from dataclasses import dataclass
from html.parser import HTMLParser
from ipaddress import ip_address
from urllib.parse import urljoin, urlsplit, urlunsplit

import aiohttp


MAX_LAUNCHES = 64
MAX_CONCURRENCY = 64
MAX_RESPONSE_BYTES = 16 * 1024 * 1024
REQUEST_ID = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")


class SmokeFailure(RuntimeError):
    pass


class AssetParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.references: list[str] = []

    def handle_starttag(
        self,
        tag: str,
        attrs: list[tuple[str, str | None]],
    ) -> None:
        values = dict(attrs)
        if tag == "script" and values.get("src"):
            self.references.append(str(values["src"]))
        if tag == "link" and values.get("href"):
            rel = (values.get("rel") or "").lower().split()
            if "stylesheet" in rel:
                self.references.append(str(values["href"]))


@dataclass(frozen=True)
class SmokeConfig:
    base_url: str
    launches: int
    concurrency: int
    timeout_seconds: float
    p95_limit_ms: float
    max_limit_ms: float


@dataclass(frozen=True)
class LaunchResult:
    index: int
    duration_ms: float
    error: str | None = None


@dataclass(frozen=True)
class HttpResult:
    status: int
    headers: dict[str, str]
    body: bytes
    duration_ms: float


def normalize_base_url(raw_url: str, *, allow_http: bool = False) -> str:
    parsed = urlsplit(raw_url.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("base URL must be an absolute HTTP(S) URL")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("base URL must not contain credentials, query or fragment")
    if parsed.scheme == "http" and not allow_http:
        try:
            loopback = ip_address(parsed.hostname).is_loopback
        except ValueError:
            loopback = parsed.hostname == "localhost"
        if not loopback:
            raise ValueError("plain HTTP is allowed only for loopback targets")
    path = parsed.path.rstrip("/")
    if path.endswith("/app"):
        path = path[:-4]
    return urlunsplit((parsed.scheme, parsed.netloc, path, "", "")).rstrip("/")


def percentile(values: list[float], quantile: float) -> float:
    if not values:
        return math.inf
    ordered = sorted(values)
    rank = max(0, math.ceil(quantile * len(ordered)) - 1)
    return ordered[rank]


def local_asset_urls(html: str, app_url: str) -> list[str]:
    parser = AssetParser()
    parser.feed(html)
    app_parts = urlsplit(app_url)
    app_path = app_parts.path if app_parts.path.endswith("/") else f"{app_parts.path}/"
    result: list[str] = []
    for reference in parser.references:
        candidate = urljoin(app_url, reference)
        parsed = urlsplit(candidate)
        if (
            parsed.scheme != app_parts.scheme
            or parsed.netloc != app_parts.netloc
            or not parsed.path.startswith(app_path)
        ):
            continue
        clean = urlunsplit((parsed.scheme, parsed.netloc, parsed.path, "", ""))
        if clean not in result:
            result.append(clean)
    return result


def validate_config(config: SmokeConfig) -> None:
    if not 1 <= config.launches <= MAX_LAUNCHES:
        raise ValueError(f"launches must be between 1 and {MAX_LAUNCHES}")
    if not 1 <= config.concurrency <= min(config.launches, MAX_CONCURRENCY):
        raise ValueError("concurrency must be positive and no greater than launches")
    if not 1 <= config.timeout_seconds <= 30:
        raise ValueError("timeout must be between 1 and 30 seconds")
    if config.p95_limit_ms <= 0 or config.max_limit_ms < config.p95_limit_ms:
        raise ValueError("latency limits must be positive and max must be >= p95")


async def request(
    session: aiohttp.ClientSession,
    method: str,
    url: str,
    *,
    client_request_id: str,
    expected_status: int,
    json_payload: dict[str, object] | None = None,
    max_bytes: int = MAX_RESPONSE_BYTES,
) -> HttpResult:
    started_at = time.monotonic()
    headers = {
        "Accept": "application/json, text/html, application/javascript, text/css",
        "User-Agent": "itam-postdeploy-smoke/1.0",
        "X-Client-Request-ID": client_request_id,
    }
    async with session.request(
        method,
        url,
        headers=headers,
        json=json_payload,
        allow_redirects=False,
    ) as response:
        content_length = response.headers.get("Content-Length")
        if content_length:
            try:
                declared_length = int(content_length)
            except ValueError as error:
                raise SmokeFailure("invalid_content_length") from error
            if declared_length > max_bytes:
                raise SmokeFailure("response_too_large")
        body = await response.content.read(max_bytes + 1)
        if len(body) > max_bytes:
            raise SmokeFailure("response_too_large")
        duration_ms = (time.monotonic() - started_at) * 1000
        if response.status != expected_status:
            raise SmokeFailure(f"unexpected_status_{response.status}")
        return HttpResult(
            status=response.status,
            headers={key.lower(): value for key, value in response.headers.items()},
            body=body,
            duration_ms=duration_ms,
        )


def assert_request_id(result: HttpResult) -> None:
    request_id = result.headers.get("x-request-id", "")
    if not REQUEST_ID.fullmatch(request_id):
        raise SmokeFailure("missing_or_invalid_request_id")


async def check_health(
    session: aiohttp.ClientSession,
    base_url: str,
    phase: str,
) -> None:
    for name in ("live", "ready"):
        result = await request(
            session,
            "GET",
            f"{base_url}/health/{name}",
            client_request_id=f"smoke-{phase}-{name}",
            expected_status=200,
            max_bytes=16_384,
        )
        assert_request_id(result)
        try:
            payload = json.loads(result.body)
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise SmokeFailure(f"invalid_{name}_json") from error
        if payload.get("status") != "ok":
            raise SmokeFailure(f"unhealthy_{name}")


async def preflight(
    session: aiohttp.ClientSession,
    base_url: str,
) -> tuple[str, list[str]]:
    await check_health(session, base_url, "before")
    app_url = f"{base_url}/app/"
    shell = await request(
        session,
        "GET",
        app_url,
        client_request_id="smoke-preflight-shell",
        expected_status=200,
        max_bytes=2 * 1024 * 1024,
    )
    assert_request_id(shell)
    content_type = shell.headers.get("content-type", "").split(";", 1)[0]
    if content_type != "text/html":
        raise SmokeFailure("shell_content_type")
    try:
        html = shell.body.decode("utf-8")
    except UnicodeDecodeError as error:
        raise SmokeFailure("shell_encoding") from error
    assets = local_asset_urls(html, app_url)
    required_names = {"boot-recovery.js", "telegram-bootstrap.js", "telegram-web-app.js"}
    present_names = {urlsplit(asset).path.rsplit("/", 1)[-1] for asset in assets}
    if not required_names.issubset(present_names):
        raise SmokeFailure("boot_scripts_missing")
    if not any(asset.endswith(".js") and "assets/" in asset for asset in assets):
        raise SmokeFailure("module_asset_missing")
    for asset in assets:
        result = await request(
            session,
            "GET",
            asset,
            client_request_id="smoke-preflight-asset",
            expected_status=200,
        )
        content_type = result.headers.get("content-type", "").split(";", 1)[0]
        if asset.endswith(".js") and content_type not in {
            "application/javascript",
            "text/javascript",
        }:
            raise SmokeFailure("javascript_content_type")
        if asset.endswith(".css") and content_type != "text/css":
            raise SmokeFailure("css_content_type")
    return app_url, assets


async def run_launch(
    session: aiohttp.ClientSession,
    config: SmokeConfig,
    app_url: str,
    boot_script_urls: tuple[str, str],
    index: int,
    start: asyncio.Event,
    semaphore: asyncio.Semaphore,
) -> LaunchResult:
    await start.wait()
    async with semaphore:
        started_at = time.monotonic()
        client_request_id = f"smoke-{uuid.uuid4()}"
        try:
            shell = await request(
                session,
                "GET",
                app_url,
                client_request_id=client_request_id,
                expected_status=200,
                max_bytes=2 * 1024 * 1024,
            )
            assert_request_id(shell)
            boot_started = {
                "schema_version": 1,
                "event": "boot_started",
                "stage": "document",
                "outcome": "started",
                "elapsed_ms": 0,
                "client_request_id": client_request_id,
            }
            telemetry = await request(
                session,
                "POST",
                f"{config.base_url}/api/v1/telemetry/boot",
                client_request_id=client_request_id,
                expected_status=204,
                json_payload=boot_started,
                max_bytes=1024,
            )
            assert_request_id(telemetry)
            await asyncio.gather(
                *(
                    request(
                        session,
                        "GET",
                        script_url,
                        client_request_id=client_request_id,
                        expected_status=200,
                    )
                    for script_url in boot_script_urls
                )
            )
            showcase = await request(
                session,
                "GET",
                f"{config.base_url}/api/v1/public/showcase",
                client_request_id=client_request_id,
                expected_status=200,
                max_bytes=4 * 1024 * 1024,
            )
            assert_request_id(showcase)
            payload = json.loads(showcase.body)
            if not isinstance(payload, dict):
                raise SmokeFailure("showcase_shape")
            if not isinstance(payload.get("opportunities"), list) or not isinstance(
                payload.get("mentors"), list
            ):
                raise SmokeFailure("showcase_shape")
            elapsed_ms = min(
                120_000,
                max(0, round((time.monotonic() - started_at) * 1000)),
            )
            succeeded = {
                "schema_version": 1,
                "event": "boot_succeeded",
                "stage": "bootstrap",
                "outcome": "ok",
                "elapsed_ms": elapsed_ms,
                "client_request_id": client_request_id,
            }
            telemetry = await request(
                session,
                "POST",
                f"{config.base_url}/api/v1/telemetry/boot",
                client_request_id=client_request_id,
                expected_status=204,
                json_payload=succeeded,
                max_bytes=1024,
            )
            assert_request_id(telemetry)
            return LaunchResult(
                index=index,
                duration_ms=(time.monotonic() - started_at) * 1000,
            )
        except (
            aiohttp.ClientError,
            asyncio.TimeoutError,
            SmokeFailure,
            ValueError,
        ) as error:
            return LaunchResult(
                index=index,
                duration_ms=(time.monotonic() - started_at) * 1000,
                error=type(error).__name__
                if not isinstance(error, SmokeFailure)
                else str(error),
            )


def evaluate(results: list[LaunchResult], config: SmokeConfig) -> list[str]:
    issues: list[str] = []
    failures = [result for result in results if result.error]
    durations = [result.duration_ms for result in results]
    p95 = percentile(durations, 0.95)
    maximum = max(durations, default=math.inf)
    if failures:
        issues.append(f"failed_launches={len(failures)}")
    if p95 > config.p95_limit_ms:
        issues.append(f"p95_ms={p95:.1f}>{config.p95_limit_ms:.1f}")
    if maximum > config.max_limit_ms:
        issues.append(f"max_ms={maximum:.1f}>{config.max_limit_ms:.1f}")
    return issues


async def run(config: SmokeConfig) -> tuple[list[LaunchResult], list[str]]:
    validate_config(config)
    timeout = aiohttp.ClientTimeout(total=config.timeout_seconds)
    connector = aiohttp.TCPConnector(
        limit=config.concurrency,
        limit_per_host=config.concurrency,
        enable_cleanup_closed=True,
    )
    async with aiohttp.ClientSession(
        timeout=timeout,
        connector=connector,
        cookie_jar=aiohttp.DummyCookieJar(),
        trust_env=False,
    ) as session:
        app_url, assets = await preflight(session, config.base_url)
        asset_by_name = {
            urlsplit(asset).path.rsplit("/", 1)[-1]: asset for asset in assets
        }
        boot_scripts = (
            asset_by_name["boot-recovery.js"],
            asset_by_name["telegram-bootstrap.js"],
        )
        start = asyncio.Event()
        semaphore = asyncio.Semaphore(config.concurrency)
        tasks = [
            asyncio.create_task(
                run_launch(
                    session,
                    config,
                    app_url,
                    boot_scripts,
                    index,
                    start,
                    semaphore,
                )
            )
            for index in range(1, config.launches + 1)
        ]
        await asyncio.sleep(0)
        start.set()
        results = await asyncio.gather(*tasks)
        await check_health(session, config.base_url, "after")
    return results, evaluate(results, config)


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument("--base-url", required=True)
    result.add_argument("--launches", type=int, default=30)
    result.add_argument("--concurrency", type=int)
    result.add_argument("--timeout-seconds", type=float, default=10)
    result.add_argument("--p95-limit-ms", type=float, default=3000)
    result.add_argument("--max-limit-ms", type=float, default=10_000)
    result.add_argument("--allow-http", action="store_true")
    result.add_argument("--dry-run", action="store_true")
    return result


def main(argv: list[str] | None = None) -> int:
    arguments = parser().parse_args(argv)
    try:
        base_url = normalize_base_url(
            arguments.base_url,
            allow_http=arguments.allow_http,
        )
        launches = arguments.launches
        config = SmokeConfig(
            base_url=base_url,
            launches=launches,
            concurrency=arguments.concurrency or launches,
            timeout_seconds=arguments.timeout_seconds,
            p95_limit_ms=arguments.p95_limit_ms,
            max_limit_ms=arguments.max_limit_ms,
        )
        validate_config(config)
    except ValueError as error:
        print(f"configuration error: {error}", file=sys.stderr)
        return 2
    print(
        "postdeploy smoke plan: "
        f"base={config.base_url} launches={config.launches} "
        f"concurrency={config.concurrency} telemetry_events={config.launches * 2} "
        f"http_requests_approx={config.launches * 6} "
        "auth_requests=0 telegram_requests=0"
    )
    if arguments.dry_run:
        return 0
    try:
        results, issues = asyncio.run(run(config))
    except (
        aiohttp.ClientError,
        asyncio.TimeoutError,
        SmokeFailure,
        ValueError,
    ) as error:
        print(f"preflight/postflight failed: {type(error).__name__}", file=sys.stderr)
        return 1
    durations = [result.duration_ms for result in results]
    failures = Counter(result.error for result in results if result.error)
    print(
        "postdeploy smoke result: "
        f"completed={len(results)} failed={sum(failures.values())} "
        f"p50_ms={percentile(durations, 0.50):.1f} "
        f"p95_ms={percentile(durations, 0.95):.1f} "
        f"max_ms={max(durations, default=math.inf):.1f}"
    )
    if failures:
        print(
            "failure classes: "
            + ", ".join(f"{name}={count}" for name, count in sorted(failures.items()))
        )
    if issues:
        print("ROLLBACK CRITERIA MET: " + "; ".join(issues), file=sys.stderr)
        return 1
    print("PASS: bounded public boot smoke met all criteria")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
