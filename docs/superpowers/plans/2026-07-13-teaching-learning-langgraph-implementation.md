# TeachingLearning LangGraph Platform Implementation Plan

> **For agentic workers:** During the MVP-first phase, use `superpowers:executing-plans` and implementation subagents as needed. Do not run per-task specification review or code review. Targeted implementation checks are still required. After all planned product features are implemented, run the unified review and full verification phase defined below. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the approved full-stack teaching platform with durable LangGraph workflows for course ingestion, student review, teacher preparation, role-owned approval, and artifact export.

**Architecture:** Use a modular Python monolith shared by FastAPI and a Celery worker, with PostgreSQL/pgvector as the durable data and checkpoint store and Redis as the queue/event transport. A React/TypeScript SPA provides course management, a workflow console, online exercises, approvals, and downloads; all external AI and search calls sit behind injectable provider interfaces.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy 2, Alembic, Pydantic 2, LangGraph, Celery, Redis, PostgreSQL/pgvector, React 19, TypeScript, Vite, TanStack Query, React Router, Tailwind CSS, Radix UI, Lucide, Pytest, Vitest, Playwright, Docker Compose.

---

## MVP 优先执行策略（2026-07-18 起生效）

本节覆盖本计划中旧的“每个 Task 完成后立即进行规格审查和代码审查”的执行方式。项目目标和最终功能范围不缩减，只调整交付顺序：先完成一个使用真实目标架构的最小可运行原型，再补齐剩余功能，最后统一进行项目审查、代码审查和完整测试。

### 1. 执行原则

- MVP 阶段保留 FastAPI、PostgreSQL/pgvector、Redis、Celery、LangGraph checkpoint 和 React 前端，不使用只存在于前端的 Stub 流程替代核心后端链路。
- Fake Chat、Embedding、Search 和 Object Storage Provider 可用于本地原型，避免 MVP 依赖公网模型或搜索服务；Provider 接口保持与生产适配器一致。
- Task 12-18 开发期间不派发规格审查 Agent 或代码审查 Agent，不执行跨仓库的全面审查，也不因 Minor/风格问题阻塞原型推进。
- 实现 Agent 可以并行处理文件互不重叠的独立任务；同一模块或共享迁移必须串行，避免污染隔离 worktree。
- 每个开发步骤仍需运行与改动直接相关的最小验证，例如目标测试文件、模块导入、迁移 head、TypeScript typecheck 或生产 build。轻量验证只证明当前改动可继续集成，不等同于完整测试通过。
- 临时技术债、兼容性限制和未执行的验证必须记录在 `docs/project/日志.md`；不得用删除测试、吞掉异常或绕过真实数据流的方式制造“可运行”假象。

### 2. 最小 MVP 功能边界

MVP 必须在本地 Compose/Fake Provider 模式下跑通以下真实纵向闭环：

1. **五服务启动**：`frontend`、`api`、`worker`、`postgres`、`redis` 均可启动并通过基本健康检查，数据库可升级到当前 Alembic head。
2. **教师入口**：教师注册/登录，创建课程，上传一份受支持资料，资料完成解析与向量入库。
3. **学生入口**：学生注册/登录，通过邀请码加入课程，能够看到课程和已就绪资料。
4. **学生复习旅程**：创建学生复习任务，LangGraph 使用相同 `thread_id` 在 `waiting_answer` 暂停；学生提交答案后恢复评分，必要时生成补救内容，随后进入本人审批并完成。
5. **教师备课旅程**：创建教师备课任务，生成同一版本的教学目标、教案、课件、讲稿和引用，质量检查通过后进入教师本人审批并完成。
6. **运行时闭环**：任务由 Celery 执行，Redis 传递队列/事件，PostgreSQL 保存任务状态、outbox、版本和 checkpoint；SSE 至少能把 running、waiting、completed、failed 状态同步给前端。
7. **产物闭环**：学生可下载 Markdown 或 PDF，教师可下载 DOCX 或 PPTX；下载必须来自本人已批准版本。MVP 只要求在锁定的 `Teach-artifacts`/Compose 环境内可重复生成并可被对应解析器打开，跨操作系统字节一致性留最终审查确认。
8. **最小安全边界**：认证、CSRF、角色所有权、跨账号 404、幂等键冲突和安全下载头保持有效；完整日志脱敏、指标覆盖和 RFC 9457 一致性可在 MVP 冒烟通过后继续补齐。

### 3. MVP 实施顺序

- [x] **MVP-A：收束 Task 12** — 保留现有 Artifact 基础实现，完成固定 CJK 字体环境契约、PDF 冒烟和当前脏改动提交；不再进行 Task 12 阶段审查。
- [x] **MVP-B：完成 Task 13** — 组合父图、真实 PostgreSQL checkpoint、角色路由、可选搜索以及答题/审批恢复。
- [x] **MVP-C：完成 Task 14** — 提供任务 API、Celery worker、resume outbox、SSE 和 redelivery-safe 执行。
- [x] **MVP-D：完成 Task 16** — 在现有 Task 15 前端上接入任务创建、时间线、在线答题、审批、引用与下载。
- [x] **MVP-E：补齐 Task 17 的 MVP 必需项** — 只先完成会阻止安全本地演示的 Origin/CSRF、权限、稳定错误响应和关键审计事件；其余可观测性随后继续实现。
- [x] **MVP-F：完成 Task 18 原型运行面** — Compose、Fake Provider seed、健康检查、最小 README 和两条原型冒烟脚本。
- [x] **MVP-G：执行原型冒烟** — 在干净 Compose 数据卷上分别跑通教师和学生旅程，记录命令、关键任务 ID、thread ID、状态转换和产物解析结果。

### 4. MVP 阶段轻量验证门禁

每个 Task 只执行以下与当前集成直接相关的验证，不运行 `make verify` 或全量测试矩阵：

- 后端：改动模块的目标 Pytest、`python -m compileall`、相关 Ruff/Mypy；有迁移时只确认单一 Alembic head，并在 Compose 可用后执行向前升级。
- 前端：改动功能的目标 Vitest、`npm run typecheck`、`npm run build`。
- 运行时：目标 API 的单次成功请求和关键失败请求、worker 单任务执行、SSE 单客户端重连、对应 artifact 可打开。
- PDF：使用锁定字体环境生成中文样例，使用 `pypdf` 提取文字；MVP 不要求跨操作系统或不同原生库版本 SHA 相同。
- 阶段结束只提交实现和验证记录，不输出 `SPEC APPROVED`、`QUALITY APPROVED` 或“全量测试通过”结论。

### 5. MVP 完成判定

只有同时满足以下条件，才可称为“原型 MVP 可运行”：

- `docker compose up -d --build` 后五个服务处于 running/healthy；
- 教师和学生两条纵向旅程均通过真实 API、worker、checkpoint 和前端交互完成；
- 至少一个等待答案 checkpoint 和一个等待审批 checkpoint 能在后续请求中用相同 `thread_id` 恢复；
- 至少一个学生产物和一个教师产物能够下载并由对应解析器打开；
- 未发现阻断演示的 500、无限重试、重复版本、重复 artifact 或跨账号数据泄漏；
- 结果与所有已知限制已写入 `docs/project/日志.md` 和 README 的 MVP 运行章节。

### 6. 项目完成后的统一审查与测试

MVP 通过后继续完成计划中仍未实现或仅有原型实现的功能。只有 Task 1-18 的功能代码全部完成后，才开始统一质量阶段：

1. 逐条核对本计划和规格追踪表，进行一次完整项目规格审查；
2. 对认证、存储、LangGraph 状态、checkpoint、Celery/outbox、Artifact、SSE 和前端数据流进行跨模块代码审查；
3. 统一修复所有 Critical/Important，集中记录并处理适合本项目的 Minor；
4. 执行后端全量 Pytest、Ruff、format、strict Mypy、迁移 upgrade/downgrade/drift；
5. 执行前端全量 Vitest、typecheck、build 和 Playwright；
6. 执行 Compose、worker 重启恢复、幂等重放、跨账号 404、引用真实性、安全与视觉回归；
7. 所有整改完成后重新运行完整矩阵，最终结果写入 README、`docs/project/日志.md` 和交付说明。

---

## File Map

### Repository root

