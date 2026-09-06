# 本机开发与全程 Docker/Compose 开发的取舍调研

**结论（2026-08-09）**：可以先在宿主机完成应用开发、再 Docker 化，但不能把 Docker 验证拖到“全部完成以后”。对本仓库，推荐采用**宿主机运行 API、Celery、前端开发服务器；Compose 运行 PostgreSQL/pgvector、Redis（需要 S3 语义时再加 MinIO）；每个可合并变更都执行一次 Compose 构建与端到端回归**的混合策略。若“本机非 Docker”也禁止使用 Docker 承载依赖，则可行，但要自行安装并维护 PostgreSQL + pgvector、Redis、字体/WeasyPrint 运行库，环境漂移风险明显更高。

本文将可从仓库源码直接验证的结论标为“仓库事实”；外部通用结论均附技术所有者的一手资料链接。

## 范围与当前基线（仓库事实）

| 项目 | 证据与影响 |
| --- | --- |
| 服务拓扑 | [README](../../README.md) 与 [docker-compose.yml](../../docker-compose.yml) 定义了 React/nginx、FastAPI、Celery worker（含 beat）、PostgreSQL/pgvector、Redis，以及可选 MinIO。API 和 worker 依赖 PostgreSQL、Redis；默认对象存储为本地目录。 |
| 现有 Compose 不是开发热更新配置 | [docker-compose.yml](../../docker-compose.yml) 的 API、worker、frontend 均为 `build` 镜像，只有数据库、Redis、存储目录是卷；没有源码 bind mount、watch 或 reload 命令。前端镜像构建产物由 nginx 提供。因此改源码后的 Compose 路径需要重建相应镜像。 |
| 本机应用环境已有定义 | [environment.yml](../../environment.yml) 固定 Python 3.12 和 `Teach` Conda 环境；[backend/pyproject.toml](../../backend/pyproject.toml) 定义 Python 3.12、开发依赖和检查命令；[frontend/package.json](../../frontend/package.json) 固定 Node/npm 及 Vite、Vitest、TypeScript 工具链。 |
| 两套连接地址不同 | Compose 默认应用地址是 `postgres`、`redis` 服务名（[.env.example](../../.env.example)）；本机进程必须改为 `localhost`/`127.0.0.1` 和映射端口。测试已使用 `redis://localhost:6393/0`（[backend/tests/conftest.py](../../backend/tests/conftest.py)），Makefile 默认测试数据库也在 localhost（[Makefile](../../Makefile)）。 |
| 前端直跑代理已补齐 | Web 端 API 基址固定为空字符串（[mobile.ts](../../frontend/src/platform/mobile.ts)）；当前 [vite.config.ts](../../frontend/vite.config.ts) 已将 `/api` 和 `/metrics` 代理到可配置的本机 API，并从仓库根读取 `.env.local`。生产仍由 [nginx.conf](../../frontend/nginx.conf) 反向代理。 |
| 启动副作用 | Compose 中 API 启动前自动执行 Alembic `upgrade head` 与 seed（[docker-compose.yml](../../docker-compose.yml)）；本机运行 Uvicorn 不会自动做这两件事，须在启动前显式迁移和 seed。worker 命令还同时启动 Celery worker 与 beat。 |
| 平台特有依赖 | Docker 镜像安装 Debian 的 Pango/Harfbuzz 等 WeasyPrint 运行库，并校验 Noto CJK 字体（[backend/Dockerfile](../../backend/Dockerfile)）。仓库另有带 WeasyPrint 与 Noto CJK 的 [environment-artifacts.yml](../../environment-artifacts.yml)，说明原生环境要单独处理文档渲染。 |

## 方案 A：应用全在本机运行，完成后再 Docker 化

这里的严格含义是 API、worker、前端、PostgreSQL/pgvector、Redis 都不依赖 Docker。其开发循环最快，但不是当前仓库开箱即用的路径。

### 优点

