#!/usr/bin/env bash
set -euo pipefail
exec 9>/run/lock/itam-maintenance.lock
flock -n 9 || exit 0
# Only the default builder's unused cache; application images and volumes are
# outside this operation. Recent build cache stays available for active work.
docker builder prune --force --filter 'until=48h' --keep-storage 10GB