- `docker-compose.yml`: local and production-like service topology.
- `.env.example`: documented non-secret configuration.
- `Makefile`: repeatable setup, lint, test, migration, seed, and run commands.
- `README.md`: developer setup and operator workflow.
- `.github/workflows/ci.yml`: backend, frontend, build, and E2E quality gates.

### Backend

- `backend/pyproject.toml`: Python dependencies and tool configuration.
- `backend/alembic.ini`, `backend/alembic/`: database migration environment and revisions.
- `backend/src/teaching_learning/config.py`: validated environment settings.
- `backend/src/teaching_learning/db.py`: SQLAlchemy engine, sessions, and transaction helpers.
- `backend/src/teaching_learning/main.py`: FastAPI composition root.
- `backend/src/teaching_learning/celery_app.py`: worker composition root.
- `backend/src/teaching_learning/shared/`: IDs, timestamps, errors, pagination, audit, and idempotency.
- `backend/src/teaching_learning/identity/`: users, profiles, password hashing, token rotation, auth routes.
- `backend/src/teaching_learning/courses/`: courses, memberships, invite codes, policies, and routes.
- `backend/src/teaching_learning/knowledge/`: documents, parsers, chunking, vectors, ingestion graph, and routes.
- `backend/src/teaching_learning/providers/`: model, embeddings, Tavily, and object storage interfaces/adapters.
- `backend/src/teaching_learning/assessments/`: exercises, attempts, answers, scoring, and weaknesses.
- `backend/src/teaching_learning/approvals/`: approvals, ownership checks, idempotent resume commands.
- `backend/src/teaching_learning/artifacts/`: artifact models and Markdown/PDF/DOCX/PPTX renderers.
- `backend/src/teaching_learning/workflows/`: state schemas, nodes, subgraphs, parent graph, runner, and queue tasks.
- `backend/src/teaching_learning/tasks/`: task records, API routes, SSE, and progress events.
- `backend/tests/unit/`: pure behavior tests with fake providers.
- `backend/tests/integration/`: PostgreSQL, pgvector, Redis, checkpoint, and queue tests.
- `backend/tests/api/`: authentication, RBAC, upload, task, answer, approval, and download tests.
- `backend/tests/fixtures/`: deterministic documents and structured model responses.
- `backend/tests/support.py`: typed `ApiActors`, `CourseDto`, `TaskDto`, and `ArtifactDto` test contracts.
- `backend/tests/factories.py`: named payload/content builders used by API and graph tests.
- `backend/tests/fakes.py`: deterministic chat, embeddings, search, storage, and workflow fakes.
- `backend/tests/workflow_helpers.py`: `thread_config` and graph resume helpers.
- `backend/tests/conftest.py`: database, authenticated actor, course, task, and document fixtures.

### Frontend

- `frontend/package.json`: scripts and dependency lock boundary.
- `frontend/src/app/`: router, providers, layout, query client, and error boundary.
- `frontend/src/api/`: typed fetch client and endpoint modules.
- `frontend/src/features/auth/`: login, registration, session bootstrap.
- `frontend/src/features/courses/`: course list, create/join, members, and documents.
- `frontend/src/features/tasks/`: task creation, timeline, SSE state, versions, citations, and downloads.
- `frontend/src/features/assessment/`: online exercise form, submission, scores, and weaknesses.
- `frontend/src/features/approval/`: preview, decision, required feedback, and version history.
- `frontend/src/components/`: shared accessible controls and status presentation.
- `frontend/tests/`: Vitest component/integration tests.
- `frontend/tests/helpers.tsx`: router/query providers and named user/task builders.
- `frontend/e2e/`: Playwright teacher and student journeys.

---

### Task 1: Scaffold the Backend and Frontend Quality Baseline

**Files:**
- Create: `backend/pyproject.toml`
- Create: `backend/src/teaching_learning/__init__.py`
- Create: `backend/src/teaching_learning/main.py`
- Create: `backend/tests/api/test_health.py`
- Create: `backend/tests/support.py`
- Create: `backend/tests/factories.py`
- Create: `backend/tests/fakes.py`
- Create: `backend/tests/workflow_helpers.py`
- Create: `backend/tests/conftest.py`
- Create: `frontend/package.json`
- Create: `frontend/tsconfig.json`
- Create: `frontend/vite.config.ts`
- Create: `frontend/src/main.tsx`
- Create: `frontend/src/App.tsx`
- Create: `frontend/tests/app.test.tsx`
- Create: `frontend/tests/helpers.tsx`
- Create: `Makefile`
- Add: `docs/architecture/diagrams/*.png`

- [ ] **Step 1: Write failing backend and frontend smoke tests**

```python
# backend/tests/api/test_health.py
from fastapi.testclient import TestClient

from teaching_learning.main import app


def test_health_returns_service_status() -> None:
    response = TestClient(app).get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "teaching-learning-api"}
```

```tsx
// frontend/tests/app.test.tsx
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { App } from "../src/App";

describe("App", () => {
  it("renders the product name", () => {
    render(<App />);
    expect(screen.getByText("教学工作台")).toBeInTheDocument();
  });
});
```

- [ ] **Step 2: Run smoke tests and verify missing project configuration fails**

Run: `cd backend && python -m pytest tests/api/test_health.py -q`

Expected: FAIL because `teaching_learning.main` is not importable.

Run: `cd frontend && npm test -- --run`

Expected: FAIL because `package.json` and the Vite test environment do not exist.

- [ ] **Step 3: Add minimal project configuration and health implementations**

```python
# backend/src/teaching_learning/main.py
from fastapi import FastAPI

app = FastAPI(title="TeachingLearning API", version="0.1.0")


@app.get("/api/health", tags=["system"])
def health() -> dict[str, str]:
    return {"status": "ok", "service": "teaching-learning-api"}
```

```tsx
// frontend/src/App.tsx
export function App() {
  return <main><h1>教学工作台</h1></main>;
}
```

Configure `backend/pyproject.toml` with runtime dependencies, `pytest`, Ruff, Mypy, and a `src` package layout. Configure Vite, React, TypeScript, Vitest, Testing Library, ESLint, and Prettier in `frontend/package.json`.

Create initially empty, importable test-support modules. Later tasks add helpers at the same time as the domain types they construct; test snippets in this plan use those shared names instead of duplicating setup.

- [ ] **Step 4: Verify the baseline**

Run: `make test-smoke`

Expected: backend and frontend smoke tests PASS.

- [ ] **Step 5: Commit the scaffold**

```bash
git add Makefile backend frontend pic
git commit -m "chore: scaffold teaching platform"
```

### Task 2: Add Validated Settings, Database Sessions, and Migrations

**Files:**
- Create: `backend/src/teaching_learning/config.py`
- Create: `backend/src/teaching_learning/db.py`
- Create: `backend/src/teaching_learning/shared/models.py`
- Create: `backend/alembic.ini`
- Create: `backend/alembic/env.py`
- Create: `backend/alembic/versions/0001_enable_extensions.py`
- Test: `backend/tests/unit/test_config.py`
- Test: `backend/tests/integration/test_database.py`

- [ ] **Step 1: Write failing settings and database tests**

```python
def test_settings_reject_placeholder_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_SECRET_KEY", "change-me")
    with pytest.raises(ValueError, match="APP_SECRET_KEY"):
        Settings()


async def test_database_has_vector_extension(db_session: AsyncSession) -> None:
    enabled = await db_session.scalar(
        text("SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'vector')")
    )
    assert enabled is True
```

- [ ] **Step 2: Run tests and verify settings and session fixtures are absent**

Run: `cd backend && pytest tests/unit/test_config.py tests/integration/test_database.py -q`

Expected: FAIL with missing `Settings` and database fixtures.

- [ ] **Step 3: Implement settings, UUID/timestamp base mixins, and async sessions**

```python
class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    app_secret_key: SecretStr
    database_url: PostgresDsn
    redis_url: RedisDsn
    storage_root: Path = Path("storage")

    @field_validator("app_secret_key")
    @classmethod
    def reject_placeholder(cls, value: SecretStr) -> SecretStr:
        if value.get_secret_value() in {"change-me", "secret"}:
            raise ValueError("APP_SECRET_KEY must not be a placeholder")
        return value
```

