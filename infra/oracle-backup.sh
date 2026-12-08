#!/bin/sh
# Uses libpq service configuration mounted outside the image.
set -eu

backup_dir=${ATLAS_BACKUP_DIRECTORY:-/backups}
interval=${ATLAS_BACKUP_INTERVAL_SECONDS:-86400}
retention=${ATLAS_BACKUP_RETENTION_DAYS:-30}
case "$interval:$retention" in *[!0-9:]*|:*|*:) exit 2;; esac
[ "$interval" -gt 0 ] && [ "$retention" -gt 0 ] || exit 2
umask 077
mkdir -p "$backup_dir"

backup() {
    stamp=$(date -u +%Y%m%dT%H%M%SZ)
    base="atlas-oracle-$stamp"
    batch=$(mktemp -d "$backup_dir/.atlas-oracle-XXXXXX")
    if command pg_dump --format=custom --no-owner --no-acl --file="$batch/$base.dump" &&
        pg_restore --list "$batch/$base.dump" >/dev/null &&
        (cd "$batch" && sha256sum "$base.dump" > "$base.sha256") &&
        mv "$batch" "$backup_dir/$base"; then
        # Rotate completed backups only after a new backup is safely published.
        find "$backup_dir" -mindepth 1 -maxdepth 1 -type d -name 'atlas-oracle-20*T*Z' \
            -mtime +"$retention" -exec rm -r -- {} \;
        printf 'Backup verified and saved at %s\n' "$stamp"
    else
        rm -rf -- "$batch"
        printf 'Oracle backup failed at %s\n' "$stamp" >&2
        return 1
    fi
}

if [ "${1:-}" = --once ]; then
    backup
    exit
fi
while :; do
    if backup; then wait_for=$interval; else wait_for=300; fi
    sleep "$wait_for" &
    sleeper=$!
    trap 'kill "$sleeper" 2>/dev/null || :; exit 0' INT TERM
    wait "$sleeper" || :
done
