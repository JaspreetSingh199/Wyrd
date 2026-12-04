#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PYTHON="${SCRIPT_DIR}/.venv/bin/python"
if [[ ! -x "${PYTHON}" ]]; then
  echo "Wyrd's virtual environment is missing. Run qt-ui/run.sh first." >&2
  exit 1
fi

# Always reconcile the existing environment with the committed requirements.
# pip leaves already-satisfied packages alone and installs newly added ones.
echo "Checking Wyrd's Python requirements…"
"${PYTHON}" -m pip install -r "${SCRIPT_DIR}/requirements.txt"

# Fail early with an actionable message if the CEF bridge dependency is absent.
"${PYTHON}" -c 'import websocket' >/dev/null 2>&1 || {
  echo "The websocket-client dependency is unavailable in Wyrd's virtual environment." >&2
  exit 1
}