The first migration enables `vector` and creates the Alembic version table. Test sessions use nested transactions and roll back after each test.

- [ ] **Step 4: Apply migrations and run tests**

Run: `make db-up && make migrate && cd backend && pytest tests/unit/test_config.py tests/integration/test_database.py -q`

Expected: PASS and `pg_extension.vector` is present.

- [ ] **Step 5: Commit database foundations**

```bash
git add backend/alembic.ini backend/alembic backend/src/teaching_learning/config.py backend/src/teaching_learning/db.py backend/src/teaching_learning/shared backend/tests
git commit -m "feat: add database and settings foundation"
```

### Task 3: Implement Local Authentication and Rotating Sessions

**Files:**
- Create: `backend/src/teaching_learning/identity/models.py`
- Create: `backend/src/teaching_learning/identity/schemas.py`
- Create: `backend/src/teaching_learning/identity/security.py`
- Create: `backend/src/teaching_learning/identity/service.py`
- Create: `backend/src/teaching_learning/identity/dependencies.py`
- Create: `backend/src/teaching_learning/identity/router.py`
- Create: `backend/alembic/versions/0002_identity.py`
- Test: `backend/tests/api/test_auth.py`
- Test: `backend/tests/unit/identity/test_security.py`
- Modify: `backend/tests/support.py`
- Modify: `backend/tests/factories.py`

- [ ] **Step 1: Write failing registration, login, and refresh replay tests**

```python
def test_register_login_and_me(client: TestClient) -> None:
    registration = client.post("/api/auth/register", json={
        "email": "student@example.test",
        "username": "student1",
        "password": "Correct-Horse-42",
        "role": "student",
        "display_name": "学生一",
        "grade": "高一",
        "learning_level": "基础",
    })
    assert registration.status_code == 201
    assert registration.json()["role"] == "student"
    assert client.post("/api/auth/login", json={
        "login": "student1", "password": "Correct-Horse-42"
    }).status_code == 204
    assert client.get("/api/auth/me").json()["email"] == "student@example.test"


def test_replayed_refresh_token_revokes_family(client: TestClient) -> None:
    old_refresh = register_and_login(client).cookies["refresh_token"]
    assert client.post("/api/auth/refresh").status_code == 204
    client.cookies.set("refresh_token", old_refresh)
    assert client.post("/api/auth/refresh").status_code == 401
```

- [ ] **Step 2: Run auth tests and verify routes are missing**

Run: `cd backend && pytest tests/api/test_auth.py tests/unit/identity/test_security.py -q`

Expected: FAIL with 404 responses and missing security functions.

- [ ] **Step 3: Implement users, Argon2id, access cookies, refresh rotation, and CSRF**

```python
class UserRole(StrEnum):
    TEACHER = "teacher"
    STUDENT = "student"


def hash_password(password: str) -> str:
    return password_hash.hash(password)


def verify_password(password: str, digest: str) -> bool:
    return password_hash.verify(password, digest)
```

Persist only refresh token digests and family IDs. On reuse, revoke every active token in that family. Set access and refresh cookies as `HttpOnly`, `Secure` outside development, and `SameSite=Lax`; require a matching CSRF header/cookie for state changes.

Add `ApiActors` to `backend/tests/support.py` as a frozen dataclass containing authenticated `teacher`, `student`, and `other_student` TestClients. Add `register_and_login()` to `backend/tests/factories.py` so auth tests use the same cookie setup.

- [ ] **Step 4: Run migration and auth tests**

Run: `make migrate && cd backend && pytest tests/api/test_auth.py tests/unit/identity/test_security.py -q`

Expected: PASS, duplicate email returns 409, wrong credentials return the same 401 response.

- [ ] **Step 5: Commit authentication**

```bash
git add backend/src/teaching_learning/identity backend/alembic/versions/0002_identity.py backend/tests/api/test_auth.py backend/tests/unit/identity
git commit -m "feat: add local role authentication"
```

### Task 4: Implement Courses, Invite Membership, and RBAC

**Files:**
- Create: `backend/src/teaching_learning/courses/models.py`
- Create: `backend/src/teaching_learning/courses/schemas.py`
- Create: `backend/src/teaching_learning/courses/policies.py`
- Create: `backend/src/teaching_learning/courses/service.py`
- Create: `backend/src/teaching_learning/courses/router.py`
- Create: `backend/alembic/versions/0003_courses.py`
- Test: `backend/tests/api/test_courses.py`
- Test: `backend/tests/unit/courses/test_policies.py`
- Modify: `backend/tests/support.py`
- Modify: `backend/tests/factories.py`

- [ ] **Step 1: Write failing teacher create and student join tests**

```python
def test_teacher_creates_course_and_student_joins(api: ApiActors) -> None:
    created = api.teacher.post("/api/courses", json={
        "name": "高中物理", "subject": "物理", "grade": "高一"
    })
    assert created.status_code == 201
    invite_code = created.json()["invite_code"]
    joined = api.student.post("/api/courses/join", json={"invite_code": invite_code})
    assert joined.status_code == 201
    assert joined.json()["course_id"] == created.json()["id"]


def test_student_cannot_create_course(api: ApiActors) -> None:
    assert api.student.post("/api/courses", json={
        "name": "越权课程", "subject": "物理", "grade": "高一"
    }).status_code == 403
```

- [ ] **Step 2: Run course tests and verify failures**

Run: `cd backend && pytest tests/api/test_courses.py tests/unit/courses/test_policies.py -q`

Expected: FAIL because course models and routes do not exist.

- [ ] **Step 3: Implement course ownership, hashed invite codes, and membership constraints**

```python
def require_course_teacher(course: Course, user: User) -> None:
    if user.role is not UserRole.TEACHER or course.teacher_id != user.id:
        raise ForbiddenError(code="course_teacher_required")


def rotate_invite(course: Course) -> str:
    plain = secrets.token_urlsafe(24)
    course.invite_digest = hashlib.sha256(plain.encode()).hexdigest()
    course.invite_rotated_at = utc_now()
    return plain
```

Add unique `(course_id, student_id)` membership and enforce a single owner teacher.

Add `CourseDto(id: UUID, invite_code: str)` and course/enrollment fixtures to the test support modules in this task.

- [ ] **Step 4: Apply migration and run RBAC tests**

Run: `make migrate && cd backend && pytest tests/api/test_courses.py tests/unit/courses/test_policies.py -q`

Expected: PASS, invite replay by the same student is idempotent, rotated codes fail.

- [ ] **Step 5: Commit courses**

```bash
git add backend/src/teaching_learning/courses backend/alembic/versions/0003_courses.py backend/tests/api/test_courses.py backend/tests/unit/courses
git commit -m "feat: add course membership and invites"
```

### Task 5: Add Object Storage and Secure Course Document Uploads

**Files:**
- Create: `backend/src/teaching_learning/providers/storage.py`
- Create: `backend/src/teaching_learning/knowledge/models.py`
- Create: `backend/src/teaching_learning/knowledge/schemas.py`
- Create: `backend/src/teaching_learning/knowledge/service.py`
- Create: `backend/src/teaching_learning/knowledge/router.py`
- Create: `backend/alembic/versions/0004_documents.py`
- Test: `backend/tests/unit/providers/test_storage.py`
- Test: `backend/tests/api/test_documents.py`

- [ ] **Step 1: Write failing storage traversal and upload authorization tests**

```python
def test_local_storage_ignores_untrusted_filename(tmp_path: Path) -> None:
    storage = LocalObjectStorage(tmp_path)
    key = storage.put_bytes("../../secret.txt", b"lesson")
    assert key.startswith("objects/")
    assert (tmp_path / key).read_bytes() == b"lesson"


def test_student_cannot_upload_course_document(api: ApiActors, course: CourseDto) -> None:
    response = api.student.post(
        f"/api/courses/{course.id}/documents",
        files={"file": ("notes.txt", b"content", "text/plain")},
    )
    assert response.status_code == 403
```

- [ ] **Step 2: Run tests and verify missing storage/document behavior**

Run: `cd backend && pytest tests/unit/providers/test_storage.py tests/api/test_documents.py -q`

Expected: FAIL with missing classes and routes.

- [ ] **Step 3: Implement storage keys, type/signature limits, hashes, and document states**

