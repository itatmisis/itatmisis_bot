"""Shlink integration with deterministic slugs and isolated public-page metadata.

No submitted URL, page content, or credential is logged by this module. Shlink's
automatic title resolution is bypassed by always sending a nonempty title.
"""

from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import json
import re
import socket
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import SplitResult, unquote, urljoin, urlsplit

import aiohttp
from aiohttp.abc import AbstractResolver
from aiohttp.resolver import DefaultResolver


MAX_SLUG_LENGTH = 40
MAX_URL_LENGTH = 4096
MAX_HTML_BYTES = 256 * 1024
MAX_API_BYTES = 64 * 1024
TITLE_TIMEOUT_SECONDS = 5
MAX_TITLE_REDIRECTS = 3
MAX_AUTO_SLUG_ATTEMPTS = 6


class ShortLinkError(Exception):
    """A sanitized error containing only a fixed internal reason."""


class InvalidShortLinkUrl(ShortLinkError, ValueError):
    pass


class InvalidShortLinkSlug(ShortLinkError, ValueError):
    pass


class ShortLinkConflict(ShortLinkError):
    pass


class ShortLinkUnavailable(ShortLinkError):
    pass


@dataclass(frozen=True)
class ShortLinkResult:
    short_url: str
    slug: str
    long_url: str
    title: str | None = None
    reused: bool = False


def _is_public_address(value: str) -> bool:
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return False
    if not address.is_global or address.is_multicast or address.is_unspecified:
        return False
    if isinstance(address, ipaddress.IPv6Address):
        # These IPv6 forms can embed a destination from a different address family.
        embedded = address.ipv4_mapped or address.sixtofour
        if embedded and (not embedded.is_global or embedded.is_multicast):
            return False
        if address.teredo and not all(
            item.is_global and not item.is_multicast for item in address.teredo
        ):
            return False
    return True


def validate_long_url(value: str) -> SplitResult:
    """Validate syntax and literal destinations without contacting the target."""
    if (
        not isinstance(value, str)
        or not value
        or len(value) > MAX_URL_LENGTH
        or "\\" in value
        or any(
            character.isspace() or ord(character) < 32 or ord(character) == 127
            for character in value
        )
    ):
        raise InvalidShortLinkUrl("invalid_url")
    try:
        parsed = urlsplit(value)
        host = (parsed.hostname or "").rstrip(".").lower()
        port = parsed.port
        if (
            parsed.scheme.lower() not in {"http", "https"}
            or not host
            or parsed.username is not None
            or parsed.password is not None
            or "%" in host
            or (port is not None and not 1 <= port <= 65535)
        ):
            raise ValueError
        host.encode("idna")
    except (ValueError, UnicodeError):
        raise InvalidShortLinkUrl("invalid_url") from None
    if host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
        raise InvalidShortLinkUrl("private_destination")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        # A public hostname is checked again by the resolver before connecting.
        # Reject legacy IPv4 spellings interpreted as IPs by browsers/OSes
        # (127.1, octal components, and dotted hexadecimal components).
        numeric_host = all(
            re.fullmatch(r"(?:[0-9]+|0x[0-9a-f]+)", part) for part in host.split(".")
        )
        if ":" in host or "." not in host or numeric_host:
            raise InvalidShortLinkUrl("invalid_url") from None
    else:
        if not _is_public_address(str(address)):
            raise InvalidShortLinkUrl("private_destination")
    return parsed


_TRANSLITERATION = str.maketrans(
    {
        "а": "a",
        "б": "b",
        "в": "v",
        "г": "g",
        "д": "d",
        "е": "e",
        "ё": "yo",
        "ж": "zh",
        "з": "z",
        "и": "i",
        "й": "y",
        "к": "k",
        "л": "l",
        "м": "m",
        "н": "n",
        "о": "o",
        "п": "p",
        "р": "r",
        "с": "s",
        "т": "t",
        "у": "u",
        "ф": "f",
        "х": "kh",
        "ц": "ts",
        "ч": "ch",
        "ш": "sh",
        "щ": "shch",
        "ъ": "",
        "ы": "y",
        "ь": "",
        "э": "e",
        "ю": "yu",
        "я": "ya",
        "і": "i",
        "ї": "yi",
        "є": "ye",
        "ґ": "g",
    }
)


