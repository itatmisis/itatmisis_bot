#!/usr/bin/env python3
"""Verify that every frontend asset referenced by the public Mini App is served."""
import argparse
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from urllib.parse import urljoin
from urllib.request import Request, urlopen


def load_asset_helper():
    path = Path(__file__).with_name("preserve-static-assets.py")
    spec = spec_from_file_location("itam_static_assets", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load asset helper: {path}")
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def fetch(url: str) -> tuple[bytes, str]:
    request = Request(url, headers={"User-Agent": "itam-deploy-smoke/1.0"})
    with urlopen(request, timeout=15) as response:
        return response.read(), response.headers.get_content_type()


def verify(url: str) -> list[str]:
    helper = load_asset_helper()
    body, content_type = fetch(url)
    if content_type != "text/html":
        raise RuntimeError(f"Mini App returned unexpected content type: {content_type}")
    references = helper.referenced_assets(body.decode("utf-8"))
    if not references:
        raise RuntimeError("Mini App HTML does not reference any frontend assets")
    base = urljoin(url if url.endswith("/") else url + "/", "assets/")
    for reference in references:
        _, asset_type = fetch(urljoin(base, reference))
        if reference.endswith(".js") and asset_type not in {"application/javascript", "text/javascript"}:
            raise RuntimeError(f"JavaScript asset has unexpected content type: {reference}: {asset_type}")
        if reference.endswith(".css") and asset_type != "text/css":
            raise RuntimeError(f"CSS asset has unexpected content type: {reference}: {asset_type}")
    support_scripts = ["boot-recovery.js", "telegram-bootstrap.js", "telegram-web-app.js"]
    for script in support_scripts:
        _, asset_type = fetch(urljoin(url if url.endswith("/") else url + "/", script))
        if asset_type not in {"application/javascript", "text/javascript"}:
            raise RuntimeError(f"Support script has unexpected content type: {script}: {asset_type}")
    return [*references, *support_scripts]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("url", nargs="?", default="https://itatmisis.ru/community/app/")
    args = parser.parse_args()
    references = verify(args.url)
    print(f"Verified {len(references)} public Mini App assets")


if __name__ == "__main__":
    main()
