#!/bin/sh
# Stop the experiment grid right now. The run in progress is discarded (it has
# no meta.json) and is redone automatically by grid_resume.sh; finished runs are kept.
cd "$(dirname "$0")/.."
pkill -f "run[.]py --grid" 2>/dev/null
ids=$(docker ps -q --filter name=thg-locust-run)
[ -n "$ids" ] && docker rm -f $ids >/dev/null
echo "=== paused $(date) ===" >> data/grid_log.txt
echo "Paused. Finished runs are kept. Safe to close the lid."
