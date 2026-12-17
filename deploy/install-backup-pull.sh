#!/usr/bin/env bash
# Install (or remove) a per-user systemd timer on your Linux machine that downloads the server's
# backups every few hours and right after login, into ~/prediction_market-backups:
#   bash deploy/install-backup-pull.sh            # install / update
#   bash deploy/install-backup-pull.sh --remove   # uninstall (downloaded backups stay)
# Needs SSH access to the server by a key without a passphrase (or a running ssh-agent).
# Logs: journalctl --user -u pm-backup-pull -n 20. Run now: systemctl --user start pm-backup-pull.
set -euo pipefail

BIN="$HOME/.local/bin/pm-backup-pull"
UNITS="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"

if [ "${1:-}" = --remove ]; then
	systemctl --user disable --now pm-backup-pull.timer 2>/dev/null || true
	rm -f "$BIN" "$UNITS/pm-backup-pull.service" "$UNITS/pm-backup-pull.timer"
	systemctl --user daemon-reload
	echo "Removed. Downloaded backups are kept."
	exit 0
fi

cd "$(dirname "$0")"
mkdir -p "$(dirname "$BIN")" "$UNITS"
install -m 755 pull-backups.sh "$BIN"

cat > "$UNITS/pm-backup-pull.service" <<UNIT
[Unit]
Description=Download prediction market backups from the server
Wants=network-online.target
After=network-online.target
# Retries below never give up.
StartLimitIntervalSec=0

[Service]
Type=oneshot
ExecStart=$BIN
# Offline or VPN down: try again every 15 minutes until it works.
Restart=on-failure
RestartSec=15min
UNIT

cat > "$UNITS/pm-backup-pull.timer" <<UNIT
[Unit]
Description=Download prediction market backups every 6 hours and after login

[Timer]
OnStartupSec=5min
OnCalendar=*-*-* 05,11,17,23:00:00
RandomizedDelaySec=10min
Persistent=true

[Install]
WantedBy=timers.target
UNIT

systemctl --user daemon-reload
systemctl --user enable --now pm-backup-pull.timer
echo "Installed: $BIN, timer pm-backup-pull.timer."
systemctl --user list-timers pm-backup-pull.timer --no-pager
