#!/usr/bin/env bash
# Deploy a committed branch to our own server from a developer machine (Linux/macOS/WSL):
#   bash deploy/deploy-server.sh [ref]          # ref defaults to main
# Builds the Mini App locally from that commit, copies the code with rsync (server .env, media and
# the database stay) and runs deploy/server-apply.sh there. Needs git, node/npm, rsync and SSH by key.
# Override the target with DEPLOY_SERVER=root@<ip> and DEPLOY_HOST=<dns name for HTTPS>.
# Refuses a ref that is not exactly what origin/main has, or that lacks the commit live on the server
# (deploy/check-deploy.sh); DEPLOY_FORCE=1 overrides that for a deliberate rollback.
set -euo pipefail

REF="${1:-main}"
SERVER="${DEPLOY_SERVER:-root@2.56.179.137}"
HOST="${DEPLOY_HOST:-2-56-179-137.sslip.io}"
APP=/opt/prediction_market/app

cd "$(git rev-parse --show-toplevel)"
# An annotated tag has its own object id: always record the commit it points to.
REV="$(git rev-parse --short "$REF^{commit}")"

# whoever deploys gets the repo's git hooks too (pre-push: merge main first, no conflict markers, one migration leaf)
[ "$(git config core.hooksPath || true)" = ".githooks" ] || git config core.hooksPath .githooks

echo "==> Checking $REF against origin/main and the server"
LIVE="$(ssh "$SERVER" "cut -d' ' -f1 $APP/REVISION 2>/dev/null" || true)"
bash deploy/check-deploy.sh "$REF" "$LIVE"
BUILD="$(mktemp -d)"
trap 'rm -rf "$BUILD"' EXIT

echo "==> Packing $REF ($REV)"
git archive "$REF" | tar -x -C "$BUILD"
echo "$REV $(git log -1 --format=%s "$REF")" > "$BUILD/REVISION"

echo "==> Building the Mini App"
(cd "$BUILD/miniapp" && npm ci --silent --no-audit --no-fund && npm run build --silent)
rm -rf "$BUILD/miniapp/node_modules"

echo "==> Copying to $SERVER:$APP"
ssh "$SERVER" "mkdir -p $APP"
rsync -az --delete \
	--exclude=/.env --exclude=/staticfiles/ --exclude=/media/ \
	"$BUILD/" "$SERVER:$APP/"

echo "==> Applying on the server"
ssh "$SERVER" "bash $APP/deploy/server-apply.sh $HOST"

echo "==> https://$HOST/app/"
curl -s -o /dev/null -w "Public /app/: HTTP %{http_code}\n" --max-time 30 "https://$HOST/app/" || true
