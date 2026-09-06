-include .env.local

CONDA_ENV ?= Teach
DATABASE_URL ?= postgresql+psycopg://teaching_learning:teaching_learning@localhost:5432/teaching_learning
APP_DATABASE_URL ?= $(DATABASE_URL)
TEST_DATABASE_URL ?= postgresql+psycopg://teaching_learning:teaching_learning@127.0.0.1:15432/teaching_learning_test
E2E_BASE_URL ?= http://localhost:8080
LOCAL_API_HOST ?= 127.0.0.1
LOCAL_API_PORT ?= 8000
LOCAL_FRONTEND_HOST ?= 127.0.0.1
LOCAL_FRONTEND_PORT ?= 5173

export E2E_BASE_URL

ifeq ($(OS),Windows_NT)
NPM ?= npm.cmd
PYTEST_BASETEMP ?= --basetemp=.pytest-verify
else
NPM ?= npm
PYTEST_BASETEMP ?=
endif

# Host checks use the existing Teach environment. Native PDF/font validation
# runs inside the API image, where the Linux WeasyPrint libraries are pinned.
BACKEND_TEST_DIRS := backend/src backend/tests backend/alembic
BACKEND_TESTS := backend/tests --ignore=backend/tests/unit/artifacts

.PHONY: check check-backend verify verify-backend verify-frontend verify-artifacts verify-e2e verify-local verify-compose verify-precommit verify-release level-2 level-3 release-build release-up release-health release-migrations release-persistence release-fonts release-nonroot release-smoke release-e2e e2e db-down db-up test-db local-infra local-requirements local-migrate local-seed local-api local-worker local-frontend install-frontend migrate mvp-down mvp-seed mvp-up smoke-student smoke-teacher test-smoke

# These targets encode ordered lifecycle gates and must not run their
# prerequisites concurrently, even when the caller enables `make -j`.
.NOTPARALLEL: verify verify-local verify-compose verify-precommit verify-release

check: check-backend

check-backend: export DATABASE_URL := $(TEST_DATABASE_URL)
check-backend:
	conda run -n $(CONDA_ENV) python -m pytest -W error -c backend/pyproject.toml $(PYTEST_BASETEMP) $(BACKEND_TESTS)
	conda run -n $(CONDA_ENV) python -m ruff check --config backend/pyproject.toml $(BACKEND_TEST_DIRS)
	conda run -n $(CONDA_ENV) python -m ruff format --check --config backend/pyproject.toml $(BACKEND_TEST_DIRS)
	conda run -n $(CONDA_ENV) python -m mypy --config-file backend/pyproject.toml backend/src

# Full quality matrix: backend lint/types/tests, frontend lint/format/types/
# unit tests/build, artifact renderer tests, and the Playwright journeys against
# the live Compose stack. Run `mvp-up` first so the E2E leg can reach the app.
verify: verify-local verify-compose

# Tier 2: local static checks plus the complete Compose acceptance suite.
verify-local: test-db verify-backend verify-frontend

# Tier 2 must stay deterministic and offline even when a developer's .env
# deliberately enables real providers. Target-specific exports are inherited
# by every prerequisite, while release targets continue to honor .env.
verify-compose: export FAKE_PROVIDERS := true
verify-compose: mvp-up mvp-seed verify-artifacts test-smoke smoke-student smoke-teacher verify-e2e

# Tier 2: run before submitting a change. This leaves Compose volumes intact;
# use `mvp-down` explicitly when the complete stack is no longer needed.
verify-precommit: verify-local verify-compose

level-2: verify-precommit
verify-backend: export DATABASE_URL := $(TEST_DATABASE_URL)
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

# Validate the native renderer stack in the API image. The student/teacher
# smoke clients below cover the complete generated-artifact download paths.
verify-artifacts:
	docker compose exec -T api python -c "from teaching_learning.artifacts.pdf import verified_font_path; from weasyprint import HTML; assert verified_font_path().is_file(); assert HTML(string='<p>artifact check</p>').write_pdf()"

# Playwright journeys drive the real Compose stack; `mvp-up` must have brought
# all five services to healthy first. The chromium browsers ship with the
# @playwright/test install; `npx playwright install --with-deps chromium` is
# the one-time bootstrap on a fresh Linux machine.
e2e verify-e2e:
	$(NPM) --prefix frontend ci
	$(NPM) --prefix frontend exec -- playwright install chromium
	$(NPM) --prefix frontend run e2e

