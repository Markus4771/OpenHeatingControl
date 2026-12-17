#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
project=$(pwd -P)
user=$(id -un)
if [[ $EUID -eq 0 ]]; then echo 'Run as normal project user, not root'; exit 1; fi
[[ "$project" =~ ^/[a-zA-Z0-9_./-]+$ && "$user" =~ ^[a-zA-Z0-9_-]+$ ]] || { echo 'Unsupported project path or username'; exit 1; }
test -x .venv/bin/python
if pgrep -u "$user" -f '^[^ ]*python[^ ]* -m app\.(heating_ui|display_test|touch_test|touch_verify)( |$)' >/dev/null && ! systemctl is-active --quiet openheatingcontrol.service; then echo 'Stop the manual hardware test with Ctrl+C first'; exit 1; fi
tmp=$(mktemp)
trap 'rm -f "$tmp"' EXIT
sed -e "s|@USER@|$user|g" -e "s|@PROJECT@|$project|g" systemd/openheatingcontrol.service > "$tmp"
sudo install -m 0644 "$tmp" /etc/systemd/system/openheatingcontrol.service
sudo systemctl daemon-reload
sudo systemctl enable openheatingcontrol.service
sudo systemctl restart openheatingcontrol.service
sudo systemctl --no-pager status openheatingcontrol.service
