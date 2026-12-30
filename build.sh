#!/bin/sh
# Rebuilds motion_blur.plugin from src/ and runs the static and offline checks.
set -eu
cd "$(dirname "$0")"
cp src/motion_blur.py motion_blur.plugin
python3 - <<'PY'
import ast
src = open("src/motion_blur.py", encoding="utf-8").read()
ast.parse(src, feature_version=(3, 11))
print("Python 3.11 syntax: OK")
PY
python3 tools/check_plugin.py motion_blur.plugin
python3 tests/test_offline.py