```python
ALLOWED_DOCUMENT_TYPES = {
    "application/pdf": ".pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": ".pptx",
    "text/plain": ".txt",
    "text/markdown": ".md",
}


def object_key(data: bytes, suffix: str) -> str:
    digest = hashlib.sha256(data).hexdigest()
    return f"objects/{digest[:2]}/{digest}{suffix}"
```

Store original names only as metadata, cap uploads at the configured size, validate ZIP member count/uncompressed size for DOCX/PPTX, and create documents in `pending` state.

- [ ] **Step 4: Apply migration and run upload tests**

Run: `make migrate && cd backend && pytest tests/unit/providers/test_storage.py tests/api/test_documents.py -q`

Expected: PASS for supported files; MIME mismatch and oversized files return 422.

- [ ] **Step 5: Commit secure uploads**

```bash
git add backend/src/teaching_learning/providers/storage.py backend/src/teaching_learning/knowledge backend/alembic/versions/0004_documents.py backend/tests
git commit -m "feat: add secure course document uploads"
```

### Task 6: Implement Parsing, Chunking, Embedding, and the Ingestion Subgraph

**Files:**
- Create: `backend/src/teaching_learning/knowledge/parsers.py`
- Create: `backend/src/teaching_learning/knowledge/chunking.py`
- Create: `backend/src/teaching_learning/providers/embeddings.py`
- Create: `backend/src/teaching_learning/knowledge/ingestion_graph.py`
- Create: `backend/alembic/versions/0005_document_chunks.py`
- Test: `backend/tests/unit/knowledge/test_parsers.py`
- Test: `backend/tests/unit/knowledge/test_chunking.py`
- Test: `backend/tests/unit/knowledge/test_ingestion_graph.py`
- Test: `backend/tests/integration/test_vector_search.py`
- Modify: `backend/tests/fakes.py`

- [ ] **Step 1: Write failing parser, chunk metadata, retry, and vector tests**

```python
@pytest.mark.parametrize("name", ["sample.pdf", "sample.docx", "sample.pptx", "sample.txt", "sample.md"])
def test_supported_parser_returns_located_blocks(fixture_path: Callable[[str], Path], name: str) -> None:
    blocks = parse_document(fixture_path(name))
    assert blocks
    assert all(block.text.strip() and block.location for block in blocks)


def test_ingestion_stops_after_three_parse_attempts() -> None:
    state = run_ingestion_with_failing_parser()
    assert state["parse_attempts"] == 3
    assert state["document_status"] == "failed"
```

- [ ] **Step 2: Run ingestion tests and verify failures**

Run: `cd backend && pytest tests/unit/knowledge tests/integration/test_vector_search.py -q`

Expected: FAIL with missing parser, chunker, graph, and vector schema.

- [ ] **Step 3: Implement structured blocks, deterministic chunks, fake embeddings, and graph routing**

```python
class IngestionState(TypedDict):
    document_id: UUID
    parse_attempts: int
    blocks: list[TextBlock]
    chunks: list[ChunkDraft]
    document_status: Literal["pending", "processing", "ready", "failed"]
    error_code: str | None


def route_after_parse(state: IngestionState) -> Literal["chunk", "parse", "mark_failed"]:
    if state["blocks"]:
        return "chunk"
    return "parse" if state["parse_attempts"] < 3 else "mark_failed"
```

Use content hashes for idempotency, persist pgvector embeddings with source locations, and remove stale chunks only inside the successful replacement transaction.

Add the deterministic `FakeEmbeddingProvider` and document fixture loader used by `fixture_path()` to `backend/tests/fakes.py` and `backend/tests/conftest.py`.

- [ ] **Step 4: Apply migration and run ingestion/vector tests**

Run: `make migrate && cd backend && pytest tests/unit/knowledge tests/integration/test_vector_search.py -q`

Expected: PASS; a second ingestion of the same hash creates no duplicate chunks.

- [ ] **Step 5: Commit ingestion**

```bash
git add backend/src/teaching_learning/knowledge backend/src/teaching_learning/providers/embeddings.py backend/alembic/versions/0005_document_chunks.py backend/tests
git commit -m "feat: add durable document ingestion"
```

### Task 7: Add Chat and Tavily Providers plus Understanding and Research Subgraphs

**Files:**
- Create: `backend/src/teaching_learning/providers/chat.py`
- Create: `backend/src/teaching_learning/providers/search.py`
- Create: `backend/src/teaching_learning/workflows/schemas.py`
- Create: `backend/src/teaching_learning/workflows/understanding_graph.py`
- Create: `backend/src/teaching_learning/workflows/research_graph.py`
- Test: `backend/tests/unit/providers/test_chat.py`
- Test: `backend/tests/unit/providers/test_search.py`
- Test: `backend/tests/unit/workflows/test_understanding_graph.py`
- Test: `backend/tests/unit/workflows/test_research_graph.py`
- Modify: `backend/tests/fakes.py`
- Modify: `backend/tests/factories.py`

- [ ] **Step 1: Write failing structured-output and empty-search retry tests**

```python
def test_understanding_returns_valid_knowledge_outline(fake_chat: FakeChatModel) -> None:
    result = build_understanding_graph(fake_chat).invoke(valid_understanding_state())
    assert result["outline"].knowledge_points[0].name == "牛顿第二定律"
    assert result["understanding_attempts"] == 1


def test_empty_search_retries_twice_then_continues_without_sources() -> None:
    result = build_research_graph(EmptySearchProvider()).invoke(valid_research_state())
    assert result["search_attempts"] == 2
    assert result["web_sources"] == []
    assert result["research_status"] == "unavailable"
```

- [ ] **Step 2: Run provider and subgraph tests**

Run: `cd backend && pytest tests/unit/providers/test_chat.py tests/unit/providers/test_search.py tests/unit/workflows/test_understanding_graph.py tests/unit/workflows/test_research_graph.py -q`

Expected: FAIL with missing protocols and graphs.

- [ ] **Step 3: Implement injectable providers, Pydantic outputs, citation normalization, and retry routes**

```python
class SearchProvider(Protocol):
    async def search(self, query: str, *, max_results: int) -> list[WebSource]: ...


class WebSource(BaseModel):
    title: str
    url: HttpUrl
    snippet: str
    accessed_at: datetime
    knowledge_point: str
```

The OpenAI-compatible adapter uses separate chat and embedding settings. The Tavily adapter maps external responses into `WebSource` and never lets provider payloads enter workflow state unvalidated.

Define `FakeChatModel`, `EmptySearchProvider`, `valid_understanding_state()`, and `valid_research_state()` in the shared fake/factory modules with fixed Pydantic outputs.

- [ ] **Step 4: Run provider and graph tests**

Run: `cd backend && pytest tests/unit/providers tests/unit/workflows/test_understanding_graph.py tests/unit/workflows/test_research_graph.py -q`

Expected: PASS for valid output, schema repair, two-attempt failure, deduplication, and no-source continuation.

- [ ] **Step 5: Commit providers and shared subgraphs**

```bash
git add backend/src/teaching_learning/providers backend/src/teaching_learning/workflows backend/tests/unit/providers backend/tests/unit/workflows
git commit -m "feat: add understanding and web research graphs"
```

### Task 8: Implement Exercises, Attempts, Scoring Evidence, and Weaknesses

**Files:**
- Create: `backend/src/teaching_learning/assessments/models.py`
- Create: `backend/src/teaching_learning/assessments/schemas.py`
- Create: `backend/src/teaching_learning/assessments/scoring.py`
- Create: `backend/src/teaching_learning/assessments/service.py`
- Create: `backend/src/teaching_learning/assessments/router.py`
- Create: `backend/alembic/versions/0006_assessments.py`
- Test: `backend/tests/unit/assessments/test_scoring.py`
- Test: `backend/tests/api/test_attempts.py`
- Modify: `backend/tests/support.py`
- Modify: `backend/tests/factories.py`

- [ ] **Step 1: Write failing objective, subjective, ownership, and idempotency tests**

