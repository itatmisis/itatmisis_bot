#!/usr/bin/env python3
"""Keep immutable frontend files available across rolling deployments."""
import argparse
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
from urllib.parse import unquote, urlsplit

MUTABLE_ALIASES = {"index.js", "index.css", "AdminView.js"}


class _AssetReferenceParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.references: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]):
        attribute = "src" if tag == "script" else "href" if tag == "link" else None
        if attribute is None:
            return
        for name, value in attrs:
            if name == attribute and value:
                self.references.append(value)


def referenced_assets(index_html: str) -> list[str]:
    """Return safe relative asset paths referenced by a built Vite index."""
    parser = _AssetReferenceParser()
    parser.feed(index_html)
    references: list[str] = []
    for reference in parser.references:
        path = unquote(urlsplit(reference).path)
        marker = "/assets/"
        if marker not in path:
            continue
        relative = path.split(marker, 1)[1]
        candidate = Path(relative)
        if not relative or candidate.is_absolute() or ".." in candidate.parts:
            raise ValueError(f"Unsafe asset reference in index: {reference}")
        references.append(candidate.as_posix())
    return sorted(set(references))


def verify_index_assets(index_html: str, assets: Path) -> list[str]:
    references = referenced_assets(index_html)
    if not references:
        raise ValueError("Built frontend index does not reference any assets")
    missing = [reference for reference in references if not (assets / reference).is_file()]
    if missing:
        raise ValueError("Frontend index references missing assets: " + ", ".join(missing))
    return references


def merge_assets(source: Path, root: Path, release: str, *, community: bool):
    assets = root / "assets"
    manifests = root / "manifests"
    assets.mkdir(parents=True, exist_ok=True)
    root.chmod(0o755)
    assets.chmod(0o755)
    manifests.mkdir(parents=True, exist_ok=True)
    entries = []
    # Validate all collisions before copying anything. Same hashed name with
    # different bytes is a release error, never an overwrite of old clients.
    for path in source.rglob("*"):
        if path.is_symlink():
            raise ValueError("Static release contains a symbolic link")
        if not path.is_file():
            continue
        relative = path.relative_to(source)
        if community and relative.as_posix() in MUTABLE_ALIASES:
            continue
        target = assets / relative
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if target.exists() and hashlib.sha256(target.read_bytes()).hexdigest() != digest:
            raise ValueError(f"Immutable asset collision: {relative}")
        entries.append((path, target, relative.as_posix()))
    if not entries:
        raise ValueError("Empty static release")
    for path, target, _ in entries:
        target.parent.mkdir(parents=True, exist_ok=True)
        for directory in [target.parent, *target.parent.parents]:
            if directory == assets:
                break
            directory.chmod(0o755)
        if not target.exists():
            temporary = target.with_name(target.name + ".new")
            shutil.copyfile(path, temporary)
            temporary.chmod(0o644)
            temporary.replace(target)
    identifier = hashlib.sha256(release.encode()).hexdigest()[:24]
    manifest = manifests / (identifier + ".json")
    data = {"release": release, "last_used": time.time(), "files": [r for _, _, r in entries]}
    temporary = manifest.with_suffix(".tmp")
    temporary.write_text(json.dumps(data), encoding="utf-8")
    temporary.replace(manifest)
    # Keep all versions for 30 days, and at least the five most recently used
    # releases. Re-exporting the currently deployed images refreshes retention.
    saved = sorted(((p, json.loads(p.read_text())) for p in manifests.glob("*.json")), key=lambda x: x[1]["last_used"], reverse=True)
    kept = [v for i, (_, v) in enumerate(saved) if i < 5 or time.time() - v["last_used"] < 30 * 86400]
    protected = {name for v in kept for name in v["files"]}
    for i, (path, value) in enumerate(saved):
        if i < 5 or time.time() - value["last_used"] < 30 * 86400:
            continue
        for name in value["files"]:
            candidate = assets / name
            if name not in protected and candidate.is_relative_to(assets) and ".." not in Path(name).parts:
                candidate.unlink(missing_ok=True)
        path.unlink()
    return len(entries)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("kind", choices=["community", "info"])
    parser.add_argument("image")
    parser.add_argument("--root", default="/var/lib/itam-static")
    args = parser.parse_args()
    Path(args.root).mkdir(parents=True, exist_ok=True)
    Path(args.root).chmod(0o755)
    source = "/code/frontend/dist/assets" if args.kind == "community" else "/app/.next/static"
    image_id = subprocess.check_output(["docker", "image", "inspect", "--format", "{{.Id}}", args.image], text=True).strip()
    container = subprocess.check_output(["docker", "create", "--label", "itam.temporary=static-export", image_id], text=True).strip()
    try:
        with tempfile.TemporaryDirectory(prefix="itam-static-") as directory:
            export = Path(directory)
            subprocess.run(["docker", "cp", f"{container}:{source}/.", directory], check=True, stdout=subprocess.DEVNULL)
            index_html = None
            if args.kind == "community":
                index_path = export / "index.html"
                subprocess.run(
                    ["docker", "cp", f"{container}:/code/frontend/dist/index.html", str(index_path)],
                    check=True,
                    stdout=subprocess.DEVNULL,
                )
                index_html = index_path.read_text(encoding="utf-8")
                index_path.unlink()
                verify_index_assets(index_html, export)
            output = Path(args.root) / args.kind
            count = merge_assets(export, output, image_id, community=args.kind == "community")
            references = verify_index_assets(index_html, output / "assets") if index_html else []
            suffix = f"; validated {len(references)} index references" if references else ""
            print(f"Preserved {count} {args.kind} assets for {image_id}{suffix}")
    finally:
        subprocess.run(["docker", "rm", "-v", container], check=True, stdout=subprocess.DEVNULL)


if __name__ == "__main__":
    main()
