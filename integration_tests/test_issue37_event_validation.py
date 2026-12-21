"""Organizer and participant round trips through the Mini App's real HTTP API."""
import asyncio
from datetime import UTC, datetime, timedelta
import os
import secrets

from fastapi.testclient import TestClient
import pytest

from community.events import OccurrenceUpdate
from integration_tests import test_web_api
from repositories.community.events import PostgresEventRepository
from web.app import create_app


pytestmark = pytest.mark.skipif(
    os.getenv("ITAM_WEB_TEST") != "1" or os.getenv("ITAM_TEST_DATABASE") != "1",
    reason="requires explicitly enabled disposable PostgreSQL and Redis",
)
ADMIN = "/api/v1/admin"
PUBLIC = "/api/v1/events"


def body(response, code=200):
    assert response.status_code == code, response.text
    return response.json()


@pytest.fixture
def api():
    harness = test_web_api.WebApiIntegrationTests()
    owner_id = 2_100_000_000 + secrets.randbelow(10_000_000)
    suffix = "issue37-" + secrets.token_hex(6)
    app = create_app(settings=harness._build_settings(owner_id=owner_id))
    with TestClient(app) as client:
        owner, _ = harness._login(client, owner_id)
        member, _ = harness._login(client, owner_id + 1)
        catalog = body(client.get(f"{ADMIN}/attribution/catalog", headers=owner))
        start = datetime.now(UTC) + timedelta(days=2)
        payload = {
            "community_id": 1, "slug": suffix, "title": "Event validation",
            "activity_origin": "own", "activity_type_id": catalog["activity_types"][0]["id"],
            "lead_club_id": catalog["units"][0]["id"], "semester_id": catalog["semesters"][0]["id"],
            "occurrences": [{"starts_at": start.isoformat(), "ends_at": (start + timedelta(hours=1)).isoformat()}],
        }
        try:
            yield client, owner, member, payload
        finally:
            call = client.portal.call
            pool = app.state.pool
            call(pool.execute, """DELETE FROM activity_clubs WHERE entity_type = 'event'
                 AND entity_id IN (SELECT id FROM events WHERE slug = $1 AND created_by = $2)""",
                 suffix, owner_id)
            call(pool.execute, "DELETE FROM events WHERE slug = $1 AND created_by = $2", suffix, owner_id)
            call(pool.execute, "DELETE FROM event_series WHERE slug = $1", suffix)
            call(pool.execute, "DELETE FROM admin_audit_log WHERE actor_id IN ($1, $2)", owner_id, owner_id + 1)
            call(pool.execute, "DELETE FROM personal_data_consents WHERE user_id IN ($1, $2)", owner_id, owner_id + 1)
            call(pool.execute, "DELETE FROM telegram_users WHERE id IN ($1, $2)", owner_id, owner_id + 1)


def test_policy_is_checked_on_create_and_partial_edits_and_moderates_legacy_rows(api):
    client, owner, member, event = api
    url = f"{ADMIN}/events"
    event = {**event, "participation_policy": "application", "event_type": " competition "}
    body(client.post(url, headers=owner, json={**event, "approval_required": False}), 422)
    created = body(client.post(url, headers=owner, json=event), 201)
    assert (created["approval_required"], created["event_type"]) == (True, "competition")
    edit = url + "/" + str(created["id"])
    body(client.patch(edit, headers=owner, json={"approval_required": False}), 400)
    body(client.patch(edit, headers=owner, json={"participation_policy": "open"}), 400)
    switched = body(client.patch(edit, headers=owner, json={
        "participation_policy": "limited", "capacity": 3, "approval_required": False, "event_type": " workshop ",
    }))
    assert (switched["approval_required"], switched["event_type"]) == (False, "workshop")
    body(client.patch(edit, headers=owner, json={"participation_policy": "application"}), 400)
    body(client.patch(edit, headers=owner, json={
        "participation_policy": "application", "approval_required": True, "status": "published",
    }))
    # Simulate the historic bad combination without migrating or editing real data.
    call, pool = client.portal.call, client.app.state.pool
    call(pool.execute, "UPDATE events SET approval_required = FALSE, event_type = 'competition ' WHERE id = $1",
         created["id"])
    view = body(client.get(f"{PUBLIC}/{created['id']}", headers=member))
    assert (view["approval_required"], view["event_type"]) == (True, "competition")
    application = body(client.post(f"{PUBLIC}/{created['id']}/applications", headers=member, json={}), 201)
    assert application["status"] == "submitted"


@pytest.mark.parametrize("event_status", ["archived", "cancelled"])
def test_terminal_event_status_closes_registration_and_rejects_reopen(api, event_status):
    client, owner, _, event = api
    created = body(client.post(f"{ADMIN}/events", headers=owner, json=event), 201)
    url = f"{ADMIN}/events/{created['id']}"
    body(client.patch(url, headers=owner, json={"status": event_status, "registration_open": True}), 400)
    assert body(client.get(url, headers=owner))["status"] == "draft"
    # This status-only payload is what the existing organizer actions send.
    closed = body(client.patch(url, headers=owner, json={"status": event_status}))
    assert (closed["status"], closed["registration_open"]) == (event_status, False)
    body(client.patch(url, headers=owner, json={"registration_open": True}), 400)
    assert client.portal.call(client.app.state.pool.fetchval,
                              "SELECT registration_open FROM events WHERE id=$1", created["id"]) is False


