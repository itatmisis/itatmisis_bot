"""Authenticated admin HTTP reports against a migrated disposable PostgreSQL."""

import os
import secrets
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
import pytest

from integration_tests import test_web_api as web
from web.app import create_app


pytestmark = pytest.mark.skipif(
    os.getenv("ITAM_WEB_TEST") != "1", reason="requires disposable web services"
)
# Exactly midnight in Moscow: the 22nd must never appear in [start, END).
END = datetime(2024, 12, 21, 21, tzinfo=UTC)
START = END - timedelta(days=7)


@pytest.fixture()
def reports():
    owner = 3_900_000_000 + secrets.randbelow(50_000_000)
    tag = secrets.token_hex(5)
    api = web.WebApiIntegrationTests()
    app = create_app(settings=api._build_settings(owner_id=owner))
    with TestClient(app, client=("192.0.2.39", 49000)) as client:
        headers, _ = api._login(client, owner)

        async def seed():
            async with app.state.pool.acquire() as db, db.transaction():

                async def tenant(name):
                    return await db.fetchval(
                        "INSERT INTO communities(slug,name) VALUES($1,$1) RETURNING id",
                        name + tag,
                    )

                community, other = await tenant("dates"), await tenant("control")

                async def event(tenant_id, label):
                    campaign = await db.fetchval(
                        """
                        INSERT INTO campaigns(community_id,slug,title,starts_at,ends_at)
                        VALUES($1,$2,$2,$3,$4) RETURNING id
                    """,
                        tenant_id,
                        label + tag,
                        START,
                        END,
                    )
                    eid = await db.fetchval(
                        """
                        INSERT INTO events(community_id,campaign_id,slug,title,created_at)
                        VALUES($1,$2,$3,$3,$4) RETURNING id
                    """,
                        tenant_id,
                        campaign,
                        label,
                        START,
                    )
                    return campaign, eid

                async def occurrence(eid, at):
                    return await db.fetchval(
                        """
                        INSERT INTO event_occurrences(event_id,starts_at,ends_at)
                        VALUES($1,$2,$3) RETURNING id
                    """,
                        eid,
                        at,
                        at + timedelta(hours=2),
                    )

                cam, a = await event(community, "A")
                _, b = await event(community, "B")
                _, foreign = await event(other, "X")
                o1, o2, ob, ox = [
                    await occurrence(e, START) for e in (a, a, b, foreign)
                ]
                await db.executemany(
                    "INSERT INTO telegram_users(id,first_name) VALUES($1,'Demo')",
                    [(owner + i,) for i in range(1, 16)],
                )

                async def action(
                    i,
                    name,
                    at,
                    eid=None,
                    cid=community,
                    surface="mini_app",
                    campaign=None,
                ):
                    await db.execute(
                        """
                        INSERT INTO analytics_events(community_id,user_id,event_name,surface,occurred_at,
                                                     entity_type,entity_id,campaign_id)
                        VALUES($1,$2,$3,$4,$5,$6,$7,$8)
                    """,
                        cid,
                        owner + i,
                        name,
                        surface,
                        at,
                        "event" if eid else None,
                        str(eid) if eid else None,
                        campaign,
                    )

                async def plan(i, occurrence_id, at):
                    await db.execute(
                        "INSERT INTO event_plans(user_id,occurrence_id,created_at) VALUES($1,$2,$3)",
                        owner + i,
                        occurrence_id,
                        at,
                    )

                async def checkin(i, occurrence_id, at, status="confirmed"):
                    await db.execute(
                        """
                        INSERT INTO attendance_records(user_id,occurrence_id,checked_in_at,status,source)
                        VALUES($1,$2,$3,$4,'manual')
                    """,
                        owner + i,
                        occurrence_id,
                        at,
                        status,
                    )

                await action(1, "mini_app_opened", START, campaign=cam)
                for eid, offset in ((a, 0), (a, 1), (b, 0)):
                    await action(1, "event_opened", START + timedelta(days=offset), eid)
                for slot, offset in ((o1, 0), (o2, 1), (ob, 0)):
                    await plan(1, slot, START + timedelta(days=offset))
                    await checkin(1, slot, START + timedelta(days=offset))
                for eid in (a, b):
                    await db.execute(
                        """
                        INSERT INTO event_applications(event_id,user_id,status,created_at,updated_at)
                        VALUES($1,$2,'approved',$3,$3)
                    """,
                        eid,
                        owner + 1,
                        START,
                    )
                # No open/intent; still a legitimate attendee.
                await checkin(2, o1, START)
                await action(
                    3, "mini_app_web_vital", END - timedelta(minutes=10), campaign=cam
                )
                await checkin(4, o1, START, "revoked")
                await db.execute(
                    """
                    INSERT INTO event_applications(event_id,user_id,status,created_at,updated_at)
                    VALUES($1,$2,'withdrawn',$3,$3)
                """,
                    a,
                    owner + 4,
                    START,
                )
                await action(5, "bot_started", END - timedelta(days=450), surface="bot")
                await action(5, "bot_button_clicked", START, surface="bot")

                for i, at in (
                    (6, START - timedelta(microseconds=1)),
                    (7, END - timedelta(days=20)),
                    (8, END - timedelta(days=65)),
                    (9, END - timedelta(days=401)),
                    (10, END),
                ):
                    await action(i, "mini_app_opened", at, campaign=cam)
                    await plan(i, o1, at)
                    await checkin(i, o1, at)
                await action(11, "event_opened", START, a, cid=other)
                await plan(11, ox, START)
                await checkin(11, ox, START)
                await db.execute(
                    """
                    INSERT INTO points_ledger(user_id,event_id,delta,reason,source_type,source_id,created_at)
                    VALUES($1,$2,5,'Fixture','event_bonus','within',$3),
                          ($1,$2,8,'Fixture','event_bonus','outside',$4)
                """,
                    owner + 1,
                    a,
                    START,
                    START - timedelta(days=2),
                )
                return community, other, cam, a, b

        assert client.portal is not None
        community, other, cam, a, b = client.portal.call(seed)

        def get(name, **params):
            return client.get(
                f"/api/v1/admin/analytics/{name}",
                headers=headers,
                params={"community_id": community, "to_at": END.isoformat(), **params},
            )

        try:
            yield get, cam, a, b
        finally:

            async def clean():
                async with app.state.pool.acquire() as db, db.transaction():
                    await db.execute(
                        "DELETE FROM analytics_events WHERE community_id = ANY($1::bigint[])",
                        [community, other],
                    )
                    await db.execute(
                        "DELETE FROM communities WHERE id = ANY($1::bigint[])",
                        [community, other],
                    )
                    await db.execute(
                        "DELETE FROM telegram_users WHERE id BETWEEN $1 AND $2",
                        owner + 1,
                        owner + 15,
                    )

            client.portal.call(clean)


