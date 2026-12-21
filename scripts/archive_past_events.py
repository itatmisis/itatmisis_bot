#!/usr/bin/env python3
"""Preview or softly archive one community's past published events, one batch at a time."""
from __future__ import annotations

import argparse
from contextlib import closing
import json
import os

import psycopg2


# An empty or fully cancelled schedule has no group: do not infer that it ended.
# A later moved/scheduled occurrence protects the whole event, including past lessons.
ELIGIBLE = """
    SELECT slot.event_id
    FROM event_occurrences AS slot
    JOIN events AS scheduled ON scheduled.id = slot.event_id
    WHERE scheduled.community_id = %s AND scheduled.status = 'published'
      AND slot.status <> 'cancelled'
    GROUP BY slot.event_id
    HAVING max(slot.ends_at) <= CURRENT_TIMESTAMP - INTERVAL '7 days'
"""


def archive_batch(connection, *, community_id: int, limit: int, apply: bool) -> list[int]:
    if community_id < 1 or not 1 <= limit <= 500:
        raise ValueError("community_id must be positive and limit must be 1..500")
    # Use a fresh READ COMMITTED snapshot for each statement, including the final recheck.
    connection.set_session(isolation_level="READ COMMITTED", readonly=not apply)
    with connection, connection.cursor() as cursor:
        cursor.execute("SET LOCAL lock_timeout = '1s'")
        cursor.execute("SET LOCAL statement_timeout = '15s'")
        selection = (
            "SELECT id, registration_open FROM events WHERE id IN (" + ELIGIBLE + ") "
            "AND status = 'published' ORDER BY id LIMIT %s"
        )
        if apply:
            # Parent row locks also exclude concurrent FK inserts while eligibility is rechecked.
            selection += " FOR UPDATE SKIP LOCKED"
        cursor.execute(selection, (community_id, limit))
        before = dict(cursor.fetchall())
        if not apply or not before:
            return list(before)

        # An organizer moving an occurrence does not necessarily lock the parent.
        # Fail this batch rather than waiting on an edit or archiving a stale schedule.
        cursor.execute(
            "SELECT id FROM event_occurrences WHERE event_id = ANY(%s) ORDER BY id FOR SHARE NOWAIT",
            (list(before),),
        )
        cursor.execute(
            "UPDATE events SET status = 'archived', registration_open = FALSE, "
            "updated_at = CURRENT_TIMESTAMP WHERE id = ANY(%s) AND status = 'published' "
            "AND id IN (" + ELIGIBLE + ") RETURNING id",
            (list(before), community_id),
        )
        changed = sorted(row[0] for row in cursor.fetchall())
        cursor.executemany(
            """INSERT INTO admin_audit_log (action, entity_type, entity_id, details)
               VALUES ('event.auto_archived', 'event', %s, %s::jsonb)""",
            [(str(event_id), json.dumps({"community_id": community_id,
                                          "registration_open_before": before[event_id]}))
             for event_id in changed],
        )
        return changed


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--community-id", required=True, type=int)
    parser.add_argument("--limit", type=int, default=50, help="maximum events per run (1..500)")
    parser.add_argument("--apply", action="store_true", help="commit changes; default: read-only preview")
    args = parser.parse_args()
    if args.community_id < 1 or not 1 <= args.limit <= 500:
        parser.error("--community-id must be positive and --limit must be 1..500")
    runtime_user = os.getenv("POSTGRES_RUNTIME_USER")
    with closing(psycopg2.connect(
        host=os.environ["POSTGRES_HOST"], port=int(os.getenv("POSTGRES_PORT", "5432")),
        dbname=os.environ["POSTGRES_DB"], user=runtime_user or os.environ["POSTGRES_USER"],
        password=os.environ["POSTGRES_RUNTIME_PASSWORD" if runtime_user else "POSTGRES_PASSWORD"],
        connect_timeout=5, application_name="itam-event-archive",
    )) as connection:
        ids = archive_batch(connection, community_id=args.community_id, limit=args.limit, apply=args.apply)
    print(json.dumps({"mode": "apply" if args.apply else "preview", "count": len(ids), "event_ids": ids}))


if __name__ == "__main__":
    main()