def _slug_text(value: str, max_length: int) -> str:
    value = unicodedata.normalize("NFKC", value).lower().translate(_TRANSLITERATION)
    value = (
        unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    )
    value = re.sub(r"[^a-z0-9]+", "-", value).strip("-")
    if len(value) <= max_length:
        return value
    # Prefer a whole-word ending unless the first word itself is too long.
    prefix = value[:max_length]
    if value[max_length] != "-" and "-" in prefix:
        prefix = prefix.rsplit("-", 1)[0]
    return prefix.rstrip("-")


def generate_slug(
    long_url: str, title: str | None = None, *, max_length: int = MAX_SLUG_LENGTH
) -> str:
    if not 4 <= max_length <= MAX_SLUG_LENGTH:
        raise ValueError("invalid_slug_length")
    parsed = validate_long_url(long_url)
    if title and (slug := _slug_text(title, max_length)):
        return slug
    parts = [unquote(part) for part in parsed.path.split("/") if part]
    while parts and parts[-1].lower() in {"index.html", "index.htm", "index.php"}:
        parts.pop()
    if parts:
        part = re.sub(r"\.(?:html?|php|aspx?)$", "", parts[-1], flags=re.IGNORECASE)
        if slug := _slug_text(part, max_length):
            return slug
    return _slug_text(parsed.hostname or "link", max_length) or "link"


def validate_slug(slug: str, *, max_length: int = MAX_SLUG_LENGTH) -> str:
    if (
        not isinstance(slug, str)
        or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", slug)
        or len(slug) > max_length
    ):
        raise InvalidShortLinkSlug("invalid_slug")
    return slug


def _clean_title(value: str | None) -> str | None:
    if not value:
        return None
    value = " ".join(
        "".join(
            " " if character.isspace() else character
            for character in value
            if character.isspace()
            or not unicodedata.category(character).startswith("C")
        ).split()
    )
    # Shlink 4.3 stores a title of at most 512 bytes, not 512 characters.
    return value.encode("utf-8")[:500].decode("utf-8", errors="ignore") or None


class PublicResolver(AbstractResolver):
    """Give TCPConnector only checked public IPs; never resolve a second time."""

    def __init__(self, resolver: AbstractResolver | None = None) -> None:
        self._resolver = resolver or DefaultResolver()

    async def resolve(
        self, host: str, port: int = 0, family: int = socket.AF_INET
    ) -> list:
        results = await self._resolver.resolve(host, port, socket.AddressFamily(family))
        if not results or any(
            not _is_public_address(result["host"]) for result in results
        ):
            # Reject mixed public/private results too, rather than depending on which
            # address Happy Eyeballs selects for this connection.
            raise InvalidShortLinkUrl("private_destination")
        return results

    async def close(self) -> None:
        await self._resolver.close()


class _TitleParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.in_title = False
        self.complete = False
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag == "title" and not self.complete:
            self.in_title = True

    def handle_endtag(self, tag: str) -> None:
        if tag == "title" and self.in_title:
            self.in_title = False
            self.complete = True

    def handle_data(self, data: str) -> None:
        if self.in_title:
            self.parts.append(data)


async def _read_page_title(response: aiohttp.ClientResponse) -> str | None:
    if response.status != 200 or response.content_type not in {
        "text/html",
        "application/xhtml+xml",
    }:
        return None
    if response.headers.get("Content-Encoding", "identity").lower() not in {
        "",
        "identity",
    }:
        return None
    data = bytearray()
    while len(data) < MAX_HTML_BYTES:
        chunk = await response.content.read(min(4096, MAX_HTML_BYTES - len(data)))
        if not chunk:
            break
        data.extend(chunk)
        if b"</title" in data.lower():
            break
    try:
        text = data.decode(response.charset or "utf-8", errors="replace")
    except LookupError:
        text = data.decode("utf-8", errors="replace")
    parser = _TitleParser()
    parser.feed(text)
    return _clean_title("".join(parser.parts)) if parser.complete else None


