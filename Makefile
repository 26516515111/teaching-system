CONDA_ENV ?= Teach

.PHONY: test-smoke

test-smoke:
	conda run -n $(CONDA_ENV) python -m pytest -c backend/pyproject.toml backend/tests/api/test_health.py
	npm.cmd --prefix frontend test -- --run
