#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
if [[ ! -x .venv/bin/python ]]; then
    python3 -m venv .venv || { echo 'Install Python venv support first: sudo apt install python3-venv' >&2; exit 1; }
fi
if [[ ! -f .venv/astrovault-requirements.txt ]] || ! cmp -s requirements.txt .venv/astrovault-requirements.txt; then
    .venv/bin/python -m pip install --disable-pip-version-check -r requirements.txt
    cp requirements.txt .venv/astrovault-requirements.txt
fi
exec .venv/bin/python -m astrovault "$@"
