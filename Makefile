CONDA_ENV ?= Teach

ifeq ($(OS),Windows_NT)
NPM ?= npm.cmd
else
NPM ?= npm
endif

.PHONY: check-backend install-frontend test-smoke

check-backend:
	conda run -n $(CONDA_ENV) python -m pytest -W error -c backend/pyproject.toml backend/tests
	conda run -n $(CONDA_ENV) python -m ruff check --config backend/pyproject.toml backend/src backend/tests
	conda run -n $(CONDA_ENV) python -m mypy --config-file backend/pyproject.toml backend/src

install-frontend:
	$(NPM) --prefix frontend ci

test-smoke:
	conda run -n $(CONDA_ENV) python -m pytest -c backend/pyproject.toml backend/tests/api/test_health.py
	$(NPM) --prefix frontend test -- --run