```python
def test_objective_answer_is_scored_without_model() -> None:
    score = score_objective(answer="B", expected="B", max_score=5)
    assert score == ScoreResult(score=5, method="rule", reason="答案匹配")


def test_attempt_submission_is_idempotent(api: ApiActors, student_task: TaskDto) -> None:
    headers = {"Idempotency-Key": "attempt-1"}
    first = api.student.post(f"/api/tasks/{student_task.id}/attempts", json=answer_payload(), headers=headers)
    second = api.student.post(f"/api/tasks/{student_task.id}/attempts", json=answer_payload(), headers=headers)
    assert first.status_code == 202
    assert second.json()["id"] == first.json()["id"]
```

- [ ] **Step 2: Run assessment tests and verify failures**

Run: `cd backend && pytest tests/unit/assessments/test_scoring.py tests/api/test_attempts.py -q`

Expected: FAIL with missing assessment domain and route.

- [ ] **Step 3: Implement score aggregation and weakness thresholds**

```python
def aggregate_weaknesses(answers: Sequence[ScoredAnswer]) -> list[WeaknessDraft]:
    grouped = group_by_knowledge_point(answers)
    return [
        WeaknessDraft(knowledge_point=name, score_ratio=earned / possible)
        for name, (earned, possible) in grouped.items()
        if possible > 0 and earned / possible < 0.6
    ]
```

Subjective scoring requires a `RubricScore` schema with criterion-level evidence. The API accepts only the task owner and only while the task is `waiting_answer`.

Add `TaskDto(id: UUID, version_id: UUID | None, status: str)`, `answer_payload()`, and student task fixtures to the test support modules.

- [ ] **Step 4: Apply migration and run assessment tests**

Run: `make migrate && cd backend && pytest tests/unit/assessments tests/api/test_attempts.py -q`

Expected: PASS; wrong owner gets 404, repeated idempotency key returns the original Attempt.

- [ ] **Step 5: Commit assessments**

```bash
git add backend/src/teaching_learning/assessments backend/alembic/versions/0006_assessments.py backend/tests/unit/assessments backend/tests/api/test_attempts.py
git commit -m "feat: add student assessment scoring"
```

### Task 9: Implement Versioned Content and Role-Owned Approvals

**Files:**
- Create: `backend/src/teaching_learning/approvals/models.py`
- Create: `backend/src/teaching_learning/approvals/schemas.py`
- Create: `backend/src/teaching_learning/approvals/service.py`
- Create: `backend/src/teaching_learning/approvals/router.py`
- Create: `backend/src/teaching_learning/workflows/content_models.py`
- Create: `backend/alembic/versions/0007_content_approvals.py`
- Test: `backend/tests/api/test_approvals.py`
- Test: `backend/tests/unit/approvals/test_service.py`

- [ ] **Step 1: Write failing approval ownership and rejection-feedback tests**

```python
def test_rejection_requires_feedback(api: ApiActors, waiting_task: TaskDto) -> None:
    response = api.student.post(f"/api/tasks/{waiting_task.id}/approval", json={
        "version_id": waiting_task.version_id,
        "decision": "rejected",
        "feedback": "",
    })
    assert response.status_code == 422


def test_non_owner_cannot_approve(api: ApiActors, waiting_task: TaskDto) -> None:
    assert api.other_student.post(f"/api/tasks/{waiting_task.id}/approval", json={
        "version_id": waiting_task.version_id,
        "decision": "approved",
    }).status_code == 404
```

- [ ] **Step 2: Run approval tests and verify failures**

Run: `cd backend && pytest tests/api/test_approvals.py tests/unit/approvals/test_service.py -q`

Expected: FAIL because content versions and approvals do not exist.

- [ ] **Step 3: Implement immutable versions, decision validation, audit, and resume outbox**

```python
class ApprovalDecision(StrEnum):
    APPROVED = "approved"
    REJECTED = "rejected"


@model_validator(mode="after")
def feedback_required_for_rejection(self) -> "ApprovalRequest":
    if self.decision is ApprovalDecision.REJECTED and not self.feedback.strip():
        raise ValueError("拒绝时必须填写修改意见")
    return self
```

Store Approval and an outbox resume event in one transaction. Add a unique constraint on `(task_id, content_version_id, reviewer_id)`.

- [ ] **Step 4: Apply migration and run approval tests**

Run: `make migrate && cd backend && pytest tests/api/test_approvals.py tests/unit/approvals -q`

Expected: PASS; duplicate submission returns the existing decision and audit event.

- [ ] **Step 5: Commit content approval**

```bash
git add backend/src/teaching_learning/approvals backend/src/teaching_learning/workflows/content_models.py backend/alembic/versions/0007_content_approvals.py backend/tests
git commit -m "feat: add versioned role-owned approvals"
```

### Task 10: Build the Student Review Subgraph

**Files:**
- Create: `backend/src/teaching_learning/workflows/student_state.py`
- Create: `backend/src/teaching_learning/workflows/student_nodes.py`
- Create: `backend/src/teaching_learning/workflows/student_graph.py`
- Test: `backend/tests/unit/workflows/test_student_graph.py`
- Test: `backend/tests/integration/test_student_interrupt_resume.py`
- Modify: `backend/tests/workflow_helpers.py`
- Modify: `backend/tests/factories.py`

- [ ] **Step 1: Write failing happy path, remediation, revision, and cap tests**

```python
def test_student_graph_interrupts_for_answers_then_approval(student_graph: CompiledStateGraph) -> None:
    first = student_graph.invoke(student_input(), config=thread_config("student-1"))
    assert first["status"] == "waiting_answer"
    second = student_graph.invoke(Command(resume=passing_attempt()), config=thread_config("student-1"))
    assert second["status"] == "waiting_approval"
    final = student_graph.invoke(Command(resume=approval("approved")), config=thread_config("student-1"))
    assert final["approved_version_id"] is not None


def test_student_graph_caps_remediation_at_two_rounds() -> None:
    state = run_student_graph_with_error_rates([0.8, 0.7, 0.6])
    assert state["remediation_round"] == 2
    assert state["status"] == "needs_attention"
```

- [ ] **Step 2: Run student graph tests and verify failures**

Run: `cd backend && pytest tests/unit/workflows/test_student_graph.py tests/integration/test_student_interrupt_resume.py -q`

Expected: FAIL with missing graph and state.

- [ ] **Step 3: Implement generation, answer interrupt, scoring route, remediation, and approval route**

```python
def route_after_scoring(state: StudentReviewState) -> Literal["generate", "approval", "needs_attention"]:
    if state["error_rate"] < state["high_error_threshold"]:
        return "approval"
    if state["remediation_round"] < 2:
        return "generate"
    return "needs_attention"


def route_after_approval(state: StudentReviewState) -> Literal["generate", END, "needs_attention"]:
    if state["approval_decision"] == "approved":
        return END
    return "generate" if state["revision_count"] < 2 else "needs_attention"
```

Set the default high-error threshold to `0.4`. Every regeneration creates a new ContentVersion and includes scoring evidence or rejection feedback.

Define `student_input()`, `passing_attempt()`, `approval()`, `thread_config()`, and deterministic graph runners in the shared factory/workflow helper modules. `CompiledStateGraph` is imported from LangGraph in the test module.

- [ ] **Step 4: Run student graph tests**

Run: `cd backend && pytest tests/unit/workflows/test_student_graph.py tests/integration/test_student_interrupt_resume.py -q`

Expected: PASS across approve, reject, remediation, retry cap, and duplicate resume cases.

- [ ] **Step 5: Commit the student graph**

```bash
git add backend/src/teaching_learning/workflows/student_state.py backend/src/teaching_learning/workflows/student_nodes.py backend/src/teaching_learning/workflows/student_graph.py backend/tests
git commit -m "feat: add student review graph"
```

### Task 11: Build the Teacher Preparation Subgraph

**Files:**
- Create: `backend/src/teaching_learning/workflows/teacher_state.py`
- Create: `backend/src/teaching_learning/workflows/teacher_nodes.py`
- Create: `backend/src/teaching_learning/workflows/teacher_graph.py`
- Test: `backend/tests/unit/workflows/test_teacher_graph.py`
- Test: `backend/tests/integration/test_teacher_interrupt_resume.py`
- Modify: `backend/tests/workflow_helpers.py`
- Modify: `backend/tests/factories.py`

- [ ] **Step 1: Write failing quality retry and approval tests**

