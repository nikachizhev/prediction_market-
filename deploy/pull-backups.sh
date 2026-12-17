#!/usr/bin/env bash
# Copy the server's backups to this machine, so a lost server does not take them along:
#   bash deploy/pull-backups.sh [local dir]      # default ~/prediction_market-backups
# Only adds new files; never deletes local copies. Keep the folder out of the repository.
set -euo pipefail

SERVER="${DEPLOY_SERVER:-root@2.56.179.137}"
DEST="${1:-$HOME/prediction_market-backups}"

mkdir -p "$DEST"
chmod 700 "$DEST"
rsync -a --ignore-existing --exclude='*.part' "$SERVER:/var/backups/prediction_market/" "$DEST/"
echo "Backups in $DEST:"
ls -1t "$DEST" | head -6
