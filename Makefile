PY := .venv/bin/python

.PHONY: setup test calibrate pilot experiments figures clean-stack

setup:
	python3 -m venv .venv
	.venv/bin/pip install -r requirements-analysis.txt
	docker compose build

test:
	.venv/bin/pytest -q tests/

calibrate:
	$(PY) experiments/calibrate.py

pilot:
	$(PY) experiments/run.py --grid pilot

experiments:
	$(PY) experiments/run.py --grid main
	$(PY) experiments/run.py --grid special
	$(PY) experiments/run.py --grid sensitivity

figures:
	$(PY) analysis/make_figures.py
	$(PY) analysis/make_tables.py

clean-stack:
	docker compose down --remove-orphans