```python
def test_teacher_graph_generates_consistent_lesson_and_slides() -> None:
    result = run_teacher_graph_with_approval("approved")
    assert result["approved_content"].lesson.sections
    assert result["approved_content"].slides
    assert result["approved_content"].citations


def test_teacher_graph_stops_after_two_quality_failures() -> None:
    result = run_teacher_graph_with_quality_results([False, False])
    assert result["quality_attempts"] == 2
    assert result["status"] == "needs_attention"
```

- [ ] **Step 2: Run teacher graph tests and verify failures**

Run: `cd backend && pytest tests/unit/workflows/test_teacher_graph.py tests/integration/test_teacher_interrupt_resume.py -q`

Expected: FAIL with missing teacher state and graph.

- [ ] **Step 3: Implement unified teacher content, quality checks, approval, and revision cap**

```python
class TeacherContent(BaseModel):
    title: str
    objectives: list[str]
    lesson: LessonPlan
    slides: list[Slide]
    citations: list[CitationRef]


def quality_check(content: TeacherContent) -> QualityReport:
    return QualityReport(
        objectives_covered=objectives_are_covered(content),
        citations_resolve=citations_resolve(content),
        lesson_slide_consistent=slides_follow_lesson(content),
    )
```

Retry automatic quality failures twice. Rejected approvals include feedback in the next prompt and cap at two revisions.

Add `run_teacher_graph_with_approval()` and `run_teacher_graph_with_quality_results()` to `backend/tests/workflow_helpers.py` using the task's FakeChatModel responses.

- [ ] **Step 4: Run teacher graph tests**

Run: `cd backend && pytest tests/unit/workflows/test_teacher_graph.py tests/integration/test_teacher_interrupt_resume.py -q`

Expected: PASS across quality retry, approve, reject, revision cap, and duplicate resume.

- [ ] **Step 5: Commit the teacher graph**

```bash
git add backend/src/teaching_learning/workflows/teacher_state.py backend/src/teaching_learning/workflows/teacher_nodes.py backend/src/teaching_learning/workflows/teacher_graph.py backend/tests
git commit -m "feat: add teacher preparation graph"
```

### Task 12: Add Deterministic Artifact Renderers

**Files:**
- Create: `backend/src/teaching_learning/artifacts/models.py`
- Create: `backend/src/teaching_learning/artifacts/markdown.py`
- Create: `backend/src/teaching_learning/artifacts/pdf.py`
- Create: `backend/src/teaching_learning/artifacts/docx.py`
- Create: `backend/src/teaching_learning/artifacts/pptx.py`
- Create: `backend/src/teaching_learning/artifacts/service.py`
- Create: `backend/alembic/versions/0008_artifacts.py`
- Test: `backend/tests/unit/artifacts/test_renderers.py`
- Test: `backend/tests/api/test_artifact_download.py`
- Modify: `backend/tests/support.py`
- Modify: `backend/tests/factories.py`

- [ ] **Step 1: Write failing render and ownership tests**

```python
def test_teacher_renderers_use_the_same_approved_version(tmp_path: Path) -> None:
    service = artifact_service(tmp_path)
    artifacts = service.render_teacher(approved_teacher_version())
    assert {artifact.format for artifact in artifacts} == {"docx", "pptx"}
    assert all(artifact.source_version_id == approved_teacher_version().id for artifact in artifacts)


def test_other_user_cannot_download_artifact(api: ApiActors, student_artifact: ArtifactDto) -> None:
    assert api.other_student.get(f"/api/artifacts/{student_artifact.id}/download").status_code == 404
```

- [ ] **Step 2: Run renderer tests and verify failures**

Run: `cd backend && pytest tests/unit/artifacts/test_renderers.py tests/api/test_artifact_download.py -q`

Expected: FAIL with missing renderers and route.

- [ ] **Step 3: Implement normalized rendering and authenticated streaming**

```python
RENDERERS: dict[ArtifactFormat, ArtifactRenderer] = {
    ArtifactFormat.MARKDOWN: MarkdownRenderer(),
    ArtifactFormat.PDF: WeasyPrintRenderer(),
    ArtifactFormat.DOCX: DocxRenderer(),
    ArtifactFormat.PPTX: PptxRenderer(),
}
```

Renderers accept only approved structured content and citation lists. Store SHA-256, MIME, source version, and storage key. A failed format can be retried without invoking any model.

Add `ArtifactDto(id: UUID)`, `approved_teacher_version()`, `student_artifact`, and `artifact_service()` builders to the shared test modules.

- [ ] **Step 4: Apply migration and run artifact tests**

Run: `make migrate && cd backend && pytest tests/unit/artifacts tests/api/test_artifact_download.py -q`

Expected: PASS; produced files open with their parser libraries and cite the approved version.

- [ ] **Step 5: Commit artifact generation**

```bash
git add backend/src/teaching_learning/artifacts backend/alembic/versions/0008_artifacts.py backend/tests
git commit -m "feat: add approved artifact exports"
```

### Task 13: Compose the Parent Graph with PostgreSQL Checkpointing

**Files:**
- Create: `backend/src/teaching_learning/workflows/state.py`
- Create: `backend/src/teaching_learning/workflows/parent_graph.py`
- Create: `backend/src/teaching_learning/workflows/runner.py`
- Test: `backend/tests/unit/workflows/test_parent_graph.py`
- Test: `backend/tests/integration/test_checkpoint_recovery.py`

- [ ] **Step 1: Write failing role routing, optional search, S10 absence, and recovery tests**

```python
def test_parent_routes_student_without_s10(parent_graph: CompiledStateGraph) -> None:
    result = parent_graph.invoke(student_parent_input(), config=thread_config("parent-student"))
    assert result["task_type"] == "student_review"
    assert "S10" not in result["visited_nodes"]
    assert result["visited_nodes"][-2:] == ["student_review", "final_output"]


async def test_parent_resumes_after_worker_restart(postgres_checkpointer: AsyncPostgresSaver) -> None:
    await interrupt_student_run(postgres_checkpointer, thread_id="recover-1")
    resumed = await resume_in_new_runner(postgres_checkpointer, thread_id="recover-1")
    assert resumed["status"] == "waiting_approval"
```

- [ ] **Step 2: Run parent and checkpoint tests**

Run: `cd backend && pytest tests/unit/workflows/test_parent_graph.py tests/integration/test_checkpoint_recovery.py -q`

Expected: FAIL with missing parent graph and runner.

- [ ] **Step 3: Compose S1, S2, S3, optional S5, S7/S8, and S11**

```python
def route_task_type(state: ParentState) -> Literal["student_review", "teacher_prep"]:
    return state["task_type"]


def route_research(state: ParentState) -> Literal["web_research", "task_type"]:
    return "web_research" if state["needs_web_research"] else "task_type"
```

Compile with `AsyncPostgresSaver`. The graph has no S10 node. The runner snapshots authenticated profile and task inputs before invocation and records every node transition.

- [ ] **Step 4: Run graph and recovery tests**

Run: `cd backend && pytest tests/unit/workflows/test_parent_graph.py tests/integration/test_checkpoint_recovery.py -q`

Expected: PASS for student, teacher, search/no-search, interrupt, restart, and final output paths.

- [ ] **Step 5: Commit parent orchestration**

```bash
git add backend/src/teaching_learning/workflows backend/tests/unit/workflows/test_parent_graph.py backend/tests/integration/test_checkpoint_recovery.py
git commit -m "feat: compose durable parent workflow"
```

### Task 14: Add Task APIs, Celery Execution, Resume Outbox, and SSE

**Files:**
- Create: `backend/src/teaching_learning/tasks/models.py`
- Create: `backend/src/teaching_learning/tasks/schemas.py`
- Create: `backend/src/teaching_learning/tasks/service.py`
- Create: `backend/src/teaching_learning/tasks/router.py`
- Create: `backend/src/teaching_learning/tasks/events.py`
- Create: `backend/src/teaching_learning/celery_app.py`
- Create: `backend/src/teaching_learning/workflows/jobs.py`
- Create: `backend/alembic/versions/0009_tasks_outbox.py`
- Test: `backend/tests/api/test_tasks.py`
- Test: `backend/tests/integration/test_worker_redelivery.py`
- Test: `backend/tests/integration/test_sse.py`

- [ ] **Step 1: Write failing task ownership, redelivery, and reconnect tests**

