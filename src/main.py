import asyncio
import logging
import os
from bot.main import main
from utils.observability import configure_logging, error_fields


log = logging.getLogger(__name__)

if __name__ == "__main__":
    configure_logging(os.getenv("LOG_LEVEL", "INFO"), service="bot")
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        log.info("event=bot_runtime stage=stop outcome=interrupted")
    except BaseException as error:
        error_type, location = error_fields(error)
        log.critical(
            "event=bot_runtime stage=stop outcome=failure "
            "error_type=%s error_location=%s",
            error_type,
            location,
        )
        raise SystemExit(1) from None
