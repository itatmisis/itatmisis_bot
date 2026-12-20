#!/usr/bin/env python3
"""Deploy the tested scheduler patch over each exact live backend image."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time


def run(args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("environment", choices=["dev", "prod"])
    parser.add_argument("source", type=Path)
    parser.add_argument("--root", type=Path, default=Path("/opt/itam-infra/teamfinder"))
    args = parser.parse_args()
    name = f"teamfinder-{args.environment}-scheduler-1"
    current = json.loads(subprocess.check_output(["docker", "inspect", name]))[0]
    project = current["Config"]["Labels"]["com.docker.compose.project"]
    root = args.root / args.environment
    root.mkdir(parents=True, exist_ok=True)
    stamp = str(int(time.time()))
    backup = root / ("before-" + stamp + ".json")
    backup.write_text(json.dumps(current))  # Contains env; protected by umask 077.
    source_hash = hashlib.sha256((args.source / "close_hackathons.py").read_bytes()).hexdigest()[:12]
    tag = f"itam-teamfinder-scheduler:{args.environment}-{source_hash}"
    base_tag = f"itam-infra-base:teamfinder-{args.environment}-{current['Image'].split(':')[1][:12]}"
    run(["docker", "image", "tag", current["Image"], base_tag])
    dockerfile = root / "Dockerfile"
    dockerfile.write_text("""ARG BASE_IMAGE
FROM ${BASE_IMAGE}
COPY close_hackathons.py healthcheck.py /app/jobs/
HEALTHCHECK --interval=10s --timeout=3s --start-period=30s --retries=3 CMD python -m jobs.healthcheck
""" + f'LABEL org.itam.scheduler.patch="{source_hash}"\n')
    run(["docker", "build", "--network=none", "--build-arg", "BASE_IMAGE=" + base_tag, "-f", str(dockerfile), "-t", tag, str(args.source)])
    h, c = current["HostConfig"], current["Config"]
    service = {
        "image": tag, "container_name": name,
        "command": c["Cmd"], "entrypoint": c["Entrypoint"],
        "environment": [e.replace("$", "$$") for e in c["Env"]],
        "restart": h["RestartPolicy"]["Name"],
        "cpus": h["NanoCpus"] / 1e9, "mem_limit": h["Memory"],
        "mem_reservation": h["MemoryReservation"], "pids_limit": h["PidsLimit"],
        "logging": {"driver": h["LogConfig"]["Type"], "options": h["LogConfig"]["Config"]},
        "networks": ["default"],
        "labels": {"org.itam.scheduler.patch": source_hash},
    }
    if c["User"]:
        service["user"] = c["User"]
    if current["Mounts"] or len(current["NetworkSettings"]["Networks"]) != 1 or h["Privileged"]:
        raise RuntimeError("Unexpected scheduler mounts/network/privileges; refusing to simplify runtime")
    compose = {"name": project, "services": {"scheduler": service}, "networks": {"default": {"external": True, "name": h["NetworkMode"]}}}
    compose_path = root / "compose.json"
    previous_path = root / ("rollback-" + stamp + ".json")
    previous_service = dict(service, image=current["Image"])
    previous_service["healthcheck"] = {"disable": True}
    previous_path.write_text(json.dumps({**compose, "services": {"scheduler": previous_service}}, indent=2))
    compose_path.write_text(json.dumps(compose, indent=2))
    try:
        run(["docker", "compose", "-p", project, "-f", str(compose_path), "up", "-d", "--no-deps", "--force-recreate", "--wait", "--wait-timeout", "120", "scheduler"])
        run(["docker", "exec", name, "python", "-m", "jobs.healthcheck"])
    except Exception:
        run(["docker", "compose", "-p", project, "-f", str(previous_path), "up", "-d", "--no-deps", "--force-recreate", "scheduler"])
        raise
    print(f"Healthy scheduler {name}; patch={source_hash}; rollback={previous_path}")


if __name__ == "__main__":
    main()
