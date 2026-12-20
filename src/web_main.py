from __future__ import annotations

import os

import uvicorn

from bot.settings import Settings
from utils.observability import configure_logging
from web.app import create_app


def create_production_app():
    # Uvicorn spawns fresh processes: each needs its own safe logger and pool.
    configure_logging(os.getenv("LOG_LEVEL", "INFO"), service="api")
    return create_app()


def main() -> None:
    configure_logging(os.getenv("LOG_LEVEL", "INFO"), service="api")
    settings = Settings()  # type: ignore[call-arg]
    uvicorn.run(
        "web_main:create_production_app",
        factory=True,
        workers=settings.api_workers,
        host=settings.api_host,
        port=settings.api_port,
        proxy_headers=True,
        forwarded_allow_ips=settings.trusted_proxy_networks,
        # The middleware emits the canonical, route-templated access event.
        # Uvicorn's duplicate line contains the raw target and may disclose
        # signed path/query values.
        access_log=False,
        # Preserve the privacy-safe application formatter installed above.
        log_config=None,
        timeout_graceful_shutdown=15,
    )


if __name__ == "__main__":
    main()
