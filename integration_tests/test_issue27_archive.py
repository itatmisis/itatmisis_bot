"""Run the actual operator command against the explicitly enabled disposable database."""
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import unittest

from scripts.migrate import connect


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "archive_past_events.py"


@unittest.skipUnless(os.getenv("ITAM_TEST_DATABASE") == "1", "requires disposable PostgreSQL")
class EventArchiveTests(unittest.TestCase):
    def setUp(self):
        self.db = connect()
        self.db.autocommit = True
        self.addCleanup(self.db.close)
        self.cur = self.db.cursor()
        self.addCleanup(self.cur.close)
        self.suffix = secrets.token_hex(5)
        self.communities = []
        self.event_ids = []
        self.addCleanup(self.cleanup_fixtures)
        self.community = self.new_community("archive")

    def cleanup_fixtures(self):
        self.cur.execute(
            "DELETE FROM admin_audit_log WHERE action = 'event.auto_archived' AND entity_id = ANY(%s)",
            ([str(event_id) for event_id in self.event_ids],),
        )
        self.cur.execute("DELETE FROM communities WHERE id = ANY(%s)", (self.communities,))

    def new_community(self, name):
        self.cur.execute(
            "INSERT INTO communities (slug, name) VALUES (%s, %s) RETURNING id",
            (name + "-" + self.suffix, "archive test"),
        )
        cid = self.cur.fetchone()[0]
        self.communities.append(cid)
        return cid

    def event(self, name, slots, *, status="published", community=None, registration_open=True):
        self.cur.execute(
            """INSERT INTO events (slug, title, status, community_id, registration_open)
               VALUES (%s, %s, %s, %s, %s) RETURNING id""",
            (name, name, status, community or self.community, registration_open),
        )
        event_id = self.cur.fetchone()[0]
        self.event_ids.append(event_id)
        for start_days, end_days, slot_status in slots:
            self.cur.execute(
                """INSERT INTO event_occurrences (event_id, starts_at, ends_at, status)
                   VALUES (%s, now() + make_interval(days => %s),
                           now() + make_interval(days => %s), %s)""",
                (event_id, start_days, end_days, slot_status),
            )
        return event_id

    def run_cli(self, *args, check=True):
        # Use the same explicit test credentials as the fixture (never runtime credentials).
        env = os.environ.copy()
        env.pop("POSTGRES_RUNTIME_USER", None)
        env.pop("POSTGRES_RUNTIME_PASSWORD", None)
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--community-id", str(self.community), *args],
            env=env, capture_output=True, text=True, check=check, timeout=20,
        )

    def states(self):
        self.cur.execute(
            "SELECT id, status, registration_open FROM events WHERE id = ANY(%s)",
            (self.event_ids,),
        )
        return {key: (status, registration) for key, status, registration in self.cur}

    def test_scoped_preview_batch_history_and_idempotence(self):
        past = (-11, -9, "completed")
        first = self.event("old", [past, (8, 9, "cancelled")])
        second = self.event("moved-old", [(-12, -9, "moved")], registration_open=False)
        self.event("series", [past, (4, 5, "moved")])
        self.event("ongoing", [(-10, 1, "scheduled")])
        self.event("grace", [(-3, -2, "completed")])
        self.event("empty", [])
        self.event("all-cancelled", [(-12, -10, "cancelled")])
        for status in ("draft", "cancelled", "archived"):
            self.event(status, [past], status=status)
        self.event("other", [past], community=self.new_community("other"))

        # History and foreign keys survive the lifecycle change.
        attendee = 2_500_000_000 + secrets.randbelow(100_000_000)
        self.cur.execute("INSERT INTO telegram_users (id, first_name) VALUES (%s, 'QA')", (attendee,))
        self.addCleanup(self.cur.execute, "DELETE FROM telegram_users WHERE id = %s", (attendee,))
        self.cur.execute(
            """INSERT INTO event_applications (event_id, user_id, status)
               VALUES (%s, %s, 'approved') RETURNING id""", (first, attendee),
        )
        application = self.cur.fetchone()[0]
        self.cur.execute(
            """INSERT INTO attendance_records (occurrence_id, user_id, source)
               SELECT id, %s, 'manual' FROM event_occurrences
               WHERE event_id = %s AND status = 'completed' RETURNING id""", (attendee, first),
        )
        attendance = self.cur.fetchone()[0]

        before = self.states()
        preview = json.loads(self.run_cli("--limit", "1").stdout)
        self.assertEqual(preview, {"mode": "preview", "count": 1, "event_ids": [first]})
        self.assertEqual(self.states(), before)
        self.assertNotEqual(self.run_cli("--limit", "0", "--apply", check=False).returncode, 0)
        self.assertEqual(self.states(), before)
        self.assertEqual(json.loads(self.run_cli("--limit", "1", "--apply").stdout)["event_ids"], [first])
        self.assertEqual(json.loads(self.run_cli("--apply").stdout)["event_ids"], [second])
        self.assertEqual(json.loads(self.run_cli("--apply").stdout)["event_ids"], [])
        self.assertEqual(self.states(), {**before, first: ("archived", False), second: ("archived", False)})
        self.cur.execute(
            """SELECT entity_id, details->'registration_open_before'
               FROM admin_audit_log WHERE action = 'event.auto_archived' AND entity_id = ANY(%s)
               ORDER BY id""", ([str(first), str(second)],),
        )
        self.assertEqual(self.cur.fetchall(), [(str(first), True), (str(second), False)])
        self.cur.execute("SELECT status FROM event_applications WHERE id = %s", (application,))
        self.assertEqual(self.cur.fetchone(), ("approved",))
        self.cur.execute("SELECT status FROM attendance_records WHERE id = %s", (attendance,))
        self.assertEqual(self.cur.fetchone(), ("confirmed",))

    def test_in_flight_reschedule_blocks_stale_archive(self):
        event_id = self.event("reschedule", [(-14, -13, "scheduled")])
        with connect() as editor:
            with editor.cursor() as cur:
                cur.execute(
                    """UPDATE event_occurrences SET starts_at = now() + interval '4 days',
                              ends_at = now() + interval '5 days' WHERE event_id = %s""", (event_id,),
                )
                failed = self.run_cli("--apply", check=False)
                self.assertNotEqual(failed.returncode, 0)
                self.assertEqual(self.states()[event_id], ("published", True))
        editor.close()
        self.assertEqual(json.loads(self.run_cli("--apply").stdout)["count"], 0)
        self.assertEqual(self.states()[event_id], ("published", True))
