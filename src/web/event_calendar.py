from __future__ import annotations

from datetime import UTC, datetime

from community.events import OccurrenceView


def _escape_text(value: str) -> str:
    value = value.replace("\r\n", "\n").replace("\r", "\n")
    value = "".join(ch for ch in value if ch in "\t\n" or (ord(ch) >= 32 and ch != "\x7f"))
    return (
        value.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\n", "\\n")
    )


def _fold_line(line: str) -> bytes:
    result = bytearray()
    width = 0
    for character in line:
        encoded = character.encode("utf-8")
        if width + len(encoded) > 75:
            result.extend(b"\r\n ")
            width = 1
        result.extend(encoded)
        width += len(encoded)
    return bytes(result)


def _utc_stamp(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")


def render_event_calendar(
    *, title: str, occurrence: OccurrenceView, event_url: str, uid_domain: str,
) -> bytes:
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//ITAM//Event Calendar//RU",
        "BEGIN:VEVENT",
        f"UID:occurrence-{occurrence.id}@{uid_domain}",
        f"DTSTAMP:{_utc_stamp(datetime.now(UTC))}",
        f"DTSTART:{_utc_stamp(occurrence.starts_at)}",
        f"DTEND:{_utc_stamp(occurrence.ends_at)}",
        f"SUMMARY:{_escape_text(title)}",
        f"URL:{event_url}",
        f"DESCRIPTION:{_escape_text('Мероприятие в ITAM: ' + event_url)}",
    ]
    if occurrence.place_name:
        lines.append(f"LOCATION:{_escape_text(occurrence.place_name)}")
    lines.extend(["END:VEVENT", "END:VCALENDAR", ""])
    return b"\r\n".join(_fold_line(line) for line in lines)