```python
def test_student_can_only_create_student_task(api: ApiActors, enrolled_course: CourseDto) -> None:
    forbidden = api.student.post("/api/tasks", json=teacher_task_payload(enrolled_course.id))
    assert forbidden.status_code == 403
    created = api.student.post("/api/tasks", json=student_task_payload(enrolled_course.id))
    assert created.status_code == 202
    assert created.json()["status"] == "queued"


def test_sse_reconnect_starts_after_last_event(client: TestClient, running_task: TaskDto) -> None:
    events = read_sse(client, running_task.id, last_event_id="3")
    assert events[0].id == "4"
```

- [ ] **Step 2: Run task/worker/SSE tests and verify failures**

Run: `cd backend && pytest tests/api/test_tasks.py tests/integration/test_worker_redelivery.py tests/integration/test_sse.py -q`

Expected: FAIL with missing task service, Celery app, and event stream.

- [ ] **Step 3: Implement transactional task creation, outbox dispatch, progress persistence, and redelivery-safe jobs**

```python
class TaskStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    WAITING_ANSWER = "waiting_answer"
    WAITING_APPROVAL = "waiting_approval"
    COMPLETED = "completed"
    FAILED = "failed"
    NEEDS_ATTENTION = "needs_attention"


@celery_app.task(bind=True, acks_late=True, reject_on_worker_lost=True)
def run_workflow(self: Task, task_id: str) -> None:
    workflow_runner.run(UUID(task_id), delivery_id=self.request.id)


@router.get("/{task_id}/events")
async def task_events(task_id: UUID, last_event_id: Annotated[str | None, Header()] = None) -> StreamingResponse:
    return StreamingResponse(event_service.stream(task_id, last_event_id), media_type="text/event-stream")
```

Persist the latest status and durable progress events in PostgreSQL; Redis wakes listeners. Queue dispatch and resume dispatch use an outbox worker so database commits cannot be lost between write and publish.

- [ ] **Step 4: Apply migration and run task integration tests**

Run: `make migrate && cd backend && pytest tests/api/test_tasks.py tests/integration/test_worker_redelivery.py tests/integration/test_sse.py -q`

Expected: PASS; duplicate delivery IDs and duplicate resume events do not duplicate versions or artifacts.

- [ ] **Step 5: Commit runtime APIs**

```bash
git add backend/src/teaching_learning/tasks backend/src/teaching_learning/celery_app.py backend/src/teaching_learning/workflows/jobs.py backend/alembic/versions/0009_tasks_outbox.py backend/tests
git commit -m "feat: add queued task runtime and progress events"
```

### Task 15: Build the Frontend Shell, Authentication, and Course Workflows

**Files:**
- Create: `frontend/src/app/router.tsx`
- Create: `frontend/src/app/AppShell.tsx`
- Create: `frontend/src/app/queryClient.ts`
- Create: `frontend/src/api/client.ts`
- Create: `frontend/src/api/auth.ts`
- Create: `frontend/src/api/courses.ts`
- Create: `frontend/src/features/auth/LoginPage.tsx`
- Create: `frontend/src/features/auth/RegisterPage.tsx`
- Create: `frontend/src/features/courses/CourseListPage.tsx`
- Create: `frontend/src/features/courses/CoursePage.tsx`
- Create: `frontend/src/features/courses/DocumentPanel.tsx`
- Test: `frontend/tests/auth.test.tsx`
- Test: `frontend/tests/courses.test.tsx`
- Modify: `frontend/tests/helpers.tsx`

- [ ] **Step 1: Write failing auth and role-aware course UI tests**

```tsx
it("shows create course for teachers and join course for students", async () => {
  renderApp({ user: teacherUser(), courses: [] });
  expect(await screen.findByRole("button", { name: "创建课程" })).toBeVisible();
  expect(screen.queryByRole("button", { name: "加入课程" })).not.toBeInTheDocument();

  cleanup();
  renderApp({ user: studentUser(), courses: [] });
  expect(await screen.findByRole("button", { name: "加入课程" })).toBeVisible();
});
```

- [ ] **Step 2: Run frontend tests and verify missing routes/components fail**

Run: `cd frontend && npm test -- --run tests/auth.test.tsx tests/courses.test.tsx`

Expected: FAIL with missing app router and feature components.

- [ ] **Step 3: Implement typed same-origin client, session bootstrap, app shell, and course/document pages**

```ts
export async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(`/api${path}`, {
    ...init,
    credentials: "include",
    headers: { "Content-Type": "application/json", ...init.headers },
  });
  if (!response.ok) throw await ApiProblem.fromResponse(response);
  return response.status === 204 ? (undefined as T) : response.json();
}
```

Use a restrained three-region application shell, Lucide icons with tooltips, compact headings, accessible dialogs, and role-derived commands. Students see document status read-only; teachers see upload/delete controls.

Implement `renderApp()`, `teacherUser()`, and `studentUser()` in `frontend/tests/helpers.tsx`; it wraps components with MemoryRouter, QueryClientProvider, and Mock Service Worker handlers.

- [ ] **Step 4: Run frontend tests and production build**

Run: `cd frontend && npm test -- --run tests/auth.test.tsx tests/courses.test.tsx && npm run build`

Expected: PASS and Vite production build completes without TypeScript errors.

- [ ] **Step 5: Commit frontend identity and courses**

```bash
git add frontend
git commit -m "feat: add authenticated course workspace"
```

### Task 16: Build the Workflow Console, Online Exercise, Approval, and Downloads

**Files:**
- Create: `frontend/src/api/tasks.ts`
- Create: `frontend/src/features/tasks/TaskCreateDialog.tsx`
- Create: `frontend/src/features/tasks/TaskConsolePage.tsx`
- Create: `frontend/src/features/tasks/WorkflowTimeline.tsx`
- Create: `frontend/src/features/tasks/TaskActionPanel.tsx`
- Create: `frontend/src/features/tasks/useTaskEvents.ts`
- Create: `frontend/src/features/assessment/ExerciseForm.tsx`
- Create: `frontend/src/features/assessment/ScoreSummary.tsx`
- Create: `frontend/src/features/approval/ApprovalForm.tsx`
- Create: `frontend/src/features/approval/VersionPreview.tsx`
- Create: `frontend/src/features/tasks/ArtifactList.tsx`
- Test: `frontend/tests/task-console.test.tsx`
- Test: `frontend/tests/exercise.test.tsx`
- Test: `frontend/tests/approval.test.tsx`
- Modify: `frontend/tests/helpers.tsx`

- [ ] **Step 1: Write failing state-driven action tests**

```tsx
it("shows the correct action for waiting states", async () => {
  const { rerender } = renderTaskConsole(task({ status: "waiting_answer" }));
  expect(await screen.findByRole("button", { name: "提交答案" })).toBeEnabled();

  rerender(<TaskConsolePage initialTask={task({ status: "waiting_approval" })} />);
  expect(await screen.findByRole("button", { name: "批准当前版本" })).toBeEnabled();
});


it("requires feedback when rejecting", async () => {
  renderApproval();
  await userEvent.click(screen.getByRole("button", { name: "要求修改" }));
  expect(await screen.findByText("请填写修改意见")).toBeVisible();
});
```

- [ ] **Step 2: Run task UI tests and verify failures**

Run: `cd frontend && npm test -- --run tests/task-console.test.tsx tests/exercise.test.tsx tests/approval.test.tsx`

Expected: FAIL with missing workflow components.

- [ ] **Step 3: Implement the stable three-column console and SSE reconciliation**

```ts
export function useTaskEvents(taskId: string) {
  const queryClient = useQueryClient();
  useEffect(() => {
    const source = new EventSource(`/api/tasks/${taskId}/events`, { withCredentials: true });
    source.onmessage = (event) => {
      const update = taskEventSchema.parse(JSON.parse(event.data));
      queryClient.setQueryData(["task", taskId], (current: TaskDto) => ({ ...current, ...update }));
    };
    return () => source.close();
  }, [queryClient, taskId]);
}
```

Keep the timeline dimensions stable across status changes. The action panel renders exactly one active task action, prevents duplicate submission, and exposes version, citation, score, weakness, and artifact details without nested cards.

Add the `task()` builder and `renderTaskConsole()` helper to `frontend/tests/helpers.tsx`, returning fully typed `TaskDto` values for each status.

