#!/usr/bin/env bash
set -euo pipefail

# Shared by server maintenance and both deployment entry points.
exec 9>"${ITAM_DEPLOY_LOCK_FILE:-/run/lock/itam-maintenance.lock}"
flock -n 9 || { echo "Another ITAM deployment or maintenance operation is active" >&2; exit 75; }


script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
project_dir="${ITAM_COMMUNITY_PROJECT_DIR:-$(cd -- "${script_dir}/.." && pwd)}"
compose_file="${project_dir}/docker/docker-compose-prod.yaml"
archive="${ITAM_PREDEPLOY_BACKUP:?Set ITAM_PREDEPLOY_BACKUP to the verified dump path}"
manifest="${archive%.dump}.manifest"
checksum="${archive}.sha256"
timestamp="$(date -u +%Y%m%dT%H%M%SZ)"
deploy_bot="${ITAM_DEPLOY_BOT:-true}"
api_rollback="itam-prod-bot-api:rollback-${timestamp}"
bot_rollback="itam-prod-bot-bot:rollback-${timestamp}"
nginx_snippet_source="${project_dir}/deploy/itam-community-nginx.inc"
nginx_upstream_source="${project_dir}/deploy/itam-community-upstream.conf"
nginx_snippet_target="${ITAM_NGINX_SNIPPET_TARGET:-/etc/nginx/snippets/itam-community.conf}"
nginx_upstream_target="${ITAM_NGINX_UPSTREAM_TARGET:-/etc/nginx/conf.d/itam-community-upstream.conf}"
nginx_snippet_backup="${nginx_snippet_target}.before-${timestamp}"
nginx_upstream_backup="${nginx_upstream_target}.before-${timestamp}"
nginx_upstream_existed=false
nginx_changed=false
green_changed=false
blue_changed=false
bot_changed=false

worktree_fingerprint() {
  (
    cd -- "${project_dir}"
    runtime_paths=(
      src frontend docker deploy requirements scripts alembic.ini
      postgres/migrations postgres/alembic translations
    )
    {
      git diff --no-ext-diff --binary HEAD -- "${runtime_paths[@]}"
      git ls-files --others --exclude-standard -- "${runtime_paths[@]}" \
        | LC_ALL=C sort | while IFS= read -r path; do
        [[ -n "${path}" ]] || continue
        printf 'untracked:%s:' "${path}"
        git hash-object -- "${path}"
      done
    } | shasum -a 256 | awk '{print substr($1, 1, 12)}'
  )
}

# Make the release visible in frontend boot telemetry and every runtime log.
# An explicitly supplied value remains authoritative for CI/image promotion.
if [[ -z "${RELEASE_COMMIT:-}" ]]; then
  RELEASE_COMMIT="$(git -C "${project_dir}" rev-parse --short=12 HEAD 2>/dev/null || true)"
  RELEASE_COMMIT="${RELEASE_COMMIT:-unknown}"
  if [[ -n "$(git -C "${project_dir}" status --porcelain --untracked-files=normal 2>/dev/null || true)" ]]; then
    RELEASE_COMMIT="${RELEASE_COMMIT}-dirty-$(worktree_fingerprint)"
  fi
fi
if [[ ! "${RELEASE_COMMIT}" =~ ^[A-Za-z0-9._-]{1,64}$ ]]; then
  echo "RELEASE_COMMIT must be a 1-64 character safe release identifier" >&2
  exit 64
fi
export RELEASE_COMMIT

case "${deploy_bot}" in
  true|false) ;;
  *) echo "ITAM_DEPLOY_BOT must be true or false" >&2; exit 64 ;;
esac

wait_ready() {
  local url="$1"
  local attempts="${2:-60}"
  for _attempt in $(seq 1 "${attempts}"); do
    if curl --fail --silent --show-error --max-time 5 "${url}" >/dev/null; then
      return 0
    fi
    sleep 2
  done
  return 1
}

cleanup_nginx_backups() {
  rm -f -- "${nginx_snippet_backup}" "${nginx_upstream_backup}"
}

