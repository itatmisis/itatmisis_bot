from __future__ import annotations

import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from alembic.script import ScriptDirectory

from scripts import migrate


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _load_baseline_module():
    path = PROJECT_ROOT / "postgres" / "alembic" / "versions" / "0064_baseline_schema.py"
    spec = importlib.util.spec_from_file_location("itam_alembic_baseline", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class AlembicMigrationUnitTests(unittest.TestCase):
    def test_alembic_script_directory_has_single_head_at_baseline(self) -> None:
        cfg = migrate.build_alembic_config()
        script = ScriptDirectory.from_config(cfg)
        heads = script.get_heads()
        self.assertEqual(len(heads), 1)
        self.assertIn(migrate.BASELINE_REVISION, [r.revision for r in script.walk_revisions()])

    def test_baseline_discovers_all_64_legacy_sql_migrations(self) -> None:
        baseline = _load_baseline_module()
        files = baseline.discover_baseline_sql_files()
        self.assertEqual(len(files), 64)
        self.assertEqual(files[0].name, "0001_initial_schema.sql")
        self.assertEqual(files[-1].name, "0064_feedback_recommendation.sql")

    def test_baseline_downgrade_raises_guardrail_error(self) -> None:
        baseline = _load_baseline_module()
        with self.assertRaises(NotImplementedError):
            baseline.downgrade()

    def test_build_database_url_escapes_special_password_characters(self) -> None:
        env = {
            "POSTGRES_HOST": "db.internal",
            "POSTGRES_PORT": "5433",
            "POSTGRES_DB": "itam_prod",
            "POSTGRES_USER": "itam_user",
            "POSTGRES_PASSWORD": "p@ss:w/ord#1%2",
        }
        with patch.dict("os.environ", env, clear=False):
            url = migrate.build_database_url()
        self.assertEqual(url.drivername, "postgresql+psycopg2")
        self.assertEqual(url.host, "db.internal")
        self.assertEqual(url.port, 5433)
        self.assertEqual(url.database, "itam_prod")
        self.assertEqual(url.password, "p@ss:w/ord#1%2")

    def test_pending_revisions_tracks_base_to_head(self) -> None:
        cfg = migrate.build_alembic_config()
        self.assertEqual(migrate._pending_revisions(cfg, set()), [migrate.BASELINE_REVISION])
        self.assertEqual(migrate._pending_revisions(cfg, {migrate.BASELINE_REVISION}), [])

    def test_pending_revisions_with_chained_revision(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            versions = root / "versions"
            versions.mkdir()
            (versions / "0001_a.py").write_text(
                'revision = "rev_a"\ndown_revision = None\ndef upgrade(): pass\ndef downgrade(): pass\n',
                encoding="utf-8",
            )
            (versions / "0002_b.py").write_text(
                'revision = "rev_b"\ndown_revision = "rev_a"\ndef upgrade(): pass\ndef downgrade(): pass\n',
                encoding="utf-8",
            )
            cfg = migrate.build_alembic_config(script_location=root)
            self.assertEqual(migrate._pending_revisions(cfg, set()), ["rev_a", "rev_b"])
            self.assertEqual(migrate._pending_revisions(cfg, {"rev_a"}), ["rev_b"])
            self.assertEqual(migrate._pending_revisions(cfg, {"rev_b"}), [])

    def test_dockerfile_includes_alembic_config_and_scripts(self) -> None:
        dockerfile = (PROJECT_ROOT / "docker" / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn("COPY alembic.ini /code/alembic.ini", dockerfile)
        self.assertIn("COPY postgres/alembic /code/postgres/alembic", dockerfile)
        self.assertIn("COPY postgres/migrations /code/postgres/migrations", dockerfile)

    def test_production_constraints_pin_alembic_stack(self) -> None:
        constraints = (
            PROJECT_ROOT / "requirements" / "production-constraints.txt"
        ).read_text(encoding="utf-8")
        for pkg in ("alembic==", "SQLAlchemy==", "Mako==", "MarkupSafe=="):
            self.assertIn(pkg, constraints)


if __name__ == "__main__":
    unittest.main()
