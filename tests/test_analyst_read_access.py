"""Check the administrative write boundary statically for every registered handler."""

from fastapi.routing import APIRoute

from bot.settings import Settings
from web.app import create_app
from web.dependencies import get_session_user


def test_every_registered_admin_mutation_resolves_the_session_boundary():
    settings = Settings(
        _env_file=None,
        bot_token="123456:TEST",
        bot_name="test",
        postgres_host="localhost",
        postgres_db="test",
        redis_host="localhost",
        secret="test-only-web-secret-long-enough",
    )
    app = create_app(settings=settings, pool=object())
    methods = {"POST", "PUT", "PATCH", "DELETE"}
    expected = {
        (path, method.upper())
        for path, operations in app.openapi()["paths"].items()
        if path.startswith("/api/v1/admin/")
        for method in operations
        if method.upper() in methods
    }

    def endpoints(router):
        for route in router.routes:
            if isinstance(route, APIRoute):
                yield route
            elif hasattr(route, "original_router"):
                # Recent FastAPI versions retain included routers instead of flattening them.
                yield from endpoints(route.original_router)

    def dependencies(node):
        yield node.call
        for child in node.dependencies:
            yield from dependencies(child)

    protected = set()
    for endpoint in endpoints(app.router):
        if not endpoint.path.startswith("/api/v1/admin/"):
            continue
        for method in endpoint.methods & methods:
            assert get_session_user in set(dependencies(endpoint.dependant)), (
                method,
                endpoint.path,
            )
            protected.add((endpoint.path, method))
    assert {method for _, method in protected} == methods
    assert expected <= protected
