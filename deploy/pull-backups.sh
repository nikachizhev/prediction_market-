#!/usr/bin/env bash
# Copy the server's backups to this machine, so a lost server does not take them along:
#   bash deploy/pull-backups.sh [local dir]      # default ~/prediction_market-backups
# Only adds new files; never deletes local copies. Keep the folder out of the repository.
# Run on a schedule by the pm-backup-pull user timer (deploy/install-backup-pull.sh). If the newest
# local database copy is older than $BACKUP_MAX_AGE_HOURS, it says so on the desktop (notify-send).
set -uo pipefail

SERVER="${DEPLOY_SERVER:-root@2.56.179.137}"
DEST="${1:-${BACKUP_LOCAL_DIR:-$HOME/prediction_market-backups}}"
MAX_AGE_HOURS="${BACKUP_MAX_AGE_HOURS:-48}"

alert() {
	echo "$1" >&2
	command -v notify-send >/dev/null && notify-send -u critical -a "Бэкап рынка" "Бэкап рынка прогнозов" "$1" || true
}

mkdir -p "$DEST"
chmod 700 "$DEST"
rsync -a --ignore-existing --exclude='*.part' \
	-e "ssh -o BatchMode=yes -o ConnectTimeout=20" \
	"$SERVER:/var/backups/prediction_market/" "$DEST/"
status=$?

newest="$(ls -1t "$DEST"/db-*.dump 2>/dev/null | head -1)"
if [ -z "$newest" ]; then
	alert "В $DEST нет ни одного бэкапа базы. Проверь доступ к $SERVER."
elif [ $(( $(date +%s) - $(stat -c %Y "$newest") )) -gt $(( MAX_AGE_HOURS * 3600 )) ]; then
	alert "Последний бэкап базы старше $MAX_AGE_HOURS ч: $(basename "$newest"). Проверь сервер и pm-backup.timer."
fi

if [ $status -ne 0 ]; then
	echo "rsync from $SERVER failed (exit $status); will retry later." >&2
	exit $status
fi
echo "Backups in $DEST, newest: $(basename "${newest:-none}")"
