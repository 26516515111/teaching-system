# TeachingLearning MVP

This repository contains a runnable local MVP: React/nginx, FastAPI, a Celery
worker with an outbox dispatcher, PostgreSQL/pgvector, and Redis. The default
Compose configuration uses deterministic offline providers and must not be used
as a production configuration.

Agent Memory 的迁移、初始化、开关和故障恢复顺序见
[`docs/guides/agent-memory-operations.md`](docs/guides/agent-memory-operations.md)。

## 开发工作流

本项目采用三级开发模型。日常开发只让 Docker Compose 承担 PostgreSQL/pgvector
和 Redis；Vite、FastAPI、Celery Worker 都在宿主机运行，以获得 HMR、`--reload`
和 IDE 调试体验。所有本机 Python 命令必须复用已有 Conda `Teach` 环境，并且只能
通过 `conda run -n Teach ...` 调用：**严禁执行 `conda create`、`conda env create`、
`conda env update`、`conda install` 或任何创建、更新、重建 `Teach` 环境的命令。**

### 第一级：日常本机开发

`.env` 是 Compose 专用配置，保留其中容器服务名（`postgres`、`redis`）不变。
首次本机开发只需复制本机覆盖文件：

```powershell
Copy-Item .env.local.example .env.local
```

`.env.local` 已被 Git 忽略，并覆盖 Compose 使用的 `.env` 中的本机进程配置。
其中 `DATABASE_URL` 指向 `127.0.0.1:5432`，`REDIS_URL` 指向
`127.0.0.1:6393`；不要将容器服务名 `postgres` 或 `redis` 写入该文件。API 和
Worker 必须使用相同的 `STORAGE_ROOT`，以便共享上传文件与生成的产物。打开四个
终端，并在仓库根目录分别运行：

`TEST_DATABASE_URL` 必须显式指向独立测试库，不能与 `DATABASE_URL` 相同；预置
脚本会在运行迁移前强制检查这一隔离条件。

如果 Compose `.env` 设置了非默认 `POSTGRES_PORT`，须把 `.env.local` 中
`DATABASE_URL` 和 `TEST_DATABASE_URL` 的端口都改为同一个值；例如本机映射为
`15432` 时二者都应连接 `127.0.0.1:15432`（数据库名仍分别保持开发库和
`teaching_learning_test`）。

```powershell
# 终端 1：仅启动 PostgreSQL/pgvector 和 Redis；再迁移和写入演示数据
make local-infra
make local-migrate
make local-seed

# 终端 2：API
make local-api

# 终端 3：Worker
make local-worker

# 终端 4：前端
make local-frontend
```

打开 <http://127.0.0.1:5173>。Vite 会把浏览器发往 `/api`（以及开发所需的
`/metrics`）的请求代理到
`VITE_DEV_API_PROXY_TARGET`（默认 `http://127.0.0.1:8000`）；API 和 Worker
必须使用同一个 `STORAGE_ROOT`。若端口被占用，可停止冲突进程，或用
`make local-api LOCAL_API_PORT=8001` / `make local-frontend LOCAL_FRONTEND_PORT=5174`
覆盖监听端口；同时必须把 `.env.local` 中的 `VITE_DEV_API_PROXY_TARGET` 和
`FRONTEND_ORIGINS` 改成对应端口。

### 第二级：提交前验收

先在本机环境执行静态检查、单元测试和前端构建：

```sh
make verify-local
```

该目标会先等待 PostgreSQL/Redis 健康，幂等创建 `teaching_learning_test`，并将
其迁移到 Alembic head；已存在时不会重建或清空测试库，也不会删除卷。

执行完整 Compose 验收前，必须先停止第一级启动的本机 API、Worker 和 Vite；否则
API/Vite 会与容器争用 `8000/5173` 端口，同时运行两个 Worker/Beat 还会重复消费
任务。PostgreSQL 和 Redis 无需手工停止，Compose 会复用并扩展当前项目。

再以完整 Compose 栈验证实际服务、Smoke 客户端和 Playwright：

```sh
make verify-compose
```

该目标会在自身及其子步骤中强制使用 `FAKE_PROVIDERS=true`，使提交前验收离线、
可重复且不受个人 `.env` 中真实模型配置或网络延迟影响；它不会改写 `.env`。
第三级 `verify-release` 仍按 `.env` 验证准备发布的实际 Provider 配置。

Windows `Teach` 不补装 Pango/GObject；`verify-compose` 会在 API 镜像内检查
WeasyPrint 与 Noto CJK 字体，并通过 Smoke 验证生成产物。

`make verify-precommit` 会依次执行上述两级提交前检查。以上任何命令都不会自动
删除数据卷；完成后如需停止完整栈，显式执行 `docker compose down`。

### 第三级：发布前镜像验收

发布前在可接受的维护窗口运行：

```sh
make verify-release
```

它从无缓存镜像构建开始，启动完整栈，检查 Alembic 升级、存储卷经 API 重建后的
持久化、容器内 Noto CJK 字体可读，以及 API/Worker 以 UID `10001`（非 root）
运行。该流程不隐式清理数据：不会执行 `docker compose down -v`，也不会删除已有
业务卷；需要清理时必须由维护者显式操作。

## Run the Compose MVP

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

本机后端检查也必须通过已有 `Teach` 环境的 `conda run -n Teach` 运行；若该命令
不可用，应先修复 Conda 的可用性，不要改用其他解释器或创建替代环境。独立 E2E
目标可运行为：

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