# Tier 3: release checks use freshly built images while preserving named
# volumes. They verify the migration path, a storage-volume restart, bundled
# CJK font readability, and the backend container's non-root user.
verify-release: release-build release-up release-health release-migrations release-persistence release-fonts release-nonroot release-smoke release-e2e

level-3: verify-release

release-build:
	docker compose build --no-cache

release-up:
	docker compose up -d --wait

release-health:
	docker compose exec -T api python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=5).read()"

release-migrations:
	docker compose exec -T api python -m alembic -c alembic.ini upgrade head
	docker compose exec -T api python -m alembic -c alembic.ini current

release-persistence:
	docker compose exec -T api sh -ec 'marker=/data/storage/.release-persistence-check; date > "$$marker"'
	docker compose up -d --wait --no-deps --force-recreate api
	docker compose exec -T api test -s /data/storage/.release-persistence-check
	docker compose exec -T api rm -f /data/storage/.release-persistence-check

release-fonts: verify-artifacts

release-nonroot:
	docker compose exec -T api python -c "import os; assert os.getuid() == 10001"
	docker compose exec -T worker python -c "import os; assert os.getuid() == 10001"

release-smoke: smoke-student smoke-teacher

release-e2e: verify-e2e

db-up:
	docker compose up -d postgres

db-down:
	docker compose down

test-db: export APP_DATABASE_URL := $(DATABASE_URL)
test-db: export DATABASE_URL := $(TEST_DATABASE_URL)
test-db: local-infra local-requirements
	conda run -n $(CONDA_ENV) python scripts/ensure_test_database.py
	conda run -n $(CONDA_ENV) python -m alembic -c backend/alembic.ini upgrade head

# Tier 1: day-to-day host-process development. Docker runs only PostgreSQL
# and Redis. All backend commands intentionally reuse the existing Teach env.
local-infra:
	docker compose up -d --wait postgres redis

local-requirements:
	conda run -n $(CONDA_ENV) python -c "from pathlib import Path; import celery, fastapi; assert Path('.env.local').is_file(), 'Copy .env.local.example to .env.local first'"

local-migrate: local-requirements
	conda run -n $(CONDA_ENV) python -m alembic -c backend/alembic.ini upgrade head

local-seed: local-requirements
	conda run -n $(CONDA_ENV) python -c "import runpy, sys; sys.path.insert(0, 'backend/src'); runpy.run_module('teaching_learning.seed', run_name='__main__')"

local-api: local-requirements
	conda run -n $(CONDA_ENV) python -m teaching_learning.api_cli teaching_learning.main:app --app-dir backend/src --reload --host $(LOCAL_API_HOST) --port $(LOCAL_API_PORT)

local-worker: local-requirements
	conda run -n $(CONDA_ENV) python -c "from pathlib import Path; Path('storage/celery').mkdir(parents=True, exist_ok=True)"
	conda run -n $(CONDA_ENV) python -c "import sys; sys.path.insert(0, 'backend/src'); from celery.__main__ import main; main()" -A teaching_learning.celery_app:celery_app worker -B --loglevel=INFO --hostname=celery@%h --statedb=storage/celery/worker.state --schedule=storage/celery/beat-schedule

local-frontend: local-requirements
	$(NPM) --prefix frontend run dev -- --host $(LOCAL_FRONTEND_HOST) --port $(LOCAL_FRONTEND_PORT)
migrate:
	conda run -n $(CONDA_ENV) python -m alembic -c backend/alembic.ini upgrade head

install-frontend:
	$(NPM) --prefix frontend ci

test-smoke:
	conda run -n $(CONDA_ENV) python -m pytest -c backend/pyproject.toml backend/tests/api/test_health.py
	$(NPM) --prefix frontend test -- --run

mvp-up:
	docker compose up -d --build --wait

mvp-seed:
	docker compose exec -T api python -m teaching_learning.seed

mvp-down:
	docker compose down

smoke-teacher:
	conda run -n $(CONDA_ENV) python scripts/smoke_teacher.py

smoke-student:
	conda run -n $(CONDA_ENV) python scripts/smoke_student.py
