# TeachingLearning MVP

This repository contains a runnable local MVP: React/nginx, FastAPI, a Celery
worker with an outbox dispatcher, PostgreSQL/pgvector, and Redis. The default
Compose configuration uses deterministic offline providers and must not be used
as a production configuration.

## Run the MVP

Copy `.env.example` to `.env` if you want to customize ports or local-only
credentials, then start from the repository root:

```sh
docker compose up -d --build
docker compose ps
docker compose exec worker celery -A teaching_learning.celery_app:celery_app inspect ping
```

The API container alone upgrades PostgreSQL to Alembic head and runs the
idempotent seed before starting. To rerun the seed explicitly:

```sh
docker compose exec api python -m teaching_learning.seed
```

Seed output includes the generated database IDs. Stable local credentials are:

- Teacher: `mvp_teacher` / `TeacherMvp!2026`
- Student: `mvp_student` / `StudentMvp!2026`
- Course invite: `TEACHING-MVP-2026`

Open <http://localhost:8080>. Health endpoints/commands:

```sh
curl http://localhost:8080/api/health
docker compose ps
```

After installing the locked backend environment in Conda `Teach`, run the two
non-interactive API smoke clients:

```sh
conda run -n Teach python scripts/smoke_teacher.py --base-url http://localhost:8080 --timeout 120
conda run -n Teach python scripts/smoke_student.py --base-url http://localhost:8080 --timeout 120
```

They print task/thread IDs, status transitions, and downloaded Artifact IDs,
and exit non-zero on any contract failure. The teacher client opens DOCX/PPTX
archives; the student client validates non-empty Markdown and parses PDF text.

## Verify

The full quality matrix covers backend static checks and tests, frontend
formatting/lint/type checks/unit tests/build, artifact renderer tests, and the
live Playwright journeys. Start the Compose stack before the E2E leg:

```sh
make verify
```

On Windows, where `conda run` is unavailable, call the configured environment
interpreters directly for backend checks. The standalone E2E target is
self-contained and can be run with:

```sh
mingw32-make verify-e2e
```

It installs the locked frontend dependencies and Chromium before driving the
teacher and student journeys. Each browser journey downloads the generated
artifacts and verifies the downloaded filename and non-empty content.

Stop the stack while preserving data with `docker compose down`. The following
command is **destructive** and permanently deletes the local database, Redis,
and object-storage volumes:

```sh
docker compose down -v
```

The local verification matrix was run on 2026-07-21: 368 backend tests, 22
artifact renderer tests, 29 frontend unit tests, and two browser E2E journeys
passed. The GitHub Actions workflow remains the authoritative verification on a
fresh hosted runner.
