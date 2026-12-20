from datetime import datetime, timedelta, timezone
import importlib.util
from pathlib import Path
import socket
import ssl
import sys
import types
import unittest


def _load_server_health():
    repo_root = Path(__file__).resolve().parents[1]
    script_path = repo_root / "deploy" / "server-health.py"
    spec = importlib.util.spec_from_file_location("server_health_tls_test", script_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not load module spec from {script_path}")

    injected_fcntl = False
    if "fcntl" not in sys.modules and importlib.util.find_spec("fcntl") is None:
        stub = types.ModuleType("fcntl")
        stub.LOCK_EX = 2
        stub.LOCK_NB = 4
        stub.LOCK_UN = 8
        stub.flock = lambda *_args, **_kwargs: None
        sys.modules["fcntl"] = stub
        injected_fcntl = True

    try:
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        if injected_fcntl:
            sys.modules.pop("fcntl", None)


server_health = _load_server_health()


def _format_cert_time(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%b %d %H:%M:%S %Y GMT")


class TestTlsCertificateProbe(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 18, 12, 0, 0, tzinfo=timezone.utc)

    def test_valid_certificate_over_30_days(self):
        not_after_dt = self.now + timedelta(days=45)
        not_after_str = _format_cert_time(not_after_dt)

        res = server_health.tls_certificate_probe(
            hostname="itatmisis.ru",
            warn_days=14,
            now=self.now,
            _fetch_not_after=lambda _h, _p, _t: not_after_str,
        )

        self.assertTrue(res["ok"])
        self.assertEqual(res["message"], "TLS certificate valid")
        self.assertEqual(res["metrics"]["hostname"], "itatmisis.ru")
        self.assertEqual(res["metrics"]["days_remaining"], 45)
        self.assertEqual(res["metrics"]["not_after"], not_after_dt.isoformat())

    def test_expiring_soon_5_days(self):
        not_after_dt = self.now + timedelta(days=5)
        not_after_str = _format_cert_time(not_after_dt)

        res = server_health.tls_certificate_probe(
            hostname="itatmisis.ru",
            warn_days=14,
            now=self.now,
            _fetch_not_after=lambda _h, _p, _t: not_after_str,
        )

        self.assertFalse(res["ok"])
        self.assertEqual(res["message"], "TLS certificate expires in 5d (< 14d)")
        self.assertEqual(res["metrics"]["hostname"], "itatmisis.ru")
        self.assertEqual(res["metrics"]["days_remaining"], 5)
        self.assertEqual(res["metrics"]["not_after"], not_after_dt.isoformat())

    def test_expired_certificate_minus_2_days(self):
        not_after_dt = self.now - timedelta(days=2)
        not_after_str = _format_cert_time(not_after_dt)

        res = server_health.tls_certificate_probe(
            hostname="itatmisis.ru",
            warn_days=14,
            now=self.now,
            _fetch_not_after=lambda _h, _p, _t: not_after_str,
        )

        self.assertFalse(res["ok"])
        self.assertEqual(res["message"], "TLS certificate expired")
        self.assertEqual(res["metrics"]["hostname"], "itatmisis.ru")
        self.assertEqual(res["metrics"]["days_remaining"], -2)
        self.assertEqual(res["metrics"]["not_after"], not_after_dt.isoformat())

    def test_socket_and_ssl_errors(self):
        def _raise_timeout(_h, _p, _t):
            raise socket.timeout("timed out")

        res_timeout = server_health.tls_certificate_probe(
            hostname="itatmisis.ru",
            warn_days=14,
            now=self.now,
            _fetch_not_after=_raise_timeout,
        )
        self.assertFalse(res_timeout["ok"])
        self.assertEqual(res_timeout["metrics"]["hostname"], "itatmisis.ru")
        self.assertEqual(res_timeout["message"], "TLS probe failed: TimeoutError")

        def _raise_ssl(_h, _p, _t):
            raise ssl.SSLCertVerificationError("certificate verify failed")

        res_ssl = server_health.tls_certificate_probe(
            hostname="itatmisis.ru",
            warn_days=14,
            now=self.now,
            _fetch_not_after=_raise_ssl,
        )
        self.assertFalse(res_ssl["ok"])
        self.assertEqual(res_ssl["metrics"]["hostname"], "itatmisis.ru")
        self.assertEqual(
            res_ssl["message"],
            "TLS probe failed: SSLCertVerificationError",
        )


if __name__ == "__main__":
    unittest.main()
