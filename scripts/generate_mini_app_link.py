#!/usr/bin/env python3
"""Generate a validated tracked Mini App URL for channels and QR materials."""

from __future__ import annotations

import argparse
from urllib.parse import urlsplit

from bot.handlers.common import mini_app_deep_link


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--entity", choices=("event", "article"), required=True)
    parser.add_argument("--entity-id", type=int, required=True)
    parser.add_argument("--source", required=True)
    parser.add_argument("--medium", required=True)
    parser.add_argument("--campaign")
    parser.add_argument("--content")
    parser.add_argument("--delivery-id")
    arguments = parser.parse_args()
    parsed = urlsplit(arguments.base_url)
    if parsed.scheme != "https" or not parsed.netloc:
        raise SystemExit("--base-url must be an absolute HTTPS URL")
    if arguments.entity_id < 1:
        raise SystemExit("--entity-id must be positive")
    print(
        mini_app_deep_link(
            arguments.base_url,
            arguments.entity,
            str(arguments.entity_id),
            source=arguments.source,
            medium=arguments.medium,
            campaign=arguments.campaign,
            content=arguments.content,
            delivery_id=arguments.delivery_id,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