def ok(response):
    assert response.status_code == 200, response.text
    return response.json()


def test_windows_funnel_and_cross_report_metrics(reports):
    get, _, _, _ = reports
    for extra, days in enumerate((7, 14, 30, 90, "all")):
        summary = ok(get("summary", days=days))
        usage = ok(get("usage", days=days))
        assert summary["period"] == {
            key: usage[key] for key in ("days", "from_at", "to_at")
        }
        assert (
            summary["from_at"] == usage["from_at"]
            and summary["to_at"] == usage["to_at"]
        )
        assert summary["period"]["days"] == days
        funnel = {s["key"]: s["users"] for s in usage["funnel"]}
        assert funnel == {
            "known": 4 + extra,
            "opened": 1 + extra,
            "intent": 1 + extra,
            "attended": 2 + extra,
        }
        assert (
            usage["totals"]["known_users"] == summary["known_users"] == funnel["known"]
        )
        assert usage["totals"]["attended"] == summary["attended"] == funnel["attended"]
        assert usage["totals"]["active_users"] == summary["active_users"] == 2 + extra
        if days == 7:
            assert usage["totals"]["new_users"] == 1
        assert summary["freshness_at"] == usage["freshness_at"]
        assert datetime.fromisoformat(summary["freshness_at"]) == END - timedelta(
            minutes=10
        )
        dates = [d["day"] for d in summary["days"]]
        assert dates == [d["day"] for d in usage["daily"]]
        assert dates[-1] == "2024-12-21"
        assert len(dates) == (450 if days == "all" else days)
        assert summary["days"][-1] == {
            "day": dates[-1],
            "views": 0,
            "plans": 0,
            "applications": 0,
            "attendance": 0,
        }
        for day_key, event_key in (
            ("plans", "planned"),
            ("views", "views"),
            ("applications", "applications"),
            ("attendance", "attended"),
        ):
            assert sum(x[day_key] for x in summary["days"]) == sum(
                x[event_key] for x in summary["events"]
            )
    assert ok(get("summary"))["period"]["days"] == "all"  # legacy catalogue/CSV default


def test_explicit_bounds_scope_and_additive_daily_grain(reports):
    get, campaign, a, b = reports
    params = {"from_at": START.isoformat()}
    summary = ok(get("summary", **params))
    usage = ok(get("usage", **params))
    assert summary["period"]["days"] == usage["days"] == 7
    assert datetime.fromisoformat(summary["from_at"]) == START
    assert summary["awarded_points"] == 5
    assert summary["spontaneous_attendance"] == 1
    assert summary["participants_2_plus"] == 1
    assert {e["event_id"] for e in summary["events"]} == {a, b}
    assert summary["days"][0] == {
        "day": "2024-12-15",
        "views": 2,
        "plans": 2,
        "applications": 2,
        "attendance": 3,
    }
    assert (
        summary["days"][1]["attendance"] == 0
    )  # second occurrence of the very same event/person
    scoped = ok(get("summary", campaign_id=campaign, **params))
    assert [e["event_id"] for e in scoped["events"]] == [a]
    assert (
        scoped["event_views"],
        scoped["active_users"],
        scoped["applications"],
        scoped["attended"],
    ) == (1, 1, 1, 2)
    assert sum(row["attendance"] for row in scoped["sources"]) == 2
    assert sum(row["attended"] for row in scoped["origins"]) == 2
    assert sum(row["views"] for row in scoped["days"]) == 1

    # A partial day includes the left instant and excludes the right one.
    zero = {
        "from_at": (START + timedelta(minutes=1)).isoformat(),
        "to_at": (START + timedelta(minutes=2)).isoformat(),
    }
    for name in ("summary", "usage"):
        report = ok(get(name, **zero))
        totals = report.get("totals", report)
        assert totals["active_users"] == totals["attended"] == 0
        assert report["freshness_at"] is None
        assert len(report["days"] if name == "summary" else report["daily"]) == 1


@pytest.mark.parametrize("name", ["summary", "usage"])
def test_period_validation(reports, name):
    get, _, _, _ = reports
    for params in (
        {"days": 0},
        {"days": 366},
        {"days": "nope"},
        {"days": "all", "to_at": "9999-12-01T00:00:00Z"},
        {"from_at": END.isoformat()},
        {"from_at": "2026-12-20T12:00:00"},
        {"from_at": START.isoformat(), "days": 14},
    ):
        assert get(name, **params).status_code == 422
