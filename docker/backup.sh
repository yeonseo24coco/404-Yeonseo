#!/bin/sh
# Automatic PostgreSQL backup loop (runs in the "backup" compose service).
# - Dumps the DB about a minute after start, then every BACKUP_INTERVAL_HOURS hours.
# - Keeps the newest BACKUP_KEEP files and deletes older ones.
# Restore: see README.md ("백업에서 복구").
set -eu

INTERVAL_HOURS="${BACKUP_INTERVAL_HOURS:-24}"
KEEP="${BACKUP_KEEP:-14}"
DIR=/backups

mkdir -p "$DIR"
# Give the app time to apply migrations before the first dump.
sleep "${BACKUP_START_DELAY_SECONDS:-60}"
while true; do
  NAME="yeonseo-$(date +%Y%m%d-%H%M%S).dump"
  if pg_dump --format=custom --file="$DIR/$NAME.partial" "$PGDATABASE"; then
    mv "$DIR/$NAME.partial" "$DIR/$NAME"
    echo "[backup] saved $NAME"
  else
    rm -f "$DIR/$NAME.partial"
    echo "[backup] FAILED at $(date)" >&2
  fi
  # newest first; delete everything after the first $KEEP files
  ls -1t "$DIR"/yeonseo-*.dump 2>/dev/null | tail -n +"$((KEEP + 1))" | while read -r old; do
    rm -f "$old"
    echo "[backup] removed old $(basename "$old")"
  done
  sleep "$((INTERVAL_HOURS * 3600))"
done