- 修改 FastAPI/Celery/Python 后可用 Uvicorn reload 和独立 worker 立即验证；Uvicorn 将 `--reload` 定义为开发选项，生产不应同时使用 workers/reload。[Uvicorn settings](https://www.uvicorn.org/settings/)
- Vite 开发服务器提供 HMR；官方说明支持模块替换而不刷新整个页面，适合 React UI 高频调整。[Vite features: HMR](https://vite.dev/guide/features.html#hot-module-replacement)
- 不必为每次源码改动构建两个后端镜像及前端生产镜像；本仓库当前 Compose 未配置开发 watch/bind mount，故这一收益直接适用。
- 可用 IDE 的本机解释器、断点和文件监听，尤其适合工作流、单测、前端交互的短反馈循环。

### 缺点与风险

- 需要本机自行提供**带 pgvector 扩展的 PostgreSQL 17**、Redis、正确用户/数据库、端口与数据目录；而 Compose 当前使用的是 `pgvector/pgvector:pg17` 镜像。少装扩展或版本不同会让向量查询、迁移或 checkpoint 行为偏离容器。
- 本机 Python/Node/系统库与 Linux 镜像可能不一致。尤其是 PDF 渲染：WeasyPrint 的 Windows 安装需要额外 Pango 依赖处理，不能以 `pip install` 成功代替渲染验证。[WeasyPrint Windows installation](https://doc.courtbouillon.org/weasyprint/stable/first_steps.html#windows)
- “最后才 Docker 化”会把 Dockerfile 的字体下载、Linux 动态库、非 root 用户权限、构建缓存失效、nginx 反代、容器 DNS 与健康检查问题集中到最后暴露。Docker 官方也建议将经常变化的源文件置于依赖安装之后，以便保留缓存；这正说明镜像构建路径有独立的正确性与性能行为。[Docker build cache optimization](https://docs.docker.com/build/cache/optimize/)
- Celery 的 broker/backend 都来自 `REDIS_URL`（[celery_app.py](../../backend/src/teaching_learning/celery_app.py)），并由 beat 周期性派发 outbox/文档任务；只启动 API 的本机测试不能覆盖异步投递、worker 重启和 Redis 连通性。
- 纯本机也会把开发者机器上的安装、升级、服务自启和端口冲突变成团队支持成本。仓库日志已记录 Conda 运行器异常、Docker 引擎偶发掉线及宿主机 5432 占用，不能假定任一环境“天然稳定”（[项目日志](../project/日志.md)）。

### 需要补齐/修改的内容

本轮已按以下清单把方案落实为可重复执行的项目入口：

1. 保留 `environment.yml`，增加受版本控制的本机开发说明或示例环境变量：`DATABASE_URL` 指向 `localhost` PostgreSQL、`REDIS_URL=redis://localhost:6393/0`、本机可写的 `STORAGE_ROOT`、以及 `FRONTEND_ORIGINS=http://localhost:5173,...`；宿主机密钥放入被忽略的 `.env.local` 或由外部注入，Compose 配置继续使用被忽略的 `.env`。
2. 增加一个显式本机启动入口（例如 Makefile 目标或开发指南），顺序为：检查 PostgreSQL 的 `vector` 扩展 → `alembic upgrade head` → seed → Uvicorn reload → `celery ... worker -B` → Vite。Alembic 官方的迁移入口为 `alembic upgrade head`。[Alembic tutorial](https://alembic.sqlalchemy.org/en/latest/tutorial.html#running-our-first-migration)
3. Vite 已增加仅开发环境使用的 `/api`、`/metrics` 反向代理到本机 API，浏览器仍请求相对 `/api`；这样避免修改生产 API 路径和 cookie/CSRF 语义。Vite 官方将 `server.proxy` 定义为开发服务器代理配置。[Vite server options](https://vite.dev/config/server-options.html#server-proxy)
4. 明确原生依赖安装与验证：Python 3.12、Node 22、PostgreSQL 17 + pgvector、Redis 均复用现有 `Teach` 环境；Windows `Teach` 不补装 Pango/GObject，PDF 原生库和字体改由 API 镜像门禁验证。本项目不再为日常开发创建第二个 Conda 环境，`environment-artifacts.yml` 仅保留为渲染依赖的版本依据。
5. 将 Compose 构建、健康检查、真实 worker 流和 Playwright E2E 放入合并前门禁，而非发布前一次性补做。

## 方案 B：全程 Docker/Compose 开发

即每次开发、调试、测试均经 Compose 的 API、worker、frontend 镜像进行，数据服务也在同一 Compose 项目中。

### 优点

- 开发、CI/部署的操作系统和服务版本更接近：Python 3.12 slim、Node 22、nginx、pgvector PostgreSQL 17、Redis 7 与字体路径由 Dockerfile/Compose 集中声明。
- Compose 的 `depends_on` 可等待健康检查满足后再启动依赖服务；本仓库正对 PostgreSQL、Redis、API 使用这种条件。因此更容易复现真实的启动顺序与服务名 DNS。[Docker Compose startup order](https://docs.docker.com/compose/how-tos/startup-order/)
- 命名卷保留数据库、Redis、对象存储，利于跨重建验证迁移、队列和 checkpoint 的持久化；环境隔离也避免宿主机已有 PostgreSQL/Redis 干扰。
- 前端经 nginx 访问 API，与用户实际 Web 访问路径一致；健康检查、容器权限和字体构建也能在日常发现问题。

### 缺点与风险

- 按当前配置，任一应用源码变化都可能要求 `docker compose up --build`；前端还要重新走生产 `vite build`，反馈速度通常低于 Vite HMR/Uvicorn reload。
- 调试跨多个容器，IDE attach、文件监听、路径映射和日志关联需要额外配置；Docker Desktop 的资源占用也高于直接跑单进程。
- bind mount 可把宿主文件映射进容器，但它会遮蔽目标目录中原有内容，且依赖宿主目录结构；若直接挂载整个 `/app`，可能遮蔽镜像中已安装依赖或生成资产，需为 `node_modules`/Python 环境设计隔离卷。[Docker bind mounts](https://docs.docker.com/engine/storage/bind-mounts/)
- Compose `depends_on` 只处理启动/重启顺序，不会因为依赖服务之后变得不健康而自动重启已运行的依赖方；运行期故障恢复仍需应用自身重试、健康检查和 E2E 覆盖。[Docker Compose startup order](https://docs.docker.com/compose/how-tos/startup-order/)

### 若坚持全程 Docker，建议的改造

保留生产 Dockerfile，并新增仅开发用的 Compose override/profile：API/worker 挂载源码、使用 reload，frontend 使用 Vite dev server；生产 nginx 构建镜像不承担开发热更新。Docker Compose Watch 也可作为替代：官方支持 `sync`、`rebuild`、`sync+restart` 动作，但运行容器内仍须存在对应目录和工具。[Docker Compose Watch](https://docs.docker.com/compose/how-tos/file-watch/)

不要直接把开发 bind mount 写入当前默认生产样式的 Compose 文件；这会改变现有 README 的“一条命令跑可复现演示栈”语义，并可能因源目录覆盖镜像文件导致依赖/字体不完整。

## 推荐策略：本机应用开发 + 容器化依赖 + 持续 Docker 回归

这条策略回答“本地完成开发后再 Docker 化是否可行”：**可行，但应理解为本机完成大多数编码与单元验证，同时持续维护 Docker 可运行性；不可理解为数周后才首次构建镜像。**

| 层次 | 日常快速循环 | 合并前/里程碑回归 |
| --- | --- | --- |
| 前端 | Vite + HMR；`/api` proxy 到本机 API | 生产 `npm run build`，再在 Compose nginx 路径跑 Playwright |
| API | 本机 Conda `Teach` + Uvicorn reload | Compose API 自动迁移/seed、`/api/health`、权限/CORS 路径 |
| 异步任务 | 本机 Celery worker + beat | Compose worker、Redis、outbox、重启/重复投递场景 |
| 数据与对象存储 | 推荐 Compose PostgreSQL/pgvector、Redis；S3 需求时 MinIO profile | 命名卷下迁移、持久化、健康依赖和恢复验证 |
| 文档产物 | `Teach` 运行不依赖原生 PDF 库的应用检查，不创建额外 Conda 环境 | API 镜像校验字体、WeasyPrint 原生库，并由 Smoke 验证真实产物下载 |

推荐理由：它保留了本机 HMR/reload 的主要速度优势，同时不把最容易漂移的 PostgreSQL+pgvector、Redis、字体/Linux 运行库完全复制到每台开发机；也继续利用现有 Compose 已表达的健康依赖、卷和 nginx 路径。

## 迁移与回归风险清单

1. **连接串与 CORS**：容器内 `postgres`/`redis` 不能被本机进程解析；本机 API 与 Vite 的端口组合必须同时更新 `DATABASE_URL`、`REDIS_URL`、`FRONTEND_ORIGINS` 和 Vite proxy。对 unsafe 请求，后端会主动核验 Origin（[main.py](../../backend/src/teaching_learning/main.py)），因此“页面能打开”不代表登录/写入可用。
2. **数据库与 checkpoint**：先在空数据库运行 Alembic 和 seed，并用真实 PostgreSQL 验证。不要把开发数据库与测试数据库混用；Makefile 已以 `teaching_learning_test` 区分默认测试库。LangGraph checkpoint/工作流恢复、outbox、advisory lock 都依赖数据库真实行为。
3. **异步路径**：API、worker 和 beat 必须一起运行；要回归任务入队、轮询、worker 停止后的恢复和重复投递，而非只测同步 API。
4. **存储权限与持久化**：本机 `STORAGE_ROOT` 要可写，且 API 与 worker 共享同一路径；在 Compose 中两者共享 `storage_data` 卷。切换 S3/MinIO 时还要验证 endpoint、path-style、凭据与 bucket。
5. **产物与平台差异**：Windows `Teach` 不补装 Pango/GObject；本机验证不依赖原生 PDF 库的应用逻辑，完整 API 镜像负责校验中文字体、WeasyPrint 动态库，并由 Smoke 覆盖 PDF/DOCX/PPTX 上传下载路径。
6. **Docker 构建本身**：镜像中有外部字体下载回退和校验；网络、构建缓存、`.build-assets`、非 root 文件权限都应至少在每个依赖或 Dockerfile 改动后重建验证。

## 最小验收门槛

- 快速阶段：后端定向 pytest + Ruff + mypy，前端 lint/format/typecheck/Vitest/build；遵循现有 [Makefile](../../Makefile) 目标。
- 集成阶段：启动 Compose，确认 PostgreSQL、Redis、API、worker、frontend 均 healthy，检查 `/api/health`，执行两个 smoke client 与 Playwright E2E。现有 README 已把 `make verify` 定义为该质量矩阵。
- 新增本机开发入口后：专门验证 Vite 登录/写操作（CORS + cookie/CSRF）、上传后 worker 处理、任务恢复和中文文档导出；再以同一测试数据在 Compose 路径复跑。

## 实施后仍需在运行态验证的事项

- 当前 Windows 开发机不要求原生安装 PostgreSQL、Redis 或 Pango；运行第一级前仍须启动 Docker 引擎，并确认 Compose 映射端口与 `.env.local` 一致。
- Vite 已配置 `/api` 与 `/metrics` proxy；仍须通过实际登录、写操作和 SSE 长连接确认 cookie/CSRF、流式响应与代理超时行为。
- `langgraph-checkpoint-postgres` 的 schema 初始化、版本升级和并发首次启动与 Alembic 的边界；现有项目调研已将其标为待验证（[agent-memory-design-investigation](../project/agent-memory-design-investigation.md)）。
- 是否要把开发 Compose override 作为正式团队支持路径；这是工作流和维护成本决策，不应在没有团队偏好的情况下直接改默认 Compose。

## 外部一手来源清单

- [Docker Compose: Control startup and shutdown order](https://docs.docker.com/compose/how-tos/startup-order/)
- [Docker Engine: Bind mounts](https://docs.docker.com/engine/storage/bind-mounts/)
- [Docker Build: Cache optimization](https://docs.docker.com/build/cache/optimize/)
- [Docker Compose Watch](https://docs.docker.com/compose/how-tos/file-watch/)
- [Uvicorn: Settings](https://www.uvicorn.org/settings/)
- [Vite: Features / HMR](https://vite.dev/guide/features.html#hot-module-replacement)
- [Vite: `server.proxy`](https://vite.dev/config/server-options.html#server-proxy)
- [Alembic: Tutorial / migration command](https://alembic.sqlalchemy.org/en/latest/tutorial.html#running-our-first-migration)
- [WeasyPrint: Windows installation](https://doc.courtbouillon.org/weasyprint/stable/first_steps.html#windows)