@pytest.mark.parametrize("last_status", ["completed", "cancelled"])
def test_closing_last_date_closes_registration_but_not_while_another_date_remains(api, last_status):
    client, owner, member, event = api
    start = datetime.now(UTC) + timedelta(days=5)
    second_date = {"starts_at": start.isoformat(), "ends_at": (start + timedelta(hours=1)).isoformat()}
    event = {**event, "participation_policy": "application", "occurrences": [*event["occurrences"], second_date]}
    created = body(client.post(f"{ADMIN}/events", headers=owner, json=event), 201)
    url = f"{ADMIN}/events/{created['id']}"
    body(client.patch(url, headers=owner, json={"status": "published"}))
    first, last = created["occurrences"]
    def date_status(slot, status):
        return body(client.patch(f"{ADMIN}/occurrences/{slot['id']}", headers=owner,
                                 params={"notify_subscribers": False}, json={"status": status}))
    date_status(first, "completed")
    date_status(last, "moved")
    assert body(client.get(url, headers=owner))["registration_open"]
    date_status(last, last_status)
    assert client.portal.call(client.app.state.pool.fetchval,
                              "SELECT registration_open FROM events WHERE id=$1", created["id"]) is False
    body(client.patch(url, headers=owner, json={"registration_open": True}), 400)
    # Historic inconsistent flag cannot allow a new registration either.
    client.portal.call(client.app.state.pool.execute,
                       "UPDATE events SET registration_open = TRUE WHERE id = $1", created["id"])
    assert body(client.get(f"{PUBLIC}/{created['id']}", headers=member))["registration_open"] is False
    response = client.post(f"{PUBLIC}/{created['id']}/applications", headers=member, json={})
    assert response.status_code == 409, response.text


def test_series_metadata_is_validated_and_read_from_the_linked_series(api):
    client, owner, member, event = api
    url = f"{ADMIN}/series"
    series = {"community_id": 1, "slug": event["slug"], "title": "  Robotics  "}
    for changed in ({"title": "   "}, {"series_type": None}, {"series_type": "competition"}):
        body(client.post(url, headers=owner, json={**series, **changed}), 422)
    created_series = body(client.post(url, headers=owner, json=series), 201)
    sid = created_series["id"]
    assert (created_series["series_type"], created_series["title"]) == ("course", "Robotics")
    created = body(client.post(f"{ADMIN}/events", headers=owner, json={**event, "series_id": sid}), 201)
    assert (created["series_type"], created["series_title"]) == ("course", "Robotics")
    eid = created["id"]
    # A legacy empty title must be supplied on the next edit; valid partial
    # updates on healthy series keep the current title.
    client.portal.call(client.app.state.pool.execute, "UPDATE event_series SET title=' ' WHERE id=$1", sid)
    body(client.patch(f"{url}/{sid}", headers=owner, json={"summary": "New summary"}), 400)
    for changed in ({"title": None}, {"title": "   "}, {"series_type": None}, {"series_type": ""}):
        body(client.patch(f"{url}/{sid}", headers=owner, json=changed), 422)
    changed = body(client.patch(f"{url}/{sid}", headers=owner, json={"title": "  New name ", "series_type": "club"}))
    assert (changed["title"], changed["series_type"]) == ("New name", "club")
    body(client.patch(f"{ADMIN}/events/{eid}", headers=owner, json={"status": "published"}))
    for path, headers in ((f"{ADMIN}/events", owner), (PUBLIC, member)):
        listed = next(row for row in body(client.get(path, headers=headers)) if row["id"] == eid)
        details = body(client.get(f"{path}/{eid}", headers=headers))
        for row in (listed, details):
            assert (row["series_id"], row["series_type"], row["series_title"]) == (sid, "club", "New name")
    detached = body(client.patch(f"{ADMIN}/events/{eid}", headers=owner, json={"series_id": None}))
    assert (detached["series_type"], detached["series_title"]) == (None, None)

def test_simultaneous_terminal_transitions_serialize_on_parent(api):
    client, owner, _, event = api
    created = body(client.post(f"{ADMIN}/events", headers=owner, json={
        **event, "occurrences": event["occurrences"] * 2,
    }), 201)
    pool = client.app.state.pool
    repository = PostgresEventRepository(pool)
    async def close_dates():
        return await asyncio.gather(*(
            repository.update_occurrence(occurrence_id=date["id"], payload=OccurrenceUpdate(status="completed"))
            for date in created["occurrences"]
        ))
    results = client.portal.call(close_dates)
    assert [row.status for row in results] == ["completed", "completed"]
    assert client.portal.call(pool.fetchval, "SELECT registration_open FROM events WHERE id=$1", created["id"]) is False
