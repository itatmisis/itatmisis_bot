"""Export FastAPI OpenAPI schema to frontend/openapi.json without live DB/Redis."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

# Provide safe dummy defaults only when exporting schema offline
_DEFAULTS = {
    "BOT_TOKEN": "123456:DUMMY_TOKEN_FOR_OPENAPI_EXPORT",
    "BOT_NAME": "itam_openapi_export_bot",
    "SECRET": "dummy-secret-for-openapi-export-only",
    "POSTGRES_HOST": "127.0.0.1",
    "POSTGRES_PORT": "5432",
    "POSTGRES_USER": "itam",
    "POSTGRES_PASSWORD": "dummy_password",
    "POSTGRES_DB": "itam",
    "REDIS_HOST": "127.0.0.1",
    "REDIS_PORT": "6379",
    "WEB_SECRET_KEY": "dummy-secret-key-for-openapi-export-only",
}
for _k, _v in _DEFAULTS.items():
    os.environ.setdefault(_k, _v)


def main() -> None:
    from web.app import create_app

    app = create_app()
    schema = app.openapi()
    seen_ops: dict[str, int] = {}
    for _path, _methods in sorted(schema.get("paths", {}).items()):
        if not isinstance(_methods, dict):
            continue
        for _method, _spec in sorted(_methods.items()):
            if not isinstance(_spec, dict):
                continue
            op_id = _spec.get("operationId")
            if isinstance(op_id, str):
                count = seen_ops.get(op_id, 0) + 1
                seen_ops[op_id] = count
                if count > 1:
                    _spec["operationId"] = f"{op_id}_{count}"
    out_path = ROOT / "frontend" / "openapi.json"
    out_path.write_text(
        json.dumps(schema, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    paths = len(schema.get("paths", {}))
    schemas = len(schema.get("components", {}).get("schemas", {}))
    print(f"Exported {paths} paths and {schemas} schemas to {out_path}")


if __name__ == "__main__":
    main()
