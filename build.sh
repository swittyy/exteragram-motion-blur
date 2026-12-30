#!/bin/sh
# Generate version-targeted .plugin files and run offline validation.
set -eu
cd "$(dirname "$0")"
python3 tools/build_variants.py
python3 tests/test_offline.py
