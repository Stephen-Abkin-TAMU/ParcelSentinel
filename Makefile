# ParcelSentinel developer commands. Everything here runs with no hardware and no secrets.
PY ?= python3

.PHONY: help install test test-edge test-worker lint sim fixtures dev

help:
	@echo "make install      install Python (edge) and Node (worker) dependencies"
	@echo "make test         run edge (pytest) and worker (vitest) tests"
	@echo "make sim          run all six scenarios end to end in SIM mode"
	@echo "make fixtures     (re)generate synthetic test clips in tests/fixtures/"
	@echo "make lint         ruff for Python"
	@echo "make dev          run the Worker + dashboard locally (wrangler dev, local D1/R2)"

install:
	$(PY) -m pip install -e ".[dev]"
	npm install

test: test-edge test-worker

test-edge:
	$(PY) -m pytest

test-worker:
	npm test

lint:
	$(PY) -m ruff check edge tests

sim:
	SIM=1 $(PY) -m edge.sim

fixtures:
	$(PY) -m edge.sim.fixtures --force

dev:
	npm run dev
