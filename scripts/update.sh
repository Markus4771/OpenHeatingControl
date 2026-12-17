#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ $EUID -eq 0 ]]; then echo 'Run as normal project user'; exit 1; fi
git pull --ff-only origin main
.venv/bin/python -m pip install -r requirements.txt
bash scripts/install-service.sh
