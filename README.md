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
curl http://localhost:8080/healthz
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

Stop the stack while preserving data with `docker compose down`. The following
command is **destructive** and permanently deletes the local database, Redis,
and object-storage volumes:

```sh
docker compose down -v
```

This is an MVP runbook. It does not claim that the repository's full test suite
or browser/visual QA has been run.

