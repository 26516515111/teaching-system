CONDA_ENV ?= Teach
ARTIFACTS_CONDA_ENV ?= Teach-artifacts
DATABASE_URL ?= postgresql+psycopg://teaching_learning:teaching_learning@localhost:5432/teaching_learning_test

export DATABASE_URL

ifeq ($(OS),Windows_NT)
NPM ?= npm.cmd
else
NPM ?= npm
endif

.PHONY: check check-backend db-down db-up install-artifacts-env install-backend install-frontend migrate mvp-down mvp-seed mvp-up smoke-student smoke-teacher test-smoke

check: check-backend

check-backend:
	conda run -n $(CONDA_ENV) python -m pytest -W error -c backend/pyproject.toml backend/tests
	conda run -n $(CONDA_ENV) python -m ruff check --config backend/pyproject.toml backend/src backend/tests backend/alembic
	conda run -n $(CONDA_ENV) python -m ruff format --check --config backend/pyproject.toml backend/src backend/tests backend/alembic
	conda run -n $(CONDA_ENV) python -m mypy --config-file backend/pyproject.toml backend/src

db-up:
	docker compose up -d postgres

db-down:
	docker compose down

install-backend:
	conda run -n $(CONDA_ENV) python -m pip install -c backend/constraints.txt -e "backend[dev]"

install-artifacts-env:
	conda env update --file environment-artifacts.yml --prune
	conda run -n $(ARTIFACTS_CONDA_ENV) python -m pip install -c backend/constraints.txt -e "backend[dev]"

migrate:
	conda run -n $(CONDA_ENV) python -m alembic -c backend/alembic.ini upgrade head

install-frontend:
	$(NPM) --prefix frontend ci

test-smoke:
	conda run -n $(CONDA_ENV) python -m pytest -c backend/pyproject.toml backend/tests/api/test_health.py
	$(NPM) --prefix frontend test -- --run

mvp-up:
	docker compose up -d --build

mvp-seed:
	docker compose exec api python -m teaching_learning.seed

mvp-down:
	docker compose down

smoke-teacher:
	conda run -n $(CONDA_ENV) python scripts/smoke_teacher.py

smoke-student:
	conda run -n $(CONDA_ENV) python scripts/smoke_student.py
