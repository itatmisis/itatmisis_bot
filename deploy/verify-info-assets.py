#!/usr/bin/env python3
"""Read-only public Info/CMS release gate, suitable for periodic health checks.

The HTML, its real Next.js script/style references, anonymous API responses and
one intentionally missing static URL are checked without cookies or credentials.
Exit status is nonzero if a page could load while its frontend cannot start.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
import json
from pathlib import Path
import re
from typing import Callable, NamedTuple
from urllib.error import HTTPError
from urllib.parse import parse_qs, unquote, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


DEFAULT_URL = "https://info.itatmisis.ru"
MISSING_ASSET_PATH = "/_next/static/__itam_healthcheck_missing__.js"
MAX_RESPONSE_BYTES = 16 * 1024 * 1024
MAX_ASSETS = 512
JAVASCRIPT_TYPES = {
    "application/javascript", "text/javascript",
    "application/ecmascript", "text/ecmascript",
}


class Response(NamedTuple):
    status: int
    headers: dict[str, str]
    body: bytes
    url: str


def origin(url: str) -> tuple[str, str, int]:
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError(f"Expected an HTTP(S) URL: {url}")
    if parsed.username or parsed.password:
        raise ValueError("Health check URLs must not contain credentials")
    return parsed.scheme, parsed.hostname.lower(), parsed.port or (443 if parsed.scheme == "https" else 80)


class _SameOriginRedirects(HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        if origin(request.full_url) != origin(new_url):
            raise ValueError(f"Refusing cross-origin redirect from {request.full_url} to {new_url}")
        return super().redirect_request(request, response, code, message, headers, new_url)


def fetch(url: str, *, timeout: float = 10) -> Response:
    """Fetch a bounded response; HTTP failures remain inspectable for the 404 probe."""
    request = Request(url, headers={
        "User-Agent": "itam-info-health/1.0",
        "Cache-Control": "no-cache",
        "Pragma": "no-cache",
    })
    # A fresh opener has no cookie jar and never forwards requests to another origin.
    opener = build_opener(_SameOriginRedirects())
    try:
        response = opener.open(request, timeout=timeout)
    except HTTPError as error:
        response = error
    with response:
        body = response.read(MAX_RESPONSE_BYTES + 1)
        if len(body) > MAX_RESPONSE_BYTES:
            raise ValueError(f"Response exceeds {MAX_RESPONSE_BYTES} bytes: {url}")
        return Response(
            response.code,
            {key.lower(): value for key, value in response.headers.items()},
            body,
            response.geturl(),
        )


def content_type(response: Response) -> str:
    return response.headers.get("content-type", "").split(";", 1)[0].strip().lower()


def is_html(body: bytes) -> bool:
    prefix = body[:4096].decode("utf-8-sig", errors="replace").lstrip()
    return bool(re.search(r"(?is)^(?:<!--.*?-->\s*)*(?:<!doctype\s+html\b|<html\b|<head\b|<body\b)", prefix))


class _References(HTMLParser):
    def __init__(self):
        super().__init__()
        self.references: list[str] = []

    def handle_starttag(self, tag, attrs):
        attribute = "src" if tag == "script" else "href" if tag == "link" else None
        if attribute:
            values = dict(attrs)
            if values.get(attribute):
                self.references.append(values[attribute])


def referenced_assets(html: str, page_url: str) -> list[str]:
    """Return same-origin Next.js JS/CSS URLs from actual script/link elements."""
    parser = _References()
    parser.feed(html)
    references = set()
    for reference in parser.references:
        candidate = urljoin(page_url, reference)
        # Do not fetch analytics, CDN scripts, data URLs or other external origins.
        try:
            if origin(candidate) != origin(page_url):
                continue
        except ValueError:
            continue
        parsed = urlsplit(candidate)
        path = unquote(parsed.path)
        if not path.startswith("/_next/static/") or not path.lower().endswith((".js", ".mjs", ".css")):
            continue
        if ".." in Path(path).parts or "\\" in path:
            raise ValueError(f"Unsafe static reference: {reference}")
        references.add(candidate.split("#", 1)[0])
    return sorted(references)


def negative_cache_error(response: Response) -> str | None:
    """404s must never inherit the immutable cache policy of successful assets."""
    cache = response.headers.get("cache-control", "").lower()
    if re.search(r"(?:^|,)\s*immutable\s*(?:,|$)", cache):
        return "missing static asset is cached as immutable"
    for directive in re.finditer(r'(?:^|,)\s*(?:s-maxage|max-age)\s*=\s*"?(\d+)', cache):
        if int(directive.group(1)) > 60:
            return "missing static asset has a cache lifetime longer than 60 seconds"
    expires = response.headers.get("expires")
    if expires and "no-store" not in cache and not re.search(r"(?:^|,)\s*(?:s-maxage|max-age)\s*=", cache):
        try:
            expiry = parsedate_to_datetime(expires)
            now = parsedate_to_datetime(response.headers["date"]) if response.headers.get("date") else datetime.now(timezone.utc)
            if (expiry - now).total_seconds() > 60:
                return "missing static asset has a long Expires lifetime"
        except (ValueError, TypeError, OverflowError):
            return "missing static asset has an invalid Expires header"
    return None


def verify(
    url: str = DEFAULT_URL,
    *,
    fetcher: Callable[[str], Response] | None = None,
    timeout: float = 10,
    workers: int = 4,
    pages: tuple[str, ...] = ("/admin", "/"),
    check_auth: bool = True,
    static_root: Path | None = None,
    require_deployment_id: str | None = None,
    require_versioned_assets: bool = False,
) -> dict:
    """Check a deployment and return a JSON-serializable report, without mutation."""
    origin(url)
    if not 0 < timeout <= 30 or not 1 <= workers <= 16:
        raise ValueError("timeout must be in (0, 30] and workers must be in [1, 16]")
    if not pages or len(pages) > 32:
        raise ValueError("Supply between 1 and 32 page paths")
    if require_deployment_id is not None and not require_deployment_id.strip():
        raise ValueError("Required deployment ID must not be empty")
    base = urljoin(url, "/")
    get = fetcher or (lambda target: fetch(target, timeout=timeout))
    errors: list[str] = []
    checks: list[str] = []
    page_results = []
    assets = set()

    def read(target: str) -> Response | None:
        try:
            response = get(target)
            if origin(response.url) != origin(base):
                raise ValueError("response redirected to another origin")
            return response
        except Exception as error:
            errors.append(f"{target}: {type(error).__name__}: {error}")
            return None

    for page in pages:
        target = urljoin(base, page)
        if origin(target) != origin(base):
            raise ValueError(f"Page URL is outside the checked origin: {page}")
        response = read(target)
        if response is None:
            continue
        if response.status != 200 or content_type(response) != "text/html" or not response.body.strip():
            errors.append(f"{target}: expected nonempty HTML with HTTP 200; got {response.status} {content_type(response)}")
            continue
        try:
            references = referenced_assets(response.body.decode("utf-8"), response.url)
        except (UnicodeError, ValueError) as error:
            errors.append(f"{target}: cannot parse frontend assets: {error}")
            continue
        if not any(urlsplit(asset).path.lower().endswith((".js", ".mjs")) for asset in references):
            errors.append(f"{target}: HTML references no same-origin Next.js scripts")
        assets.update(references)
        page_results.append({"url": target, "asset_count": len(references)})
    if len(assets) > MAX_ASSETS:
        errors.append(f"Frontend references more than {MAX_ASSETS} assets")
        assets = set()

    deployment_ids = set()
    for asset in sorted(assets):
        versions = parse_qs(urlsplit(asset).query, keep_blank_values=True).get("dpl", [])
        if len(versions) == 1 and versions[0].strip():
            deployment_ids.add(versions[0])
        if require_deployment_id is not None:
            if versions != [require_deployment_id]:
                errors.append(f"{asset}: expected exactly one dpl={require_deployment_id!r} deployment query parameter")
        elif require_versioned_assets and (len(versions) != 1 or not versions[0].strip()):
            errors.append(f"{asset}: expected one nonempty dpl deployment query parameter")
    if require_versioned_assets and len(deployment_ids) > 1:
        errors.append("Frontend asset deployment IDs are inconsistent: " + ", ".join(sorted(deployment_ids)))
    if require_deployment_id is not None or require_versioned_assets:
        checks.append("frontend deployment ID")

    def check_asset(target: str) -> list[str]:
        failures = []
        try:
            response = get(target)
            if origin(response.url) != origin(base):
                failures.append(f"{target}: response redirected to another origin")
            suffix = urlsplit(target).path.lower()
            expected = {"text/css"} if suffix.endswith(".css") else JAVASCRIPT_TYPES
            if response.status != 200:
                failures.append(f"{target}: asset returned HTTP {response.status}")
            elif content_type(response) not in expected:
                failures.append(f"{target}: wrong asset MIME type {content_type(response)!r}")
            if not response.body.strip():
                failures.append(f"{target}: asset body is empty")
            elif is_html(response.body):
                failures.append(f"{target}: asset returned an HTML fallback")
            if static_root is not None:
                relative = unquote(urlsplit(target).path).removeprefix("/_next/static/")
                asset_root = Path(static_root) / "assets"
                local = asset_root / relative
                if not local.resolve().is_relative_to(asset_root.resolve()) or not local.is_file() or local.stat().st_size == 0:
                    failures.append(f"{target}: asset missing or empty in static root")
        except Exception as error:
            failures.append(f"{target}: {type(error).__name__}: {error}")
        return failures

    with ThreadPoolExecutor(max_workers=workers) as executor:
        for failures in executor.map(check_asset, sorted(assets)):
            errors.extend(failures)
    checks.append("public frontend assets")

    missing_url = urljoin(base, MISSING_ASSET_PATH)
    missing = read(missing_url)
    if missing is not None:
        if missing.status != 404:
            errors.append(f"{missing_url}: expected HTTP 404, got {missing.status}")
        cache_error = negative_cache_error(missing)
        if cache_error:
            errors.append(f"{missing_url}: {cache_error}")
    checks.append("missing static asset cache policy")

    if check_auth:
        session_url = urljoin(base, "/api/admin/session")
        session = read(session_url)
        if session is not None:
            try:
                value = json.loads(session.body)
                if session.status != 200 or content_type(session) != "application/json" or not isinstance(value, dict) or value.get("authenticated") is not False:
                    raise ValueError("expected HTTP 200 JSON with authenticated=false")
            except (UnicodeError, ValueError) as error:
                errors.append(f"{session_url}: anonymous session check failed: {error}")
        sections_url = urljoin(base, "/api/admin/sections")
        sections = read(sections_url)
        if sections is not None and sections.status != 401:
            errors.append(f"{sections_url}: expected anonymous HTTP 401, got {sections.status}")
        checks.append("anonymous CMS access")

    return {
        "ok": not errors,
        "url": base,
        "pages": page_results,
        "assets": sorted(assets),
        "deployment_id": next(iter(deployment_ids)) if len(deployment_ids) == 1 else None,
        "checks": checks,
        "errors": errors,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default=DEFAULT_URL)
    parser.add_argument("--json", action="store_true", help="print a machine-readable report")
    parser.add_argument("--timeout", type=float, default=10, help="per-request timeout in seconds (maximum 30)")
    parser.add_argument("--workers", type=int, default=4, help="parallel asset requests (maximum 16)")
    parser.add_argument("--page", action="append", help="page path to check; defaults to /admin and /")
    parser.add_argument("--skip-auth", action="store_true", help="omit anonymous API checks for a frontend-only target")
    parser.add_argument("--static-root", type=Path, help="also check referenced files under ROOT/assets")
    parser.add_argument("--require-deployment-id", help="require every JS/CSS reference to carry dpl=RELEASE")
    parser.add_argument("--require-versioned-assets", action="store_true", help="require one nonempty, consistent dpl value across all JS/CSS references")
    args = parser.parse_args()
    try:
        report = verify(args.url, timeout=args.timeout, workers=args.workers,
                        pages=tuple(args.page) if args.page else ("/admin", "/"),
                        check_auth=not args.skip_auth, static_root=args.static_root,
                        require_deployment_id=args.require_deployment_id,
                        require_versioned_assets=args.require_versioned_assets)
    except ValueError as error:
        parser.error(str(error))
    if args.json:
        print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    elif report["ok"]:
        print(f"Info frontend healthy: {len(report['pages'])} pages, {len(report['assets'])} assets; anonymous access and missing-asset caching checked" if not args.skip_auth else
              f"Info frontend healthy: {len(report['pages'])} pages, {len(report['assets'])} assets; missing-asset caching checked")
    else:
        print("Info frontend verification failed:\n" + "\n".join(report["errors"]))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
