#!/bin/bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if ! command -v python3 >/dev/null 2>&1; then
    echo "Python 3 is required to start MasterChief." >&2
    exit 1
fi

python3 "$ROOT/scripts/prepare_portable_ubuntu.py"
identity="$(printf '%s\n%s\n' "$(cat /etc/machine-id)" "$ROOT" | sha256sum | cut -d' ' -f1)"
venv="$ROOT/.masterchief-runtime/venvs/linux-$identity"
if [[ ! -x "$venv/bin/python" ]]; then
    python3 -m venv "$venv"
fi

"$venv/bin/python" -m pip install -r "$ROOT/requirements.txt"
"$venv/bin/python" -m pip install -e "$ROOT"
cd "$ROOT"
exec "$venv/bin/python" main.py --host 127.0.0.1 --port "${PORT:-8080}"
