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
rotate() {
  # newest first; delete everything after the first $KEEP files matching $1
  ls -1t "$DIR"/$1 2>/dev/null | tail -n +"$((KEEP + 1))" | while read -r old; do
    rm -f "$old"
    echo "[backup] removed old $(basename "$old")"
  done
}

while true; do
  TS="$(date +%Y%m%d-%H%M%S)"
  NAME="yeonseo-$TS.dump"
  if pg_dump --format=custom --file="$DIR/$NAME.partial" "$PGDATABASE"; then
    mv "$DIR/$NAME.partial" "$DIR/$NAME"
    echo "[backup] saved $NAME"
  else
    rm -f "$DIR/$NAME.partial"
    echo "[backup] FAILED at $(date)" >&2
  fi
  # Attached images (./uploads), if any
  if [ -d /uploads ] && [ -n "$(ls -A /uploads 2>/dev/null)" ]; then
    if tar czf "$DIR/uploads-$TS.tar.gz.partial" -C /uploads .; then
      mv "$DIR/uploads-$TS.tar.gz.partial" "$DIR/uploads-$TS.tar.gz"
      echo "[backup] saved uploads-$TS.tar.gz"
    else
      rm -f "$DIR/uploads-$TS.tar.gz.partial"
      echo "[backup] uploads FAILED at $(date)" >&2
    fi
  fi
  rotate 'yeonseo-*.dump'
  rotate 'uploads-*.tar.gz'
  sleep "$((INTERVAL_HOURS * 3600))"
done