restore_nginx_runtime() {
  if [[ -f "${nginx_snippet_backup}" ]]; then
    cp -a -- "${nginx_snippet_backup}" "${nginx_snippet_target}"
  fi
  if [[ "${nginx_upstream_existed}" == true && -f "${nginx_upstream_backup}" ]]; then
    cp -a -- "${nginx_upstream_backup}" "${nginx_upstream_target}"
  else
    rm -f -- "${nginx_upstream_target}"
  fi
  nginx -t && systemctl reload nginx
  cleanup_nginx_backups
}

install_nginx_runtime() {
  nginx_upstream_existed=false
  cp -a -- "${nginx_snippet_target}" "${nginx_snippet_backup}"
  if [[ -e "${nginx_upstream_target}" ]]; then
    cp -a -- "${nginx_upstream_target}" "${nginx_upstream_backup}"
    nginx_upstream_existed=true
  fi
  install -m 0644 -- "${nginx_snippet_source}" "${nginx_snippet_target}"
  install -m 0644 -- "${nginx_upstream_source}" "${nginx_upstream_target}"
  if nginx -t && systemctl reload nginx; then
    nginx_changed=true
    return 0
  fi
  restore_nginx_runtime
  return 1
}

if [[ "${archive}" != /* || ! -s "${archive}" || ! -s "${manifest}" || ! -s "${checksum}" ]]; then
  echo "Deploy requires an absolute, non-empty dump with matching manifest and checksum" >&2
  exit 64
fi
if [[ ! -f "${compose_file}" ]]; then
  echo "Compose file not found: ${compose_file}" >&2
  exit 64
fi
(
  cd -- "$(dirname -- "${archive}")"
  shasum -a 256 -c "$(basename -- "${checksum}")"
) || exit 1

cd -- "${project_dir}/docker"
api_container="$(docker compose -f "${compose_file}" ps -q api_blue 2>/dev/null || true)"
legacy_api=false
if [[ -z "${api_container}" ]]; then
  api_container="$(docker ps --filter name='^/itam-prod-bot-api-1$' --format '{{.ID}}' | head -n 1)"
  [[ -n "${api_container}" ]] && legacy_api=true
fi
bot_container="$(docker compose -f "${compose_file}" ps -q bot)"
if [[ -z "${api_container}" || -z "${bot_container}" ]]; then
  echo "A running API and bot are required to create rollback images" >&2
  exit 1
fi
bot_started_before="$(docker inspect --format '{{.State.StartedAt}}' "${bot_container}")"
bot_restarts_before="$(docker inspect --format '{{.RestartCount}}' "${bot_container}")"
docker image tag "$(docker inspect --format '{{.Image}}' "${api_container}")" "${api_rollback}"
if [[ "${deploy_bot}" == true ]]; then
  docker image tag "$(docker inspect --format '{{.Image}}' "${bot_container}")" "${bot_rollback}"
fi
for replica in api_blue api_green; do
  existing="$(docker compose -f "${compose_file}" ps -q "$replica")"
  if [[ -n "$existing" ]]; then
    python3 "${script_dir}/preserve-static-assets.py" community "$(docker inspect --format '{{.Image}}' "$existing")" || exit 1
  fi
done

rollback() {
  echo "Community readiness failed; restoring previous application images" >&2
  set +e
  if [[ "${nginx_changed}" == true ]]; then
    restore_nginx_runtime
  fi
  if [[ "${green_changed}" == true || "${blue_changed}" == true ]]; then
    docker image tag "${api_rollback}" itam-prod-bot-api:latest
  fi
  if [[ "${bot_changed}" == true ]]; then
    docker image tag "${bot_rollback}" itam-prod-bot-bot:latest
  fi
  local green_restored=true
  if [[ "${green_changed}" == true ]]; then
    docker compose -f "${compose_file}" up -d --no-deps --force-recreate api_green
    if ! wait_ready http://127.0.0.1:8009/health/ready 30; then
      echo "Rollback warning: api_green failed readiness check; skipping api_blue recreate" >&2
      green_restored=false
    fi
  fi
  if [[ "${blue_changed}" == true && "${green_restored}" == true ]]; then
    docker compose -f "${compose_file}" up -d --no-deps --force-recreate api_blue
    wait_ready http://127.0.0.1:8008/health/ready 30
  fi
  if [[ "${bot_changed}" == true ]]; then
    docker compose -f "${compose_file}" up -d --no-deps --force-recreate bot
  fi
}

fail_and_rollback() {
  rollback
  exit 1
}

# Build and migrate while the current API keeps serving. Migrations must stay
# additive because application rollback never overwrites live attendance data.
build_services=(migrate api_blue)
if [[ "${deploy_bot}" == true ]]; then
  build_services+=(bot)
fi
docker compose -f "${compose_file}" build "${build_services[@]}" || exit 1
python3 "${script_dir}/preserve-static-assets.py" community itam-prod-bot-api:latest || exit 1
current_revision="$(docker compose -f "${compose_file}" run --rm --no-deps migrate \
  python3 scripts/migrate.py --current 2>&1 || true)"
echo "Database revision before migrate: ${current_revision}"
if ! docker compose -f "${compose_file}" run --rm --no-deps migrate; then
  echo "Database migration failed before live containers were changed; aborting without restart" >&2
  exit 1
fi
if ! docker compose -f "${compose_file}" run --rm --no-deps migrate \
  python3 scripts/migrate.py --check; then
  echo "Database migration verification failed before live containers were changed; aborting without restart" >&2
  exit 1
fi

# Install release-affine shell routing while both replicas still serve the old
# release. During green replacement, shell requests fall back atomically to
# blue instead of entering the old least_conn mixed-version window.
install_nginx_runtime || fail_and_rollback

# Green becomes ready before anything listening on the old blue port changes.
green_changed=true
docker compose -f "${compose_file}" up -d --no-deps --force-recreate api_green \
  || fail_and_rollback
wait_ready http://127.0.0.1:8009/health/ready || fail_and_rollback

if [[ "${legacy_api}" == true ]]; then
  docker stop --time 20 "${api_container}" || fail_and_rollback
fi
blue_changed=true
docker compose -f "${compose_file}" up -d --no-deps --force-recreate api_blue \
  || fail_and_rollback
wait_ready http://127.0.0.1:8008/health/ready || fail_and_rollback

python3 "${script_dir}/verify-community-assets.py" \
  "${ITAM_COMMUNITY_SMOKE_URL:-https://itatmisis.ru/community/app/}" || fail_and_rollback

if [[ "${deploy_bot}" == true ]]; then
  bot_changed=true
  docker compose -f "${compose_file}" up -d --no-deps --force-recreate bot \
    || fail_and_rollback
  sleep 5
  deployed_bot="$(docker compose -f "${compose_file}" ps -q bot)"
  if [[ -z "${deployed_bot}" ]]; then
    echo "Bot container missing after deploy" >&2
    fail_and_rollback
  fi
  bot_running="$(docker inspect --format '{{.State.Running}}' "${deployed_bot}" 2>/dev/null || echo false)"
  bot_restarts="$(docker inspect --format '{{.RestartCount}}' "${deployed_bot}" 2>/dev/null || echo 1)"
  if [[ "${bot_running}" != "true" || "${bot_restarts}" != "0" ]]; then
    echo "Bot failed stability check (running=${bot_running}, restarts=${bot_restarts})" >&2
    fail_and_rollback
  fi
else
  bot_container_after="$(docker compose -f "${compose_file}" ps -q bot)"
  if [[ -z "${bot_container_after}" ]]; then
    echo "Bot container disappeared during API-only deploy" >&2
    fail_and_rollback
  fi
  bot_started_after="$(docker inspect --format '{{.State.StartedAt}}' "${bot_container_after}")"
  bot_restarts_after="$(docker inspect --format '{{.RestartCount}}' "${bot_container_after}")"
  if [[ "${bot_container_after}" != "${bot_container}" || "${bot_started_after}" != "${bot_started_before}" || "${bot_restarts_after}" != "${bot_restarts_before}" ]]; then
    echo "API-only deploy changed the bot container" >&2
    fail_and_rollback
  fi
fi

cleanup_nginx_backups

echo "Community deploy is healthy on blue and green API replicas"
echo "Bot deployment: ${deploy_bot}"
echo "API rollback image: ${api_rollback}"
if [[ "${deploy_bot}" == true ]]; then
  echo "Bot rollback image: ${bot_rollback}"
fi
