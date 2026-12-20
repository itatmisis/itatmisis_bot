from __future__ import annotations


def normalize_fio(value: str | None) -> str | None:
    if value is None or len(value.split()) < 2:
        return None
    return " ".join(part.capitalize() for part in value.split())


def is_misis_email(value: str | None) -> bool:
    return bool(value and value.casefold().endswith("@edu.misis.ru"))


def normalize_educational_group(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = value.upper()
    parts = normalized.split("-")
    if len(parts) < 3 or not parts[0].startswith(("Б", "М")):
        return None
    return normalized


def is_http_url(value: str | None) -> bool:
    return bool(value and value.startswith(("http://", "https://")))


def parse_http_urls(value: str | None) -> list[str] | None:
    if value is None:
        return None
    urls = [url.strip() for url in value.split(",") if url.strip()]
    if not urls or not all(is_http_url(url) for url in urls):
        return None
    return urls
