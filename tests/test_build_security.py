import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class BuildSecurityTests(unittest.TestCase):
    def test_environment_files_are_excluded_from_build_context(self) -> None:
        patterns = (PROJECT_ROOT / ".dockerignore").read_text(encoding="utf-8")

        self.assertIn(".env\n", patterns)
        self.assertIn(".env.*\n", patterns)
        self.assertIn("integration_tests/\n", patterns)

    def test_runtime_image_copies_only_runtime_directories(self) -> None:
        dockerfile = (PROJECT_ROOT / "docker" / "Dockerfile").read_text(
            encoding="utf-8"
        )

        self.assertNotIn("COPY . /code", dockerfile)
        self.assertIn("COPY src /code/src", dockerfile)
        self.assertIn("COPY translations /code/translations", dockerfile)
        self.assertIn("COPY scripts /code/scripts", dockerfile)
        self.assertIn("COPY postgres/migrations /code/postgres/migrations", dockerfile)
        self.assertIn(
            "COPY --from=frontend-build /frontend/dist /code/frontend/dist",
            dockerfile,
        )
        self.assertIn("requirements/production.txt", dockerfile)
        self.assertIn("ARG VITE_BASE_PATH=/app/", dockerfile)
        self.assertIn("ARG VITE_API_BASE_URL=", dockerfile)
        self.assertNotIn("requirements/dev.txt", dockerfile)

    def test_database_dsn_is_not_printed_on_startup(self) -> None:
        main_source = (PROJECT_ROOT / "src" / "bot" / "main.py").read_text(
            encoding="utf-8"
        )

        self.assertNotIn("print(settings.build_postgres_dsn())", main_source)

    def test_bot_uses_async_database_pool(self) -> None:
        main_source = (PROJECT_ROOT / "src" / "bot" / "main.py").read_text(
            encoding="utf-8"
        )

        self.assertIn("await asyncpg.create_pool", main_source)
        self.assertNotIn("psycopg2.connect", main_source)

    def test_bot_uses_current_aiogram_default_properties_api(self) -> None:
        main_source = (PROJECT_ROOT / "src" / "bot" / "main.py").read_text(
            encoding="utf-8"
        )

        self.assertIn("DefaultBotProperties(parse_mode=ParseMode.HTML)", main_source)
        self.assertNotIn("Bot(settings.bot_token.get_secret_value(), parse_mode=", main_source)

    def test_mini_app_allows_only_telegram_as_external_frame_ancestor(self) -> None:
        app_source = (PROJECT_ROOT / "src" / "web" / "app.py").read_text(
            encoding="utf-8"
        )

        self.assertIn("frame-ancestors 'self' https://web.telegram.org", app_source)
        self.assertNotIn('response.headers["X-Frame-Options"]', app_source)


if __name__ == "__main__":
    unittest.main()
