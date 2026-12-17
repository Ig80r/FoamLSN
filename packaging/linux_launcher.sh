#!/bin/sh
set -eu
entry=$(readlink -f -- "$0")
app_root=$(CDPATH= cd -- "$(dirname -- "$entry")/.." && pwd)
python=${FOAMLSN_PYTHON:-python3}
if ! command -v "$python" >/dev/null 2>&1; then
    printf 'FoamLSN requer Python 3.12 ou superior e Tkinter.\n' >&2
    exit 2
fi
"$python" -c 'import sys; assert sys.version_info >= (3,12), "Use Python >= 3.12"; import tkinter' || {
    printf 'Instale Python >= 3.12 e Tkinter (Ubuntu 24.04+: sudo apt install python3 python3-tk).\n' >&2
    exit 2
}
export FOAMLSN_WORKSPACE="${FOAMLSN_WORKSPACE:-${XDG_DATA_HOME:-$HOME/.local/share}/foamlsn/workspace}"
export PYTHONPATH="$app_root${PYTHONPATH:+:$PYTHONPATH}"
export PYTHONDONTWRITEBYTECODE=1
exec "$python" -m foamstudio "$@"