- [ ] **Step 4: Run UI tests, build, and responsive component checks**

Run: `cd frontend && npm test -- --run && npm run build`

Expected: PASS with no text overflow at tested desktop and mobile widths.

- [ ] **Step 5: Commit the workflow console**

```bash
git add frontend/src frontend/tests
git commit -m "feat: add interactive workflow console"
```

### Task 17: Add Security Hardening, Audit, Metrics, and Problem Details

**Files:**
- Create: `backend/src/teaching_learning/shared/problems.py`
- Create: `backend/src/teaching_learning/shared/audit.py`
- Create: `backend/src/teaching_learning/shared/logging.py`
- Create: `backend/src/teaching_learning/shared/metrics.py`
- Modify: `backend/src/teaching_learning/main.py`
- Modify: `backend/src/teaching_learning/celery_app.py`
- Test: `backend/tests/api/test_security.py`
- Test: `backend/tests/unit/shared/test_redaction.py`
- Test: `backend/tests/integration/test_metrics.py`
- Modify: `backend/tests/factories.py`

- [ ] **Step 1: Write failing CSRF, redaction, and problem response tests**

```python
def test_state_change_without_csrf_is_rejected(authenticated_client: TestClient) -> None:
    response = authenticated_client.post("/api/courses", json=valid_course())
    assert response.status_code == 403
    assert response.json()["code"] == "csrf_invalid"


def test_log_redaction_removes_sensitive_values() -> None:
    redacted = redact({"password": "p", "api_key": "k", "document_text": "private"})
    assert redacted == {"password": "[REDACTED]", "api_key": "[REDACTED]", "document_text": "[REDACTED]"}
```

- [ ] **Step 2: Run hardening tests and verify failures**

Run: `cd backend && pytest tests/api/test_security.py tests/unit/shared/test_redaction.py tests/integration/test_metrics.py -q`

Expected: FAIL with missing middleware, redaction, and metrics.

- [ ] **Step 3: Implement RFC 9457 errors, origin/CSRF middleware, structured logging, audit, and metrics**

```python
class ProblemDetails(BaseModel):
    type: str = "about:blank"
    title: str
    status: int
    detail: str
    code: str
    request_id: str
```

Add request/task/thread correlation IDs and counters/histograms for queue depth, node duration, model usage, retries, failures, approval wait, and export duration. Audit login, course membership, document mutation, answer submission, approval, and download.

Add `valid_course()` to `backend/tests/factories.py` as the canonical course request payload used by the security test.

- [ ] **Step 4: Run security and observability tests**

Run: `cd backend && pytest tests/api/test_security.py tests/unit/shared tests/integration/test_metrics.py -q`

Expected: PASS; logs contain IDs but no configured sensitive keys or raw student answers.

- [ ] **Step 5: Commit hardening**

```bash
git add backend/src/teaching_learning backend/tests
git commit -m "feat: harden security and observability"
```

### Task 18: Complete Docker, Seed Data, CI, E2E, and Documentation

**Files:**
- Create: `.env.example`
- Create: `docker-compose.yml`
- Create: `backend/Dockerfile`
- Create: `frontend/Dockerfile`
- Create: `frontend/nginx.conf`
- Create: `backend/src/teaching_learning/seed.py`
- Create: `frontend/playwright.config.ts`
- Create: `frontend/e2e/teacher-flow.spec.ts`
- Create: `frontend/e2e/student-flow.spec.ts`
- Create: `.github/workflows/ci.yml`
- Create: `README.md`
- Modify: `Makefile`

- [ ] **Step 1: Write failing E2E specifications for both approved journeys**

```ts
test("teacher creates course, approves preparation, and downloads artifacts", async ({ page }) => {
  await registerTeacher(page);
  const invite = await createCourseAndUploadFixture(page, "sample.pdf");
  await startTeacherPreparation(page);
  await approveCurrentVersion(page);
  await expect(page.getByRole("link", { name: "下载 DOCX" })).toBeVisible();
  await expect(page.getByRole("link", { name: "下载 PPTX" })).toBeVisible();
  expect(invite).toHaveLength(32);
});


test("student joins, answers, approves review, and downloads artifacts", async ({ page }) => {
  await registerStudentAndJoinSeedCourse(page);
  await startStudentReview(page);
  await submitExerciseAnswers(page);
  await approveCurrentVersion(page);
  await expect(page.getByRole("link", { name: "下载 Markdown" })).toBeVisible();
  await expect(page.getByRole("link", { name: "下载 PDF" })).toBeVisible();
});
```

- [ ] **Step 2: Run Docker/E2E commands and verify infrastructure is missing**

Run: `docker compose config && cd frontend && npx playwright test`

Expected: FAIL because Compose services, seeded stack, and E2E configuration do not exist.

- [ ] **Step 3: Add five-service Compose stack, health checks, fake-provider seed mode, CI, and operator docs**

```yaml
services:
  postgres:
    image: pgvector/pgvector:pg17
  redis:
    image: redis:7-alpine
  api:
    build: ./backend
    depends_on:
      postgres: { condition: service_healthy }
      redis: { condition: service_healthy }
  worker:
    build: ./backend
    command: celery -A teaching_learning.celery_app worker --loglevel=INFO
  frontend:
    build: ./frontend
    depends_on:
      api: { condition: service_healthy }
```

Seed one teacher, one student, one course, one ready document, and deterministic fake model/search responses. Document real provider variables without placing any secret in the repository.

- [ ] **Step 4: Run the complete verification matrix**

Run: `make verify`

Expected: Ruff, Mypy, Pytest, ESLint, Prettier, TypeScript, Vitest, builds, migrations, and Playwright all PASS.

Run: `docker compose up -d --build && docker compose ps`

Expected: `frontend`, `api`, `worker`, `postgres`, and `redis` are healthy/running.

- [ ] **Step 5: Perform browser visual verification**

Open the local frontend and verify desktop and mobile screenshots for login, course, running task, waiting answer, waiting approval, completed, and error states. Confirm no blank panels, overlap, horizontal overflow, clipped labels, layout shifts, console errors, or missing download controls.

- [ ] **Step 6: Commit deployment and documentation**

```bash
git add .env.example docker-compose.yml backend/Dockerfile frontend/Dockerfile frontend/nginx.conf backend/src/teaching_learning/seed.py frontend/playwright.config.ts frontend/e2e .github/workflows/ci.yml README.md Makefile
git commit -m "feat: complete deployable teaching platform"
```

---

## Specification Traceability

| Approved specification area | Implemented by tasks |
| --- | --- |
| Roles, profiles, authentication, course ownership, invite membership | 3, 4 |
| Supported uploads, storage safety, parsing, chunking, pgvector | 5, 6 |
| OpenAI-compatible providers, understanding, Tavily, citations | 7 |
| Student exercises, scoring, weaknesses, remediation | 8, 10 |
| Immutable versions and role-owned approval without S10 | 9, 10, 11, 13 |
| Teacher lesson/slide generation and quality validation | 11 |
| Markdown, PDF, DOCX, PPTX and protected downloads | 12 |
| Parent graph, conditional search, PostgreSQL checkpoint recovery | 13 |
| Celery, Redis, durable task states, outbox, SSE, idempotency | 14 |
| Login, courses, documents, workflow console, answer and approval UX | 15, 16 |
| CSRF, redaction, audit, metrics, Problem Details | 17 |
| Docker Compose, fake-provider mode, CI, E2E, docs, visual QA | 18 |

## Final Verification

- [ ] Run `git status --short` and confirm only intentional files remain.
- [ ] Run `make verify` from a clean checkout.
- [ ] Run `docker compose up -d --build` and wait for every health check.
- [ ] Run both Playwright journeys against the Compose stack.
- [ ] Restart the worker while a student task waits for answers, submit the attempt, and confirm the same `thread_id` resumes without duplicate versions.
- [ ] Repeat one approval request with the same idempotency key and confirm one Approval and one artifact set.
- [ ] Confirm teacher and student cross-account task, approval, and artifact requests return 404.
- [ ] Confirm outputs include document and Tavily citations and contain no fabricated source when Tavily returns no results.
- [ ] Record final commands and outcomes in `README.md` and the delivery response.
