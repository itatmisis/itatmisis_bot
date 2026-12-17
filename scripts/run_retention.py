#!/usr/bin/env python3
"""Apply approved retention policies with a mandatory bounded delete guard."""

from __future__ import annotations

import argparse
import os

if __package__:
    from .migrate import connect
else:
    from migrate import connect


PROTECTED = frozenset({"attendance_records", "points_ledger", "admin_audit_log"})
SUPPORTED = frozenset(
    {"analytics_events", "web_sessions", "broadcast_delivery_errors"}
)
LOCK_ID = 48_544_261


def candidate_sql(data_class: str) -> str:
    if data_class == "analytics_events":
        return "SELECT id FROM analytics_events WHERE occurred_at < %s ORDER BY id LIMIT %s"
    if data_class == "web_sessions":
        return "SELECT id FROM web_sessions WHERE created_at < %s ORDER BY id LIMIT %s"
    if data_class == "broadcast_delivery_errors":
        return """
            SELECT delivery.broadcast_id, delivery.user_id
            FROM broadcast_deliveries AS delivery
            JOIN broadcasts AS broadcast ON broadcast.id = delivery.broadcast_id
            WHERE delivery.last_error IS NOT NULL AND broadcast.scheduled_at < %s
            ORDER BY delivery.broadcast_id, delivery.user_id
            LIMIT %s
        """
    raise ValueError("unsupported retention data class")


def run(*, apply: bool, maximum: int) -> int:
    connection = connect()
    mode = "apply" if apply else "dry_run"
    try:
        with connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_xact_lock(%s)", (LOCK_ID,))
                cursor.execute(
                    """
                    SELECT data_class,
                           CURRENT_TIMESTAMP - make_interval(days => retention_days)
                    FROM retention_policies
                    WHERE retention_days IS NOT NULL AND approved_at IS NOT NULL
                    ORDER BY data_class
                    """
                )
                policies = cursor.fetchall()
                for data_class, cutoff in policies:
                    if data_class in PROTECTED:
                        raise RuntimeError(f"automatic retention is forbidden for {data_class}")
                    if data_class not in SUPPORTED:
                        raise RuntimeError(f"no reviewed retention handler for {data_class}")
                    cursor.execute(candidate_sql(data_class), (cutoff, maximum + 1))
                    candidates = cursor.fetchall()
                    if len(candidates) > maximum:
                        cursor.execute(
                            """
                            INSERT INTO retention_runs (
                                data_class, mode, candidate_count, status, detail
                            ) VALUES (%s, %s, %s, 'blocked', %s)
                            """,
                            (
                                data_class,
                                mode,
                                len(candidates),
                                f"safety limit {maximum} exceeded",
                            ),
                        )
                        continue
                    affected = 0
                    if apply and candidates:
                        if data_class == "analytics_events":
                            ids = [row[0] for row in candidates]
                            cursor.execute(
                                "DELETE FROM analytics_events WHERE id = ANY(%s)",
                                (ids,),
                            )
                        elif data_class == "web_sessions":
                            ids = [row[0] for row in candidates]
                            cursor.execute(
                                "DELETE FROM web_sessions WHERE id = ANY(%s)",
                                (ids,),
                            )
                        else:
                            cursor.executemany(
                                """
                                UPDATE broadcast_deliveries SET last_error = NULL
                                WHERE broadcast_id = %s AND user_id = %s
                                """,
                                candidates,
                            )
                        affected = len(candidates)
                    cursor.execute(
                        """
                        INSERT INTO retention_runs (
                            data_class, mode, candidate_count, affected_count, status
                        ) VALUES (%s, %s, %s, %s, 'completed')
                        """,
                        (data_class, mode, len(candidates), affected),
                    )
                    print(
                        f"{data_class}: candidates={len(candidates)} "
                        f"affected={affected} mode={mode}"
                    )
        return 0
    finally:
        connection.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="perform approved cleanup; default is a recorded dry-run",
    )
    parser.add_argument(
        "--maximum",
        type=int,
        default=int(os.getenv("ITAM_RETENTION_MAXIMUM", "1000")),
    )
    arguments = parser.parse_args()
    if arguments.maximum < 1 or arguments.maximum > 100_000:
        raise SystemExit("--maximum must be between 1 and 100000")
    return run(apply=arguments.apply, maximum=arguments.maximum)


if __name__ == "__main__":
    raise SystemExit(main())
