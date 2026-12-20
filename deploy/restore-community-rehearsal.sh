#!/usr/bin/env bash
set -euo pipefail

if [[ $# -ne 1 ]]; then
  echo "Usage: $0 /absolute/path/to/itam-community.dump" >&2
  exit 64
fi

archive="$1"
if [[ "${archive}" != /* || ! -s "${archive}" ]]; then
  echo "Restore archive must be an existing non-empty absolute path" >&2
  exit 64
fi
manifest="${archive%.dump}.manifest"
checksum="${archive}.sha256"
if [[ ! -s "${manifest}" || ! -s "${checksum}" ]]; then
  echo "Restore requires matching .manifest and .dump.sha256 files" >&2
  exit 64
fi
(
  cd -- "$(dirname -- "${archive}")"
  shasum -a 256 -c "$(basename -- "${checksum}")"
)

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
project_dir="$(cd -- "${script_dir}/.." && pwd)"
database="itam_restore_$(date -u +%Y%m%d%H%M%S)"
temporary_dir="$(mktemp -d "${TMPDIR:-/tmp}/itam-community-restore.XXXXXX")"
actual_manifest="${temporary_dir}/database.manifest"
if [[ ! "${database}" =~ ^itam_restore_[0-9]{14}$ ]]; then
  echo "Unsafe rehearsal database name" >&2
  exit 70
fi

cd -- "${project_dir}"
cleanup() {
  docker compose -f docker/docker-compose-prod.yaml exec -T postgres \
    sh -c 'dropdb -U "$POSTGRES_USER" --if-exists -- "$1"' sh "${database}" >/dev/null
  rm -rf -- "${temporary_dir}"
}
trap cleanup EXIT

docker compose -f docker/docker-compose-prod.yaml exec -T postgres \
  sh -c 'createdb -U "$POSTGRES_USER" -- "$1"' sh "${database}"
docker compose -f docker/docker-compose-prod.yaml exec -T postgres \
  sh -c 'exec pg_restore -U "$POSTGRES_USER" -d "$1" --no-owner --exit-on-error' sh "${database}" \
  < "${archive}"
docker compose -f docker/docker-compose-prod.yaml exec -T postgres \
  sh -c 'exec psql -U "$POSTGRES_USER" -d "$1" -At -F "|" -v ON_ERROR_STOP=1 -c "SELECT (SELECT count(*) FROM telegram_users), (SELECT count(*) FROM events), (SELECT count(*) FROM attendance_records), (SELECT count(*) FROM points_ledger), (SELECT COALESCE(sum(delta), 0) FROM points_ledger), (SELECT count(*) FROM broadcasts), (SELECT count(*) FROM community_role_assignments), (SELECT count(*) FROM schema_migrations);"' sh "${database}" \
  > "${actual_manifest}"
if ! cmp -s -- "${manifest}" "${actual_manifest}"; then
  echo "Restore control counts do not match backup manifest" >&2
  diff -u -- "${manifest}" "${actual_manifest}" >&2 || true
  exit 1
fi

echo "Restore rehearsal counts and ledger balance match the backup manifest; temporary database ${database} will now be removed."
