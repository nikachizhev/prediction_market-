#!/usr/bin/env bash
# Install or update the app on our own server (Ubuntu 26.04, as root). Run by deploy/deploy-server.sh
# after it has copied the code to /opt/prediction_market/app; safe to re-run, keeps .env and the database.
#   bash /opt/prediction_market/app/deploy/server-apply.sh <host, e.g. 2-56-179-137.sslip.io>
set -euo pipefail

HOST="${1:?usage: server-apply.sh <host>}"
ROOT=/opt/prediction_market
APP="$ROOT/app"
VENV="$ROOT/venv"
as_pm() { sudo -u pm -H "$@"; }

apply() {
	export DEBIAN_FRONTEND=noninteractive
	local pkgs=(docker.io docker-compose-v2 caddy python3-venv python3-dev ffmpeg rsync)
	if ! dpkg -s "${pkgs[@]}" >/dev/null 2>&1; then
		apt-get update -qq && apt-get install -yq --no-install-recommends "${pkgs[@]}" >/dev/null
	fi

	id pm >/dev/null 2>&1 || useradd --system --home-dir "$ROOT" --shell /usr/sbin/nologin pm
	mkdir -p "$ROOT/media"
	chmod 755 "$ROOT"

	if [ ! -f "$APP/.env" ]; then
		cat > "$APP/.env" <<ENV
DJANGO_DEBUG=0
DJANGO_SECRET_KEY=$(python3 -c 'import secrets; print(secrets.token_urlsafe(50))')
SITE_URL=https://$HOST
POSTGRES_DB=prediction_market
POSTGRES_USER=prediction_market
POSTGRES_PASSWORD=$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')
POSTGRES_HOST=127.0.0.1
POSTGRES_PORT=5432
MEDIA_ROOT=$ROOT/media
EMAIL_BACKEND=django.core.mail.backends.console.EmailBackend
TELEGRAM_BOT_TOKEN=
TELEGRAM_BOT_USERNAME=
TELEGRAM_APP_NAME=app
MODERATION_BOT_TOKEN=
MODERATION_ADMIN_IDS=
LLM_API_KEY=
WHEEL_ENABLED=0
FEED_DRAFTS_ENABLED=0
ENV
		echo "Created $APP/.env: fill in TELEGRAM_BOT_TOKEN, TELEGRAM_BOT_USERNAME and LLM_API_KEY."
	fi
	chmod 600 "$APP/.env"
	chown -R pm:pm "$ROOT"

	sed "s/SITE_HOST/$HOST/" "$APP/deploy/Caddyfile" > /etc/caddy/Caddyfile
	install -m 644 "$APP"/deploy/systemd/pm-*.service "$APP"/deploy/systemd/pm-*.timer /etc/systemd/system/
	systemctl daemon-reload
	systemctl enable --now pm-backup.timer >/dev/null 2>&1

	[ -x "$VENV/bin/python" ] || as_pm python3 -m venv "$VENV"
	as_pm "$VENV/bin/pip" install -q --disable-pip-version-check --upgrade pip
	as_pm "$VENV/bin/pip" install -q --disable-pip-version-check -r "$APP/requirements.txt"

	cd "$APP"
	systemctl enable --now docker pm-db >/dev/null 2>&1
	# start, not restart: restarting pm-db also restarts every unit that Requires= it.
	systemctl start pm-db
	bash "$APP/deploy/backup.sh" predeploy || { echo "Pre-deploy backup failed: not migrating."; exit 1; }
	as_pm "$VENV/bin/python" manage.py migrate --noinput
	as_pm "$VENV/bin/python" manage.py collectstatic --noinput -v 0

	local services=(pm-web pm-worker pm-premoderation)
	if grep -q '^TELEGRAM_BOT_TOKEN=.' .env; then
		services+=(pm-bot pm-bot-jobs)
	else
		echo "TELEGRAM_BOT_TOKEN is empty in .env: the bot is not started."
		systemctl disable --now pm-bot pm-bot-jobs >/dev/null 2>&1 || true
	fi
	if grep -q '^MODERATION_BOT_TOKEN=.' .env && grep -q '^MODERATION_ADMIN_IDS=.' .env; then
		services+=(pm-moderation-bot)
	else
		systemctl disable --now pm-moderation-bot >/dev/null 2>&1 || true
	fi
	systemctl enable "${services[@]}" caddy >/dev/null 2>&1
	systemctl restart "${services[@]}"
	systemctl reload-or-restart caddy

	# Points the bot's menu button at this server; re-running it is harmless.
	if grep -q '^TELEGRAM_BOT_TOKEN=.' .env; then
		as_pm "$VENV/bin/python" manage.py setup_bot || echo "setup_bot failed: check the token and network."
	fi

	sleep 3
	local unit
	for unit in pm-db "${services[@]}" caddy; do
		printf '%-20s %s\n' "$unit" "$(systemctl is-active "$unit" || true)"
	done
	echo "Next backup: $(systemctl show pm-backup.timer -P NextElapseUSecRealtime)"
	echo "Revision: $(cat "$APP/REVISION" 2>/dev/null || echo unknown)"
	curl -s -H "Host: $HOST" -H "X-Forwarded-Proto: https" -o /dev/null -w "Local /app/: HTTP %{http_code}\n" http://127.0.0.1:8000/app/ || true
}

apply "$@"
exit
