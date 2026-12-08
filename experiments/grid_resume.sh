#!/bin/sh
# Start (or resume) the full grid in the background, detached from the terminal.
# Runs with a valid meta.json are skipped; interrupted or damaged runs are redone.
cd "$(dirname "$0")/.."
if pgrep -f "run[.]py --grid" >/dev/null; then echo "Already running."; exit 0; fi
colima status >/dev/null 2>&1 || colima start
P=.venv/bin/python
echo "=== resumed $(date) ===" >> data/grid_log.txt
nohup caffeinate -i sh -c "$P experiments/run.py --grid main; $P experiments/run.py --grid special; $P experiments/run.py --grid sensitivity; $P experiments/run.py --grid main; $P experiments/run.py --grid special; $P experiments/run.py --grid sensitivity" >> data/grid_log.txt 2>&1 < /dev/null &
echo "Running. Progress: tail -f data/grid_log.txt"
