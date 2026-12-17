#!/usr/bin/env bash
# Taegliches, verschluesseltes Backup von Datenbank und Originalen.
# Benoetigt: BACKUP_PASSPHRASE_FILE (Datei mit Passphrase), optional RCLONE_REMOTE (z.B. "backup:posoc").
set -euo pipefail
cd "$(dirname "$0")"
: "${BACKUP_PASSPHRASE_FILE:=$HOME/.posoc-backup-passphrase}"
out="$PWD/backups"
mkdir -p "$out"
d=$(date +%F)

docker compose exec -T db pg_dump -U posoc posoc \
  | gzip | gpg --batch --yes --symmetric --cipher-algo AES256 --passphrase-file "$BACKUP_PASSPHRASE_FILE" \
  > "$out/db-$d.sql.gz.gpg"

docker compose run --rm --no-deps -T --entrypoint tar worker -czf - -C /data originals \
  | gpg --batch --yes --symmetric --cipher-algo AES256 --passphrase-file "$BACKUP_PASSPHRASE_FILE" \
  > "$out/originals-$d.tar.gz.gpg"

if [ -n "${RCLONE_REMOTE:-}" ]; then
  rclone copy "$out" "$RCLONE_REMOTE" --include "*-$d.*"
fi
echo "Backup $d fertig"
