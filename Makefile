# Deterministic Policy Engine — task runner.
#
# `make` targets assume a Python 3.11+ interpreter. Override the interpreter with
# `make run PY=python3` (or point PY at a venv). On Windows without `make`, the
# equivalent raw commands are documented in README.md (e.g. `python validate.py`).

PY ?= python

.PHONY: help setup run validate simulate serve test clean

help:
	@echo "Targets:"
	@echo "  setup     Create .venv and install pinned dependencies"
	@echo "  run       Execute the staged gateway pipeline (writes artifacts/)"
	@echo "  validate  Run the artifact + gate validation checks"
	@echo "  simulate  Run baseline vs strict policy and report decision deltas"
	@echo "  serve     Start the local web UI (dashboard + human review)"
	@echo "  test      Run the pytest unit test suite"
	@echo "  clean     Remove generated artifacts"

setup:
	$(PY) -m venv .venv
	./.venv/Scripts/python -m pip install --upgrade pip || .venv/bin/python -m pip install --upgrade pip
	./.venv/Scripts/python -m pip install -r requirements.txt || .venv/bin/python -m pip install -r requirements.txt

run:
	$(PY) -m dp_engine

validate:
	$(PY) validate.py

simulate:
	$(PY) -m dp_engine --simulate policy_config_strict.json

serve:
	$(PY) -m dp_engine --serve --port 8137

test:
	$(PY) -m pytest -q

clean:
	$(PY) -c "import shutil, pathlib; shutil.rmtree(pathlib.Path('artifacts'), ignore_errors=True); print('removed artifacts/')"
