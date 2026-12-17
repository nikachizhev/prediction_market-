#!/usr/bin/env bash
# Back up the database and uploaded photos on our own server (as root). Run daily by pm-backup.timer;
# by hand: bash /opt/prediction_market/app/deploy/backup.sh
# With the argument "predeploy" (server-apply.sh, before migrations) only the database is dumped,
# as predeploy-*.dump, and the last 5 of those are kept apart from the daily ones.
# Daily: keeps the last $BACKUP_KEEP copies of each in $BACKUP_DIR. Copy them off the server with
# deploy/pull-backups.sh. Restore: see .claude/skills/deploy_server/SKILL.md, «Бэкапы».
set -euo pipefail

APP=/opt/prediction_market/app
MEDIA=/opt/prediction_market/media
DIR="${BACKUP_DIR:-/var/backups/prediction_market}"
KEEP="${BACKUP_KEEP:-14}"
MODE="${1:-daily}"
STAMP="$(date -u +%Y-%m-%d_%H%M)"
db() { docker compose -p prediction_market --project-directory "$APP" exec -T db "$@"; }

umask 077
mkdir -p "$DIR"
chmod 700 "$DIR"

# Custom format: compressed, restored with pg_restore. Written to .part first, so a failed dump never
# looks like a good backup and never rotates a good one out.
dump() {
	db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --exclude-table-data=public.market_chatmarketmessage -Fc' > "$1.part"
	db pg_restore --list < "$1.part" > /dev/null
	mv "$1.part" "$1"
}
rotate() { { ls -1t "$DIR/$1"-* 2>/dev/null || true; } | tail -n +"$(($2 + 1))" | xargs -r rm -f; }

if [ "$MODE" = predeploy ]; then
	dump "$DIR/predeploy-$STAMP.dump"
	rotate predeploy 5
	echo "Pre-deploy backup: $DIR/predeploy-$STAMP.dump ($(du -h "$DIR/predeploy-$STAMP.dump" | cut -f1))"
	exit 0
fi

dump "$DIR/db-$STAMP.dump"
if [ -d "$MEDIA" ]; then
	tar -czf "$DIR/media-$STAMP.tar.gz.part" -C "$(dirname "$MEDIA")" "$(basename "$MEDIA")"
	mv "$DIR/media-$STAMP.tar.gz.part" "$DIR/media-$STAMP.tar.gz"
fi

rm -f "$DIR"/*.part
rotate db "$KEEP"
rotate media "$KEEP"

echo "Backup $STAMP: $(du -h "$DIR/db-$STAMP.dump" | cut -f1) database, $(ls -1 "$DIR"/db-* | wc -l) copies in $DIR"
