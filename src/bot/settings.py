from urllib.parse import quote

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """
    Класс настроек приложения.

    Загружает настройки из переменных окружения и .env файла.

    Attributes:
        bot_token: Токен Telegram бота
        bot_name: Имя бота
        use_webhook: Использовать ли webhook вместо long polling
        postgres_host: Хост базы данных PostgreSQL
        postgres_db: Имя базы данных
        postgres_password: Пароль базы данных
        postgres_port: Порт базы данных (по умолчанию 5432)
        postgres_user: Пользователь базы данных
        redis_host: Хост Redis
        redis_port: Порт Redis (по умолчанию 6379)
        secret: Секретный ключ для шифрования
    """

    model_config = SettingsConfigDict(env_file_encoding="utf-8", env_file=".env")

    bot_token: SecretStr
    bot_name: str
    use_webhook: bool = False
    telegram_api_proxy_url: str = ""
    telegram_api_proxy_secret: SecretStr = SecretStr("")
    telegram_api_relay_port: int | None = Field(default=None, ge=1, le=65535)

    postgres_host: str
    postgres_db: str
    postgres_password: SecretStr = SecretStr("")
    postgres_runtime_user: str = ""
    postgres_runtime_password: SecretStr = SecretStr("")
    postgres_port: int = 5432
    postgres_user: str = ""
    postgres_pool_min_size: int = 1
    postgres_pool_max_size: int = 10
    postgres_command_timeout: float = 30.0
    api_database_acquire_timeout: float = Field(default=5.0, gt=0, le=10)
    api_database_command_timeout: float = Field(default=5.0, gt=0, le=30)
    api_database_lock_timeout: float = Field(default=1.0, gt=0, le=10)
    api_request_timeout: float = Field(default=10.0, gt=0, lt=12)
    api_readiness_timeout: float = Field(default=1.0, gt=0, le=5)
    api_max_inflight: int = Field(default=3000, ge=1, le=10_000)
    api_auth_max_inflight: int = Field(default=20, ge=1, le=500)
    api_execution_max_inflight: int = Field(default=40, ge=1, le=1000)
    redis_host: str
    redis_port: int = 6379
    redis_password: SecretStr = SecretStr("")
    fsm_state_ttl_seconds: int = Field(default=86400, ge=60)
    fsm_data_ttl_seconds: int = Field(default=86400, ge=60)
    scheduler_poll_interval: float = Field(default=1.0, gt=0)
    scheduler_max_attempts: int = Field(default=5, ge=1)
    scheduler_concurrency: int = Field(default=4, ge=1, le=32)
    scheduler_stale_after_seconds: float = Field(default=3600.0, ge=60)
    broadcast_concurrency: int = Field(default=10, ge=1, le=30)
    broadcast_rate_limit: float = Field(default=20.0, gt=0, le=30)
    broadcast_delivery_max_attempts: int = Field(default=3, ge=1, le=10)
    app_timezone: str = "Europe/Moscow"
    app_environment: str = "development"
    log_level: str = Field(
        default="INFO",
        pattern=r"^(DEBUG|INFO|WARNING|ERROR|CRITICAL)$",
    )
    api_host: str = "0.0.0.0"
    api_port: int = Field(default=8000, ge=1, le=65535)
    api_workers: int = Field(default=1, ge=1, le=4)
    http_slow_request_ms: int = Field(default=1000, ge=100, le=60_000)
    mini_app_url: str = "http://localhost:5173/app/"
    mini_app_enabled: bool = False
    mini_app_short_name: str = Field(
        default="",
        pattern=r"^$|^[A-Za-z0-9_]{3,30}$",
    )
    web_auth_max_age_seconds: int = Field(default=600, ge=60, le=3600)
    web_session_ttl_seconds: int = Field(default=3600, ge=300, le=86400)
    qr_challenge_ttl_seconds: int = Field(default=45, ge=5, le=60)
    qr_challenge_grace_seconds: int = Field(default=15, ge=0, le=30)
    qr_session_max_seconds: int = Field(default=14400, ge=300, le=86400)
    cors_allowed_origins: str = "http://localhost:5173"
    trusted_proxy_networks: str = "127.0.0.0/8,::1/128"
    cms_service_token: SecretStr = SecretStr("")
    cms_service_actor_id: int = Field(default=0, ge=0)
    media_upload_dir: str = "data/uploads"
    academic_credit_dir: str = "data/academic-credit"
    media_public_base_url: str = "http://localhost:8000/uploads"
    media_max_image_bytes: int = Field(default=8 * 1024 * 1024, ge=1024, le=16 * 1024 * 1024)
    community_owner_ids: str = ""
    short_links_enabled: bool = False
    shlink_base_url: str = "https://l.itatmisis.ru"
    shlink_api_key: SecretStr = SecretStr("")
    short_link_platform_chat_id: int = Field(default=0, le=0)
    short_link_community_id: int = Field(default=1, ge=1)
    short_link_timeout_seconds: float = Field(default=8.0, gt=0, le=30)
    feature_leaderboard_enabled: bool = True
    feature_bonus_points_enabled: bool = True
    feature_manual_checkin_enabled: bool = True
    feature_limited_applications_enabled: bool = True
    feature_analytics_enabled: bool = True

    secret: str

    @model_validator(mode="after")
    def require_short_link_credentials(self) -> "Settings":
        if self.short_links_enabled:
            from urllib.parse import urlsplit

            parsed = urlsplit(self.shlink_base_url)
            if (
                parsed.scheme not in {"http", "https"}
                or not parsed.hostname
                or parsed.username is not None
                or parsed.password is not None
                or parsed.query
                or parsed.fragment
                or not self.shlink_api_key.get_secret_value().strip()
            ):
                raise ValueError(
                    "SHORT_LINKS_ENABLED requires SHLINK_BASE_URL and SHLINK_API_KEY"
                )
        return self

    @model_validator(mode="after")
    def require_least_privilege_database_role(self) -> "Settings":
        if self.app_environment.lower() != "production":
            return self
        runtime_password = self.postgres_runtime_password.get_secret_value()
        if not self.postgres_runtime_user or not runtime_password:
            raise ValueError(
                "production requires POSTGRES_RUNTIME_USER and "
                "POSTGRES_RUNTIME_PASSWORD"
            )
        if self.postgres_runtime_user == self.postgres_user:
            raise ValueError("production runtime database user must be separate")
        return self

    def build_postgres_dsn(self) -> str:
        """
        Создает строку подключения к PostgreSQL.

        Returns:
            str: Строка подключения в формате postgresql://user:password@host:port/dbname
        """
        return (
            "postgresql://"
            f"{self.database_user()}:{self.database_password()}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    def database_user(self) -> str:
        return self.postgres_runtime_user or self.postgres_user

    def database_password(self) -> str:
        return (
            self.postgres_runtime_password.get_secret_value()
            or self.postgres_password.get_secret_value()
        )

    def redis_dsn(self) -> str:
        """
        Создает строку подключения к Redis.

        Returns:
            str: Строка подключения в формате redis://host:port/0
        """
        password = self.redis_password.get_secret_value()
        credentials = f":{quote(password, safe='')}@" if password else ""
        return f"redis://{credentials}{self.redis_host}:{self.redis_port}/0"

    def allowed_origins(self) -> list[str]:
        return [
            origin.strip()
            for origin in self.cors_allowed_origins.split(",")
            if origin.strip()
        ]

    def owner_ids(self) -> set[int]:
        values: set[int] = set()
        for raw_value in self.community_owner_ids.split(","):
            value = raw_value.strip()
            if not value:
                continue
            parsed = int(value)
            if parsed <= 0:
                raise ValueError(
                    "COMMUNITY_OWNER_IDS must contain positive Telegram IDs"
                )
            values.add(parsed)
        return values

    def trusted_proxies(self) -> list[str]:
        return [
            network.strip()
            for network in self.trusted_proxy_networks.split(",")
            if network.strip()
        ]

    def cms_actor_id(self) -> int:
        if self.cms_service_actor_id > 0:
            return self.cms_service_actor_id
        owners = self.owner_ids()
        return min(owners) if owners else 0
