#!/usr/bin/env python3
"""Deploy explicit Info images after preserving and checking their assets.

Resolved Compose configurations contain secrets. Keep them in private backups,
never in stdout, command arguments, or an application image build context.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys


APPLICATION_SERVICES = tuple(f"{kind}_{color}" for color in ("green", "blue") for kind in ("frontend", "backend"))
RELEASE_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,80}$")


class DeploymentError(RuntimeError):
    pass


def command(arguments, *, timeout=240):
    """Compose errors may contain environment data; never echo process output."""
    try:
        completed = subprocess.run(arguments, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise DeploymentError(f"Deployment command failed ({type(error).__name__})") from None
    if completed.returncode:
        raise DeploymentError(f"Deployment command failed (exit {completed.returncode})")
    return completed.stdout.strip()


def private_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8") as stream:
        os.chmod(temporary, 0o600)
        json.dump(value, stream, indent=2)
        stream.write("\n")
    temporary.replace(path)


def configured_environment(service):
    environment = service.get("environment", {})
    if isinstance(environment, list):
        environment = dict(entry.split("=", 1) for entry in environment)
    return {key: "" if value is None else str(value) for key, value in environment.items()}


class InfoDeployment:
    def __init__(self, args, run=command):
        self.args = args
        self.run = run
        self.script_dir = Path(__file__).resolve().parent
        self.project = Path(args.project_dir).resolve()
        self.base_file = self.project / "docker-compose.yml"
        self.override_file = self.project / "docker-compose.override.yml"
        self.source_files = [self.base_file]
        if self.override_file.exists():
            self.source_files.append(self.override_file)
        self.source_bytes = {path: path.read_bytes() for path in self.source_files}
        # Production uses a JSON override. Reject unsupported syntax before
        # mutation rather than rewriting unrelated YAML settings.
        try:
            self.original_override = json.loads(self.override_file.read_text()) if self.override_file.exists() else {}
        except ValueError:
            raise DeploymentError("The image-pin override must use JSON syntax before this deployment can proceed") from None
        self.compose_base = ["docker", "compose", "--project-directory", str(self.project)]
        for path in self.source_files:
            self.compose_base.extend(["-f", str(path)])
        self.config = json.loads(self.run(self.compose_base + ["config", "--format", "json"]))
        self.project_name = self.config.get("name")
        if not self.project_name:
            raise DeploymentError("Compose project name is missing")
        self.compose_base.extend(["--project-name", self.project_name])
        self.runtime = {}
        self.targeted = [f"frontend_{color}" for color in ("green", "blue")]
        if args.backend_image:
            self.targeted.extend(f"backend_{color}" for color in ("green", "blue"))
        self.changed = False
        self.backup = None

    def inspect_image(self, reference):
        return json.loads(self.run(["docker", "image", "inspect", reference]))[0]

    def prepare(self):
        if not RELEASE_PATTERN.fullmatch(self.args.release_id):
            raise DeploymentError("Release ID may contain only letters, digits, dots, underscores and hyphens")
        for service in APPLICATION_SERVICES:
            ids = self.run(self.compose_base + ["ps", "-q", service]).splitlines()
            if len(ids) != 1:
                raise DeploymentError(f"Expected exactly one running {service} container")
            runtime = json.loads(self.run(["docker", "inspect", ids[0]]))[0]
            if not runtime.get("State", {}).get("Running"):
                raise DeploymentError(f"{service} is not running")
            expected = self.config["services"][service]
            environment = dict(value.split("=", 1) for value in runtime["Config"].get("Env", []))
            original_image = self.inspect_image(expected["image"])
            desired = dict(value.split("=", 1) for value in original_image.get("Config", {}).get("Env", []))
            desired.update(configured_environment(expected))
            mismatches = sorted(key for key in desired.keys() | environment.keys() if environment.get(key) != desired.get(key))
            if mismatches:
                raise DeploymentError(f"Configured environment differs from {service}: " + ", ".join(mismatches))
            if original_image["Id"] != runtime["Image"]:
                raise DeploymentError(f"Configured image differs from running {service}; synchronize image pins first")
            self.runtime[service] = runtime
        frontend = self.inspect_image(self.args.frontend_image)
        self.frontend_id = frontend["Id"]
        if not frontend.get("Config", {}).get("User") or frontend["Config"]["User"] in ("root", "0", "0:0"):
            raise DeploymentError("Frontend candidate must retain a non-root runtime user")
        if any(frontend["Config"]["User"] != self.runtime[f"frontend_{color}"]["Config"].get("User") for color in ("green", "blue")):
            raise DeploymentError("Frontend candidate changes its runtime user")
        metadata_script = (
            'const fs=require("fs");'
            'const x=JSON.parse(fs.readFileSync("/app/.next/required-server-files.json","utf8"));'
            'console.log(JSON.stringify({deploymentId:x.config.deploymentId||""}));'
        )
        metadata = json.loads(self.run([
            "docker", "run", "--rm", "--network=none", "--read-only",
            "--cap-drop=ALL", "--security-opt=no-new-privileges:true", "--entrypoint", "node",
            self.frontend_id, "-e", metadata_script,
        ]))
        if metadata.get("deploymentId") != self.args.release_id:
            raise DeploymentError("Candidate deploymentId does not match the release ID; rebuild it before deployment")
        self.backend_id = self.inspect_image(self.args.backend_image)["Id"] if self.args.backend_image else None
        if self.backend_id:
            image = self.inspect_image(self.backend_id)
            if image.get("Config", {}).get("User") != self.runtime["backend_blue"]["Config"].get("User"):
                raise DeploymentError("Backend candidate changes its runtime user")

    def resolved_compose(self, path):
        return ["docker", "compose", "--project-directory", str(self.project), "--project-name", self.project_name, "-f", str(path)]

    def save_plan(self):
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        self.backup = Path(self.args.backup_root) / f"info-deploy-{stamp}"
        self.backup.mkdir(parents=True, mode=0o700)
        rollback = deepcopy(self.config)
        candidate = deepcopy(self.config)
        for service, runtime in self.runtime.items():
            for config in (rollback, candidate):
                config["services"][service]["image"] = runtime["Image"]
                config["services"][service]["pull_policy"] = "never"
                config["services"][service].pop("build", None)
        for service in self.targeted:
            candidate["services"][service]["image"] = self.frontend_id if service.startswith("frontend") else self.backend_id
        self.rollback_file = self.backup / "rollback.json"
        self.candidate_file = self.backup / "candidate.json"
        private_json(self.rollback_file, rollback)
        private_json(self.candidate_file, candidate)
        for path, content in self.source_bytes.items():
            target = self.backup / (path.name + ".before")
            target.write_bytes(content)
            target.chmod(0o600)

    def export_assets(self):
        images = {self.runtime[f"frontend_{color}"]["Image"] for color in ("green", "blue")}
        images.add(self.frontend_id)
        for image in sorted(images):
            self.run([sys.executable, str(self.script_dir / "preserve-static-assets.py"), "info", image], timeout=180)

    def reload_nginx(self, compose):
        self.run(compose + ["exec", "-T", "nginx", "nginx", "-t"])
        self.run(compose + ["exec", "-T", "nginx", "nginx", "-s", "reload"])

    def rollout(self, path):
        compose = self.resolved_compose(path)
        for color in ("green", "blue"):
            services = [service for service in self.targeted if service.endswith("_" + color)]
            # A failed compose up may have already replaced a container.
            self.changed = True
            self.run(compose + ["up", "-d", "--no-deps", "--no-build", "--pull", "never", "--force-recreate", *services])
            self.run(compose + ["up", "-d", "--no-deps", "--no-build", "--pull", "never", "--wait", "--wait-timeout", "180", *services])
            self.reload_nginx(compose)

    def verify(self, *, require_release):
        arguments = [sys.executable, str(self.script_dir / "verify-info-assets.py"), "--url", self.args.url, "--json"]
        if require_release:
            arguments.extend(["--require-deployment-id", self.args.release_id])
        self.run(arguments, timeout=90)

    def persist_pins(self):
        if any(path.read_bytes() != content for path, content in self.source_bytes.items()):
            raise DeploymentError("Compose source changed during deployment; image pins were not replaced")
        if self.override_file not in self.source_bytes and self.override_file.exists():
            raise DeploymentError("An image override appeared during deployment")
        override = deepcopy(self.original_override)
        for service in self.targeted:
            settings = override.setdefault("services", {}).setdefault(service, {})
            settings["image"] = self.frontend_id if service.startswith("frontend") else self.backend_id
            settings["pull_policy"] = "never"
        private_json(self.override_file, override)

    def deploy(self):
        self.prepare()
        if self.args.preflight:
            print("Preflight passed: runtime configuration matches, candidate deploymentId is valid; no replicas changed")
            return
        self.save_plan()
        self.export_assets()
        try:
            self.rollout(self.candidate_file)
            self.verify(require_release=True)
            self.persist_pins()
        except BaseException as failure:
            if self.changed:
                try:
                    self.rollout(self.rollback_file)
                    self.verify(require_release=False)
                except BaseException:
                    raise DeploymentError(f"Deployment and rollback verification failed; private recovery config: {self.rollback_file}") from None
                raise DeploymentError("Deployment failed; actual previous images restored and public assets verified") from None
            raise failure
        print(f"Info release {self.args.release_id} is healthy; assets verified and image pins saved")
        print(f"Private recovery configuration: {self.rollback_file}")


def parser():
    default_project = Path("/opt/projects/info.itatmisis.ru")
    if not default_project.exists():
        default_project = Path(__file__).resolve().parents[1] / "info-site"
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument("--frontend-image", required=True)
    result.add_argument("--backend-image", help="Omit to retain current backend containers")
    result.add_argument("--release-id", required=True)
    result.add_argument("--project-dir", default=os.environ.get("ITAM_INFO_PROJECT_DIR", str(default_project)))
    result.add_argument("--url", default=os.environ.get("ITAM_INFO_SMOKE_URL", "https://info.itatmisis.ru"))
    result.add_argument("--backup-root", default="/var/backups/server-apps")
    result.add_argument("--preflight", "--dry-run", action="store_true")
    return result


def main():
    os.umask(0o077)
    args = parser().parse_args()
    def interrupted(signum, frame):
        raise DeploymentError("Deployment interrupted")
    signal.signal(signal.SIGTERM, interrupted)
    lock_path = Path(os.environ.get("ITAM_DEPLOY_LOCK_FILE", "/run/lock/itam-maintenance.lock"))
    try:
        with lock_path.open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise DeploymentError("Another ITAM deployment or maintenance operation is active") from None
            InfoDeployment(args).deploy()
    except (DeploymentError, OSError, ValueError, KeyError) as error:
        # Unexpected data exceptions can contain a decoded environment value.
        print(str(error) if isinstance(error, DeploymentError) else type(error).__name__, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
