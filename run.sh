#!/usr/bin/env bash
# Full pipeline: environment, download, parse, analysis (incl. placebo).
# Usage: bash run.sh        Progress: tail -f run.log
set -euo pipefail
cd "$(dirname "$0")"

if [ "${1:-}" != "--foreground" ]; then
  nohup bash "$0" --foreground > run.log 2>&1 &
  echo "Started in background (PID $!). Progress: tail -f $(pwd)/run.log"
  exit 0
fi

echo "== $(date) start"
python3 -c 'import sys; assert sys.version_info >= (3,10), "Python 3.10+ required"'

[ -d .venv ] || python3 -m venv .venv
. .venv/bin/activate
pip install -q --upgrade pip
pip install -q -r requirements.txt

DUMP=changesets-latest.osm.bz2
echo "== $(date) download (resumes if interrupted)"
wget -c -q --show-progress "https://planet.openstreetmap.org/planet/$DUMP"
DUMP_DATE=$(date -r "$DUMP" +%Y-%m-%d)

if [ ! -f users.parquet ]; then
  echo "== $(date) parse (a few hours)"
  python osm_newcomer_cohorts.py parse "$DUMP" users.parquet
fi

echo "== $(date) analysis (break 2022-12, placebo 2018-12)"
python osm_newcomer_cohorts.py analyse users.parquet results/ --start 2015-01 --break 2022-12 --dump-date "$DUMP_DATE"
echo "== $(date) done. Results in $(pwd)/results"
