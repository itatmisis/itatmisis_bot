import os
import unittest
from unittest.mock import patch

from pydantic import ValidationError

from bot.settings import Settings


class SettingsTests(unittest.TestCase):
    def test_connection_strings_are_built_from_environment(self) -> None:
        environment = {
            "BOT_TOKEN": "telegram-token",
            "BOT_NAME": "itam-bot",
            "POSTGRES_HOST": "postgres.internal",
            "POSTGRES_DB": "itam",
            "POSTGRES_PASSWORD": "database-password",
            "POSTGRES_PORT": "5544",
            "POSTGRES_USER": "itam",
            "POSTGRES_POOL_MIN_SIZE": "2",
            "POSTGRES_POOL_MAX_SIZE": "12",
            "POSTGRES_COMMAND_TIMEOUT": "45",
            "REDIS_HOST": "redis.internal",
            "REDIS_PASSWORD": "redis password/with:symbols",
            "REDIS_PORT": "6380",
            "FSM_STATE_TTL_SECONDS": "7200",
            "FSM_DATA_TTL_SECONDS": "3600",
            "SCHEDULER_POLL_INTERVAL": "2.5",
            "SCHEDULER_MAX_ATTEMPTS": "7",
            "SCHEDULER_CONCURRENCY": "6",
            "SCHEDULER_STALE_AFTER_SECONDS": "1800",
            "BROADCAST_CONCURRENCY": "8",
            "BROADCAST_RATE_LIMIT": "15",
            "BROADCAST_DELIVERY_MAX_ATTEMPTS": "4",
            "APP_TIMEZONE": "Europe/Moscow",
            "SECRET": "application-secret",
        }

        with patch.dict(os.environ, environment, clear=True):
            settings = Settings(_env_file=None)

        self.assertEqual(
            settings.build_postgres_dsn(),
            "postgresql://itam:database-password@postgres.internal:5544/itam",
        )
        self.assertEqual(
            settings.redis_dsn(),
            "redis://:redis%20password%2Fwith%3Asymbols@redis.internal:6380/0",
        )
        self.assertEqual(settings.bot_token.get_secret_value(), "telegram-token")
        self.assertEqual(settings.postgres_pool_min_size, 2)
        self.assertEqual(settings.postgres_pool_max_size, 12)
        self.assertEqual(settings.postgres_command_timeout, 45)
        self.assertEqual(settings.fsm_state_ttl_seconds, 7200)
        self.assertEqual(settings.fsm_data_ttl_seconds, 3600)
        self.assertEqual(settings.scheduler_poll_interval, 2.5)
        self.assertEqual(settings.scheduler_max_attempts, 7)
        self.assertEqual(settings.scheduler_concurrency, 6)
        self.assertEqual(settings.scheduler_stale_after_seconds, 1800)
        self.assertEqual(settings.broadcast_concurrency, 8)
        self.assertEqual(settings.broadcast_rate_limit, 15)
        self.assertEqual(settings.broadcast_delivery_max_attempts, 4)

    def test_production_requires_a_separate_runtime_database_role(self) -> None:
        base = {
            "bot_token": "telegram-token",
            "bot_name": "itam-bot",
            "postgres_host": "postgres.internal",
            "postgres_db": "itam",
            "postgres_password": "admin-password",
            "postgres_user": "itam-admin",
            "redis_host": "redis.internal",
            "secret": "application-secret",
            "app_environment": "production",
        }
        with self.assertRaises(ValidationError):
            Settings(_env_file=None, **base)
        settings = Settings(
            _env_file=None,
            **base,
            postgres_runtime_user="itam-runtime",
            postgres_runtime_password="runtime-password",
        )
        self.assertEqual(settings.database_user(), "itam-runtime")
        self.assertEqual(settings.database_password(), "runtime-password")


if __name__ == "__main__":
    unittest.main()
