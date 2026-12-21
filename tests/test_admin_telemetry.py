from pathlib import Path

import pytest

from bot.settings import Settings
from community.admin_telemetry import _ADMIN_ENDPOINTS, _ADMIN_PREFIX, validate_admin_action_error
from web.app import create_app


def test_frontend_and_backend_allowlists_match_the_registered_admin_openapi_routes():
    root = Path(__file__).resolve().parents[1]
    source = (root / "frontend/src/admin/errorTelemetry.ts").read_text()
    templates = source.split("const templates = `", 1)[1].split("`", 1)[0].split()
    settings = Settings(
        _env_file=None,
        bot_token="123456:TEST",
        bot_name="test",
        postgres_host="localhost",
        postgres_db="test",
        redis_host="localhost",
        secret="test-only-web-secret-long-enough",
    )
    paths = create_app(settings=settings).openapi()["paths"]
    registered = {path.removeprefix(_ADMIN_PREFIX) for path in paths if path.startswith(_ADMIN_PREFIX)}
    assert set(templates) == _ADMIN_ENDPOINTS == registered


VALID = {
    "section": "attendance",
    "endpoint": "/api/v1/admin/occurrences/{occurrence_id}/scheduled-checkins/{key}",
    "http_status": 422,
}


def test_accepts_registered_template_without_parameter_values():
    validate_admin_action_error(VALID)
    validate_admin_action_error({**VALID, "http_status": None})


@pytest.mark.parametrize(
    "unsafe",
    [
        {"endpoint": "/api/v1/admin/occurrences/123/scheduled-checkins/secret"},
        {"endpoint": VALID["endpoint"] + "?query=secret"},
        {"endpoint": VALID["endpoint"] + "#secret"},
        {"endpoint": "/api/v1/admin/occurrences/{secret}/scheduled-checkins/{key}"},
        {"section": "wrong_section"},
        {"http_status": 200},
        {"http_status": "422"},
        {"http_status": 422.0},
        {"http_status": True},
        {"debug": "secret"},
    ],
)
def test_rejects_noncanonical_admin_error_payload(unsafe):
    with pytest.raises(ValueError):
        validate_admin_action_error({**VALID, **unsafe})
