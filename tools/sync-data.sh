#!/usr/bin/env bash
# Maintenance helper (not a Pages build step): copy SitingIntel's export into data/, rebuild the overlay, regenerate the site.
# Usage: tools/sync-data.sh [/path/to/ohio-pilot.json [/path/to/ohio-phase2.json]]   then review, commit and push the generated files.
set -euo pipefail
cd "$(dirname "$0")/.."
SRC="${1:-/workspace/sitingintel-export/ohio-pilot.json}"
python3 -c "import json,sys; json.load(open(sys.argv[1]))" "$SRC"
SRC2="${2:-/workspace/sitingintel-export/ohio-phase2.json}"
python3 -c "import json,sys; json.load(open(sys.argv[1]))" "$SRC2"
cp "$SRC" data/ohio-pilot.json
cp "$SRC2" data/ohio-phase2.json
python3 tools/build-overrides.py
python3 tools/build.py
echo "synced $(wc -c < data/ohio-pilot.json) bytes from $SRC and rebuilt the site"
