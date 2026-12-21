#!/usr/bin/env bash
# Can this commit go to the server? Called by deploy-server.sh before anything is built or copied:
#   bash deploy/check-deploy.sh <ref> <live revision, empty if none>
# Two rules (21.12.2026: a deploy from a stale checkout wiped commits that were live but never pushed):
#   1. Deploy exactly what the team has: the ref contains all of origin/main and is itself pushed to origin/main.
#   2. Never take back what is live: the commit on the server is part of the ref.
# DEPLOY_FORCE=1 skips both — for a deliberate rollback only, and say so to the team.
set -euo pipefail

REF="$1"
LIVE="${2:-}"
TARGET="$(git rev-parse "$REF^{commit}")"
fail() { echo "СТОП: $*" >&2; [ "${DEPLOY_FORCE:-}" = 1 ] && { echo "DEPLOY_FORCE=1 — выкатываю всё равно." >&2; return 0; }; exit 1; }

if git fetch -q origin main 2>/dev/null; then
	if ! git merge-base --is-ancestor origin/main "$TARGET"; then
		fail "в origin/main есть коммиты, которых нет в $REF. Подтяни и влей: git pull origin main (конфликты — разреши, тесты — прогони), потом выкатывай."
	fi
	if ! git merge-base --is-ancestor "$TARGET" origin/main; then
		fail "в $REF есть коммиты, которых нет в origin/main. Сначала запушь main — иначе следующая выкатка из origin их откатит."
	fi
else
	fail "не удалось подтянуть origin/main — не могу проверить, что выкатываю то же, что у команды."
fi

if [ -n "$LIVE" ]; then
	if ! git cat-file -e "$LIVE^{commit}" 2>/dev/null; then
		fail "на сервере коммит $LIVE, которого у тебя нет: его выкатили с другой машины и не запушили. Попроси запушить, влей его и выкатывай."
	elif ! git merge-base --is-ancestor "$LIVE" "$TARGET"; then
		fail "на сервере $LIVE, а в $REF его нет — выкатка откатит то, что уже работает. Влей его в main."
	fi
fi
echo "Проверка выкатки: $REF содержит origin/main и то, что на сервере (${LIVE:-пусто})."