async def fetch_page_title(long_url: str) -> str | None:
    """Fetch only public HTML, without the Shlink key or application cookies."""
    validate_long_url(long_url)
    resolver = PublicResolver()
    try:
        async with asyncio.timeout(TITLE_TIMEOUT_SECONDS):
            connector = aiohttp.TCPConnector(
                resolver=resolver, limit=2, use_dns_cache=False
            )
            async with aiohttp.ClientSession(
                connector=connector,
                cookie_jar=aiohttp.DummyCookieJar(),
                trust_env=False,
                auto_decompress=False,
                timeout=aiohttp.ClientTimeout(total=TITLE_TIMEOUT_SECONDS),
                headers={
                    "Accept": "text/html,application/xhtml+xml",
                    "Accept-Encoding": "identity",
                    "User-Agent": "ITAM-LinkBot/1.0",
                },
            ) as session:
                current = long_url
                for redirect_count in range(MAX_TITLE_REDIRECTS + 1):
                    validate_long_url(current)
                    async with session.get(current, allow_redirects=False) as response:
                        if response.status not in {301, 302, 303, 307, 308}:
                            return await _read_page_title(response)
                        location = response.headers.get("Location")
                        if not location:
                            return None
                        # Validate even the last Location before giving up the hop limit.
                        current = urljoin(current, location)
                        validate_long_url(current)
                        if redirect_count == MAX_TITLE_REDIRECTS:
                            return None
    except InvalidShortLinkUrl:
        raise
    except (aiohttp.ClientError, OSError, TimeoutError, ValueError, UnicodeError):
        # Unavailable pages and documents without a title use a URL-derived slug.
        return None
    finally:
        await resolver.close()
    return None


