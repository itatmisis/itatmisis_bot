import os
from pathlib import Path
import tempfile
import unittest

from scripts.merge_env_defaults import merge
from deploy.install_nginx_community import install


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class DeploymentHelperTests(unittest.TestCase):
    def test_env_merge_preserves_secrets_and_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / ".env"
            defaults = root / "defaults"
            target.write_text("BOT_TOKEN=existing-secret\nAPI_PORT=9000\n", encoding="utf-8")
            target.chmod(0o600)
            defaults.write_text(
                "BOT_TOKEN=must-not-replace\nAPI_PORT=8008\nMINI_APP_ENABLED=false\n",
                encoding="utf-8",
            )

            self.assertEqual(merge(target, defaults), ["MINI_APP_ENABLED"])
            self.assertEqual(merge(target, defaults), [])
            content = target.read_text(encoding="utf-8")
            self.assertIn("BOT_TOKEN=existing-secret", content)
            self.assertIn("API_PORT=9000", content)
            self.assertEqual(content.count("MINI_APP_ENABLED="), 1)
            if os.name != "nt":
                self.assertEqual(target.stat().st_mode & 0o777, 0o600)

    def test_nginx_prefix_does_not_claim_existing_api_or_site_root(self) -> None:
        config = (PROJECT_ROOT / "deploy" / "itam-community-nginx.inc").read_text(
            encoding="utf-8"
        )

        self.assertIn("location ^~ /community/", config)
        self.assertIn("rewrite ^/community(/.*)$ $1 break;", config)
        self.assertNotIn("location /api/", config)
        self.assertNotIn("location / {", config)

    def test_mini_app_html_cannot_return_a_stale_304(self) -> None:
        config = (PROJECT_ROOT / "deploy" / "itam-community-nginx.inc").read_text(
            encoding="utf-8"
        )

        app_location = config.split("location = /community/app/ {", 1)[1].split("\n}", 1)[0]
        self.assertIn('proxy_set_header If-None-Match "";', app_location)
        self.assertIn('proxy_set_header If-Modified-Since "";', app_location)
        self.assertIn("proxy_hide_header ETag;", app_location)
        self.assertIn('add_header Cache-Control "no-store, max-age=0, must-revalidate" always;', app_location)

    def test_v2_directory_redirect_preserves_deep_link_query(self) -> None:
        config = (PROJECT_ROOT / "deploy" / "itam-community-nginx.inc").read_text(
            encoding="utf-8"
        )

        self.assertIn(
            "return 302 /community/app-v2/$is_args$args;",
            config,
        )
        redirect_location = config.split(
            "location = /community/app-v2 {", 1
        )[1].split("\n}", 1)[0]
        self.assertIn('add_header Cache-Control "no-store" always;', redirect_location)

    def test_nginx_installer_is_scoped_and_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "site.conf"
            backup = root / "site.before.conf"
            target.write_text(
                "server {\n"
                "    server_name itatmisis.ru;\n"
                "    client_max_body_size 100m;\n\n"
                "    location /api/ {\n"
                "        proxy_pass http://127.0.0.1:8080;\n"
                "    }\n"
                "}\n",
                encoding="utf-8",
            )

            self.assertTrue(install(target, backup))
            self.assertFalse(install(target, root / "unused-backup"))
            self.assertIn(
                "include /etc/nginx/snippets/itam-community.conf;",
                target.read_text(encoding="utf-8"),
            )
            self.assertNotIn("community", backup.read_text(encoding="utf-8"))

    def test_safe_deploy_requires_backup_and_never_restores_database(self) -> None:
        script = (PROJECT_ROOT / "deploy" / "deploy-community-safe.sh").read_text(
            encoding="utf-8"
        )

        self.assertIn("ITAM_PREDEPLOY_BACKUP", script)
        self.assertIn("scripts/migrate.py --check", script)
        self.assertIn("restoring previous application images", script.lower())
        self.assertNotIn("pg_restore", script)
        self.assertNotIn("dropdb", script)
        self.assertNotIn("stop bot api", script)
        self.assertIn("api_green", script)
        self.assertIn("api_blue", script)
        self.assertIn("ITAM_DEPLOY_BOT", script)
        self.assertIn("verify-community-assets.py", script)

    def test_api_only_deploy_uses_safe_pipeline_and_preserves_bot(self) -> None:
        wrapper = (PROJECT_ROOT / "deploy" / "deploy-community-api-safe.sh").read_text(
            encoding="utf-8"
        )
        script = (PROJECT_ROOT / "deploy" / "deploy-community-safe.sh").read_text(
            encoding="utf-8"
        )

        self.assertIn("ITAM_DEPLOY_BOT=false", wrapper)
        self.assertIn("deploy-community-safe.sh", wrapper)
        self.assertIn("bot_container_after", script)
        self.assertIn("API-only deploy changed the bot container", script)

    def test_nginx_retries_across_blue_green_api_replicas(self) -> None:
        routes = (PROJECT_ROOT / "deploy" / "itam-community-nginx.inc").read_text(
            encoding="utf-8"
        )
        upstream = (PROJECT_ROOT / "deploy" / "itam-community-upstream.conf").read_text(
            encoding="utf-8"
        )
        self.assertIn("proxy_pass http://itam_community_api", routes)
        self.assertIn("proxy_next_upstream_tries 2", routes)
        self.assertIn("127.0.0.1:8008", upstream)
        self.assertIn("127.0.0.1:8009", upstream)

    def test_immutable_assets_do_not_cache_errors_and_allow_cms_iframe(self) -> None:
        config = (PROJECT_ROOT / "deploy" / "itam-community-nginx.inc").read_text(
            encoding="utf-8"
        )
        assets_location = config.split(
            "location ^~ /community/app/assets/ {", 1
        )[1].split("\n}", 1)[0]

        self.assertIn(
            'add_header Cache-Control "public, max-age=31536000, immutable";',
            assets_location,
        )
        self.assertNotIn(
            'add_header Cache-Control "public, max-age=31536000, immutable" always;',
            assets_location,
        )
        self.assertIn(
            'add_header Access-Control-Allow-Origin "*" always;', assets_location
        )

    def test_mutable_asset_aliases_retry_upstream_and_deploy_tracks_phases(self) -> None:
        nginx = (PROJECT_ROOT / "deploy" / "itam-community-nginx.inc").read_text(
            encoding="utf-8"
        )
        for alias in ("index.js", "index.css", "AdminView.js"):
            block = nginx.split(f"location = /community/app/assets/{alias} {{", 1)[1].split("\n}", 1)[0]
            self.assertIn("proxy_next_upstream error timeout http_502 http_503 http_504;", block)
            self.assertIn("proxy_next_upstream_tries 2;", block)

        deploy_script = (PROJECT_ROOT / "deploy" / "deploy-community-safe.sh").read_text(
            encoding="utf-8"
        )
        for marker in (
            "alembic.ini",
            "postgres/alembic",
            "scripts/migrate.py --current",
            "nginx_changed=false",
            "green_changed=false",
            "blue_changed=false",
            "bot_changed=false",
            "restore_nginx_runtime",
            "cleanup_nginx_backups",
        ):
            self.assertIn(marker, deploy_script)


if __name__ == "__main__":
    unittest.main()
