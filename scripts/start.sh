#!/bin/sh
# Run from any directory; setup remains explicit in docs/QI_DELIVERY.md.
set -eu
pawgress_root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$pawgress_root"
if [ -n "${PAWGRESS_PYTHON:-}" ]; then
    pawgress_python=$PAWGRESS_PYTHON
elif [ -x "$pawgress_root/.venv/bin/python" ]; then
    pawgress_python="$pawgress_root/.venv/bin/python"
else
    pawgress_python=python3
fi
"$pawgress_python" - <<'PY'
import importlib.util
import sys
if sys.version_info < (3, 11):
    raise SystemExit("Pawgress needs Python 3.11 or newer. See docs/QI_DELIVERY.md for setup.")
missing = [name for name in ("streamlit", "ollama") if importlib.util.find_spec(name) is None]
if missing:
    raise SystemExit("Install application dependencies first: python -m pip install -r requirements.txt")
PY
exec "$pawgress_python" -m streamlit run app.py "$@"
