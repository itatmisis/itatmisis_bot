#!/usr/bin/env bash
set -euo pipefail

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
export ITAM_DEPLOY_BOT=false
exec "${script_dir}/deploy-community-safe.sh" "$@"
