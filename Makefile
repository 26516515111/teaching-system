CONDA_ENV ?= Teach

ifeq ($(OS),Windows_NT)
NPM ?= npm.cmd
else
NPM ?= npm
endif

.PHONY: install-frontend test-smoke

install-frontend:
	$(NPM) --prefix frontend ci

test-smoke:
	conda run -n $(CONDA_ENV) python -m pytest -c backend/pyproject.toml backend/tests/api/test_health.py
	$(NPM) --prefix frontend test -- --run
