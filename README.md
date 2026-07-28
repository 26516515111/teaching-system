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

## Switch to real AI and object storage

With `FAKE_PROVIDERS=false`, task execution uses Chat for course understanding
and teacher/student content generation, while document ingestion uses the
separate Embedding service. The two services may use different base URLs,
models, and API keys.

The default `FAKE_PROVIDERS=true` + `STORAGE_BACKEND=local` stack is for local
demos only. To run against real OpenAI-compatible chat/embedding and an
S3-compatible bucket, drop the relevant variables into `.env` and rebuild:

```sh
docker compose up -d --build api worker
```

Minimal `.env` for real providers (full list and tuning knobs in
[`docs/guides/LLM配置说明.md`](docs/guides/LLM配置说明.md)):

```env
FAKE_PROVIDERS=false
CHAT_API_KEY=chat-service-key
CHAT_BASE_URL=https://chat-provider.example/v1
CHAT_MODEL=chat-model-name
EMBEDDING_API_KEY=embedding-service-key
EMBEDDING_BASE_URL=https://embedding-provider.example/v1
EMBEDDING_MODEL=embedding-model-name
EMBEDDING_DIMENSION=4096
TAVILY_API_KEY=tvly-...

STORAGE_BACKEND=s3
STORAGE_S3_ENDPOINT_URL=https://s3.example.com
STORAGE_S3_BUCKET=teaching-learning-prod
STORAGE_S3_REGION=us-east-1
STORAGE_S3_ACCESS_KEY_ID=AKIA...
STORAGE_S3_SECRET_ACCESS_KEY=...
STORAGE_S3_USE_TLS=true
STORAGE_S3_USE_PATH_STYLE=false
```

A bundled MinIO service is available for local/pre-prod S3 testing; it is
opt-in via the `storage-s3` profile:

```sh
docker compose --profile storage-s3 up -d --build
```

Setting `APP_ENV=production` enables strict startup validation: any missing
chat/embedding/tavily key, any non-S3 storage backend, or any missing S3
bucket/credentials will refuse to boot. See
[`docs/guides/启动与登录指南.md`](docs/guides/启动与登录指南.md) for the full startup guide
and [`docs/guides/LLM配置说明.md`](docs/guides/LLM配置说明.md) for troubleshooting tables
covering budget exhaustion, circuit-open errors, and migration from local to
S3 storage.
