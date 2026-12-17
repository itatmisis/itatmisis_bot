#!/usr/bin/env bash
set -euo pipefail
umask 077

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
project_dir="$(cd -- "${script_dir}/.." && pwd)"
backup_dir="${ITAM_BACKUP_DIR:?Set ITAM_BACKUP_DIR to an explicit backup directory}"
timestamp="$(date -u +%Y%m%dT%H%M%SZ)"
archive="${backup_dir%/}/itam-community-${timestamp}.dump"
manifest="${archive%.dump}.manifest"
checksum="${archive}.sha256"
temporary_dir="$(mktemp -d "${TMPDIR:-/tmp}/itam-community-backup.XXXXXX")"
temporary_archive="${temporary_dir}/database.dump"
temporary_manifest="${temporary_dir}/database.manifest"
trap 'rm -rf -- "${temporary_dir}"' EXIT

mkdir -p -- "${backup_dir}"
cd -- "${project_dir}"

docker compose -f docker/docker-compose-prod.yaml exec -T postgres \
  sh -c 'exec pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' \
  > "${temporary_archive}"

test -s "${temporary_archive}"
docker compose -f docker/docker-compose-prod.yaml exec -T postgres \
  sh -c 'exec psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -At -F "|" -v ON_ERROR_STOP=1 -c "SELECT (SELECT count(*) FROM telegram_users), (SELECT count(*) FROM events), (SELECT count(*) FROM attendance_records), (SELECT count(*) FROM points_ledger), (SELECT COALESCE(sum(delta), 0) FROM points_ledger), (SELECT count(*) FROM broadcasts), (SELECT count(*) FROM community_role_assignments), (SELECT count(*) FROM schema_migrations);"' \
  > "${temporary_manifest}"
test -s "${temporary_manifest}"
mv -- "${temporary_archive}" "${archive}"
mv -- "${temporary_manifest}" "${manifest}"
(
  cd -- "${backup_dir}"
  shasum -a 256 "$(basename -- "${archive}")" "$(basename -- "${manifest}")" \
    > "$(basename -- "${checksum}")"
  shasum -a 256 -c "$(basename -- "${checksum}")"
)

if [[ -z "${ITAM_OFFSITE_RCLONE_REMOTE:-}" ]]; then
  echo "Local backup created: ${archive}"
  echo "OFFSITE_NOT_CONFIGURED: set ITAM_OFFSITE_RCLONE_REMOTE (recommended: Timeweb S3 remote)."
  exit 2
fi

remote_base="${ITAM_OFFSITE_RCLONE_REMOTE%/}"
rclone copyto "${archive}" "${remote_base}/$(basename -- "${archive}")"
rclone copyto "${manifest}" "${remote_base}/$(basename -- "${manifest}")"
rclone copyto "${checksum}" "${remote_base}/$(basename -- "${checksum}")"
rclone check "${backup_dir}" "${remote_base}" \
  --include "$(basename -- "${archive}")" \
  --include "$(basename -- "${manifest}")" \
  --include "$(basename -- "${checksum}")" \
  --one-way
echo "Backup verified locally and copied off-site: ${remote_base}/$(basename -- "${archive}")"
