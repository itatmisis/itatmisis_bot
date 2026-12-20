#!/usr/bin/env bash
set -euo pipefail

backup_dir="${ITAM_BACKUP_DIR:?Set ITAM_BACKUP_DIR to an explicit backup directory}"
maximum_age_seconds="${ITAM_BACKUP_MAX_AGE_SECONDS:-90000}"
minimum_size_bytes="${ITAM_BACKUP_MINIMUM_SIZE_BYTES:-10240}"

if [[ ! "${maximum_age_seconds}" =~ ^[0-9]+$ || ! "${minimum_size_bytes}" =~ ^[0-9]+$ ]]; then
  echo "Backup thresholds must be positive integers" >&2
  exit 64
fi

latest="$(find "${backup_dir}" -maxdepth 1 -type f -name 'itam-community-*.dump' -print0 \
  | xargs -0 ls -1t 2>/dev/null | head -1 || true)"
if [[ -z "${latest}" || ! -s "${latest}" ]]; then
  echo "No local community backup found" >&2
  exit 2
fi

now="$(date +%s)"
modified="$(stat -f %m "${latest}" 2>/dev/null || stat -c %Y "${latest}")"
size="$(stat -f %z "${latest}" 2>/dev/null || stat -c %s "${latest}")"
age="$((now - modified))"
if (( age > maximum_age_seconds )); then
  echo "Latest backup is stale: age=${age}s limit=${maximum_age_seconds}s" >&2
  exit 2
fi
if (( size < minimum_size_bytes )); then
  echo "Latest backup is unexpectedly small: size=${size}B" >&2
  exit 2
fi
if [[ -n "${ITAM_OFFSITE_RCLONE_REMOTE:-}" ]]; then
  remote_base="${ITAM_OFFSITE_RCLONE_REMOTE%/}"
  manifest="${latest%.dump}.manifest"
  checksum="${latest}.sha256"
  test -s "${manifest}"
  test -s "${checksum}"
  rclone check "${backup_dir}" "${remote_base}" \
    --include "$(basename -- "${latest}")" \
    --include "$(basename -- "${manifest}")" \
    --include "$(basename -- "${checksum}")" \
    --one-way >/dev/null
else
  echo "OFFSITE_NOT_CONFIGURED" >&2
  exit 2
fi

echo "Backup healthy: ${latest} age=${age}s size=${size}B"
