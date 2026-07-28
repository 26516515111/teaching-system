CONDA_ENV ?= Teach
ARTIFACTS_CONDA_ENV ?= Teach-artifacts
DATABASE_URL ?= postgresql+psycopg://teaching_learning:teaching_learning@localhost:5432/teaching_learning_test
E2E_BASE_URL ?= http://localhost:8080

export DATABASE_URL
export E2E_BASE_URL

ifeq ($(OS),Windows_NT)
NPM ?= npm.cmd
PYTEST_BASETEMP ?= --basetemp=.pytest-verify
else
NPM ?= npm
PYTEST_BASETEMP ?=
endif

# The artifact renderer tests (tests/unit/artifacts) require WeasyPrint plus
# the pinned Noto CJK font, which live in the separate Teach-artifacts env, so
# the main backend run excludes them and verify-artifacts covers them instead.
BACKEND_TEST_DIRS := backend/src backend/tests backend/alembic
BACKEND_TESTS := backend/tests --ignore=backend/tests/unit/artifacts

.PHONY: check check-backend verify verify-backend verify-frontend verify-artifacts verify-e2e e2e db-down db-up install-artifacts-env install-backend install-frontend migrate mvp-down mvp-seed mvp-up smoke-student smoke-teacher test-smoke

check: check-backend

check-backend:
	conda run -n $(CONDA_ENV) python -m pytest -W error -c backend/pyproject.toml $(PYTEST_BASETEMP) $(BACKEND_TESTS)
	conda run -n $(CONDA_ENV) python -m ruff check --config backend/pyproject.toml $(BACKEND_TEST_DIRS)
	conda run -n $(CONDA_ENV) python -m ruff format --check --config backend/pyproject.toml $(BACKEND_TEST_DIRS)
	conda run -n $(CONDA_ENV) python -m mypy --config-file backend/pyproject.toml backend/src

# Full quality matrix: backend lint/types/tests, frontend lint/format/types/
# unit tests/build, artifact renderer tests, and the Playwright journeys against
# the live Compose stack. Run `mvp-up` first so the E2E leg can reach the app.
verify: verify-backend verify-frontend verify-artifacts verify-e2e

verify-backend:
	conda run -n $(CONDA_ENV) python -m ruff check --config backend/pyproject.toml $(BACKEND_TEST_DIRS)
	conda run -n $(CONDA_ENV) python -m ruff format --check --config backend/pyproject.toml $(BACKEND_TEST_DIRS)
	conda run -n $(CONDA_ENV) python -m mypy --config-file backend/pyproject.toml backend/src
	conda run -n $(CONDA_ENV) python -m pytest -W error -c backend/pyproject.toml $(PYTEST_BASETEMP) $(BACKEND_TESTS)
	conda run -n $(CONDA_ENV) python -m compileall -q backend/src

verify-frontend:
	$(NPM) --prefix frontend ci
	$(NPM) --prefix frontend run lint
	$(NPM) --prefix frontend run format
	$(NPM) --prefix frontend run typecheck
	$(NPM) --prefix frontend run test -- --run
	$(NPM) --prefix frontend run build

# Renderer tests need WeasyPrint 66 and the pinned Noto CJK font; install the
# separate env once with `install-artifacts-env` before running this leg.
verify-artifacts:
	conda run -n $(ARTIFACTS_CONDA_ENV) python -m pytest -c backend/pyproject.toml $(PYTEST_BASETEMP) backend/tests/unit/artifacts

# Playwright journeys drive the real Compose stack; `mvp-up` must have brought
# all five services to healthy first. The chromium browsers ship with the
# @playwright/test install; `npx playwright install --with-deps chromium` is
# the one-time bootstrap on a fresh Linux machine.
e2e verify-e2e:
	$(NPM) --prefix frontend ci
	$(NPM) --prefix frontend exec -- playwright install chromium
	$(NPM) --prefix frontend run e2e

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
