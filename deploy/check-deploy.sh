#!/usr/bin/env bash
# Can this commit go to the server? Called by deploy-server.sh before anything is built or copied:
#   bash deploy/check-deploy.sh <ref> "<the server's REVISION file, empty if none>"
# Two rules (21.12.2026: a deploy from a stale checkout wiped commits that were live but never pushed):
#   1. Deploy exactly what the team has: the ref contains all of origin/main and is itself pushed to origin/main.
#   2. Never take back what is live: the commit on the server is part of the ref, and so is every patch put on top
#      by hand — REVISION lines «+ <commit> <subject>» (21.12.2026: a news fix went live that way, outside main).
# DEPLOY_FORCE=1 skips both — for a deliberate rollback only, and say so to the team.
set -euo pipefail

REF="$1"
# the deployed commit (first word of the first line) and the patches on top («+ <commit>» lines)
LIVE="$(printf '%s\n' "${2:-}" | sed -n -e '1s/^\([0-9a-f]\{7,40\}\).*/\1/p' -e 's/^+ \([0-9a-f]\{7,40\}\).*/\1/p')"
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

for rev in $LIVE; do
	git cat-file -e "$rev^{commit}" 2>/dev/null || git fetch -q origin 2>/dev/null || true
	if ! git cat-file -e "$rev^{commit}" 2>/dev/null; then
		fail "на сервере коммит $rev, которого у тебя нет: его выкатили с другой машины и не запушили. Попроси запушить, влей его и выкатывай."
	elif ! git merge-base --is-ancestor "$rev" "$TARGET"; then
		where="$(git branch -r --contains "$rev" 2>/dev/null | head -3 | xargs)"
		fail "на сервере работает $rev ($(git log -1 --format=%s "$rev")), а в $REF его нет — выкатка откатит его. Влей его в main${where:+ (он в $where)}."
	fi
done
summary="$(echo $LIVE | tr ' ' ',')"
echo "Проверка выкатки: $REF содержит origin/main и всё, что на сервере (${summary:-пусто})."
