# Hybrid ECL: common commands. Python via uv, web via npm.
UV ?= $(shell command -v uv 2>/dev/null || echo $(HOME)/Library/Python/3.9/bin/uv)
NPM ?= npm

.PHONY: install seed test lint format run api web clean ecl close e2e replay reproduce demo demo-build

install:
	$(UV) sync --python 3.12
	cd web && $(NPM) install

seed:
	$(UV) run python -m db.seed

test:
	$(UV) run pytest -q

lint:
	$(UV) run ruff check .
	$(UV) run ruff format --check .
	$(UV) run mypy
	cd web && $(NPM) run lint && $(NPM) run typecheck

format:
	$(UV) run ruff format .
	$(UV) run ruff check --fix .

api:
	$(UV) run uvicorn api.main:app --reload --port 8000

web:
	cd web && $(NPM) run dev

run:
	$(MAKE) -j2 api web

clean:
	rm -rf data/*.duckdb .pytest_cache .mypy_cache .ruff_cache web/dist

ecl:
	$(UV) run python -m db.runner

close:
	$(UV) run python -m db.close

e2e:
	cd web && $(NPM) run e2e

replay:
	$(UV) run python -m db.replay

reproduce:
	$(UV) run python -m db.reproduce $(RUN)

demo:
	$(UV) run python -m db.demo

demo-build:
	cd web && VITE_DEMO=1 $(NPM) run build
