#!/usr/bin/env bash
# One file holding the whole database, to keep somewhere else. See docs/BACKUP.md.
#   DATABASE_URL=... backend/backup.sh [folder]
set -euo pipefail
: "${DATABASE_URL:?Set DATABASE_URL to the database to back up}"
folder="${1:-backups}"
mkdir -p "$folder"
umask 077
file="$folder/clicker-$(date +%Y-%m-%d-%H%M).dump"
pg_dump --format=custom --no-owner --no-privileges --dbname="$DATABASE_URL" --file="$file"
# A file that can't be listed isn't a backup.
pg_restore --list "$file" > /dev/null
echo "$file"