class ShlinkClient:
    def __init__(
        self,
        base_url: str,
        api_key: str,
        *,
        session: aiohttp.ClientSession | None = None,
        timeout_seconds: float = 8,
        max_slug_length: int = MAX_SLUG_LENGTH,
    ) -> None:
        parsed = validate_long_url(base_url)
        if (
            parsed.query
            or parsed.fragment
            or not api_key
            or "\r" in api_key
            or "\n" in api_key
        ):
            raise ValueError("invalid_shlink_configuration")
        if timeout_seconds <= 0 or not 4 <= max_slug_length <= MAX_SLUG_LENGTH:
            raise ValueError("invalid_shlink_configuration")
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._session = session
        self._owns_session = session is None
        self._timeout_seconds = timeout_seconds
        self._max_slug_length = max_slug_length

    async def close(self) -> None:
        if self._owns_session and self._session is not None:
            await self._session.close()
            self._session = None

    async def _request(
        self, method: str, path: str, *, payload: dict | None = None
    ) -> tuple[int, dict]:
        if self._session is None:
            self._session = aiohttp.ClientSession(
                trust_env=False, cookie_jar=aiohttp.DummyCookieJar()
            )
        try:
            async with self._session.request(
                method,
                f"{self._base_url}/rest/v3/short-urls{path}",
                json=payload,
                headers={"X-Api-Key": self._api_key, "Accept": "application/json"},
                timeout=aiohttp.ClientTimeout(total=self._timeout_seconds),
                allow_redirects=False,
            ) as response:
                data = bytearray()
                while len(data) <= MAX_API_BYTES:
                    chunk = await response.content.read(
                        min(4096, MAX_API_BYTES + 1 - len(data))
                    )
                    if not chunk:
                        break
                    data.extend(chunk)
                if len(data) > MAX_API_BYTES:
                    raise ShortLinkUnavailable("invalid_response")
                body = json.loads(data)
                if not isinstance(body, dict):
                    raise ShortLinkUnavailable("invalid_response")
                return response.status, body
        except (aiohttp.ClientError, OSError, TimeoutError, ValueError, UnicodeError):
            # Third-party exception messages can contain submitted URLs or headers.
            raise ShortLinkUnavailable("request_failed") from None

    def _result(
        self, data: dict, *, slug: str, long_url: str, reused: bool = False
    ) -> ShortLinkResult:
        if data.get("shortCode") != slug or data.get("longUrl") != long_url:
            raise ShortLinkUnavailable("invalid_response")
        short_url = data.get("shortUrl")
        if not isinstance(short_url, str):
            raise ShortLinkUnavailable("invalid_response")
        try:
            parsed = validate_long_url(short_url)
        except InvalidShortLinkUrl:
            raise ShortLinkUnavailable("invalid_response") from None
        base = urlsplit(self._base_url)
        if (
            (parsed.scheme, parsed.netloc) != (base.scheme, base.netloc)
            or parsed.path != f"{base.path.rstrip('/')}/{slug}"
            or parsed.query
            or parsed.fragment
        ):
            raise ShortLinkUnavailable("invalid_response")
        title = data.get("title")
        return ShortLinkResult(
            short_url,
            slug,
            long_url,
            _clean_title(title) if isinstance(title, str) else None,
            reused,
        )

    async def create(
        self,
        long_url: str,
        slug: str | None = None,
        *,
        title: str | None = None,
        tags: Sequence[str] = (),
    ) -> ShortLinkResult:
        parsed = validate_long_url(long_url)
        explicit = slug is not None
        if slug is not None:
            validate_slug(slug, max_length=self._max_slug_length)
        elif title is None:
            title = await fetch_page_title(long_url)
        resolved_title = _clean_title(title)
        base_slug = (
            slug
            if slug is not None
            else generate_slug(
                long_url, resolved_title, max_length=self._max_slug_length
            )
        )
        # A supplied nonempty title disables Shlink's independent, unrestricted
        # destination fetch, including for explicit slugs and metadata failures.
        api_title = resolved_title or (parsed.hostname or "Link")
        attempts = 1 if explicit else MAX_AUTO_SLUG_ATTEMPTS
        try:
            # Bound the entire collision sequence, not merely each HTTP request.
            async with asyncio.timeout(self._timeout_seconds):
                for attempt in range(attempts):
                    if not explicit and attempt == MAX_AUTO_SLUG_ATTEMPTS - 1:
                        # Popular page titles should not get permanently stuck at
                        # -5. The final URL-derived suffix stays stable on retries.
                        digest_length = min(8, self._max_slug_length - 2)
                        digest = hashlib.sha256(long_url.encode("utf-8")).hexdigest()
                        suffix = f"-{digest[:digest_length]}"
                    else:
                        suffix = f"-{attempt + 1}" if attempt else ""
                    candidate = (
                        base_slug[: self._max_slug_length - len(suffix)].rstrip("-")
                        + suffix
                    )
                    payload = {
                        "longUrl": long_url,
                        "customSlug": candidate,
                        "findIfExists": True,
                        "title": api_title,
                        "tags": list(dict.fromkeys(tags)),
                        "forwardQuery": False,
                    }
                    status, body = await self._request("POST", "", payload=payload)
                    if status in {200, 201}:
                        return self._result(body, slug=candidate, long_url=long_url)
                    if (
                        status in {400, 409}
                        and body.get("type")
                        == "https://shlink.io/api/error/non-unique-slug"
                    ):
                        # No PATCH/DELETE: a used slug must never change its destination.
                        existing_status, existing = await self._request(
                            "GET", f"/{candidate}"
                        )
                        if (
                            existing_status == 200
                            and existing.get("longUrl") == long_url
                        ):
                            return self._result(
                                existing, slug=candidate, long_url=long_url, reused=True
                            )
                        if existing_status not in {200, 404}:
                            raise ShortLinkUnavailable("request_failed")
                        if explicit:
                            raise ShortLinkConflict("slug_in_use")
                        continue
                    if status == 400 and "longUrl" in body.get("invalidElements", []):
                        raise InvalidShortLinkUrl("invalid_url")
                    raise ShortLinkUnavailable("request_failed")
        except TimeoutError:
            raise ShortLinkUnavailable("timeout") from None
        raise ShortLinkConflict("automatic_slug_exhausted")
