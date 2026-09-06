# TeachingLearning

一个面向教师与学生的 AI 教学协作平台。项目使用 LangGraph 编排教师 Agent、学生 Agent、知识库检索、长期记忆和人工审批流程，将“备课、命题、复习、作业反馈”组织成可追踪、可恢复的教学工作流。

> 当前仓库是可运行的本地 MVP，默认使用离线 deterministic provider，适合项目演示、功能验证和二次开发。

## 项目亮点

- **教师 Agent**：根据课程资料生成 5E 教案、课件和练习题，并支持引用证据与人工审批。
- **学生 Agent**：根据学习目标和课程材料生成复习内容，结合答题结果提供错题补救和自主练习。
- **知识库与 RAG**：支持 PDF、DOCX、PPTX 等课程资料入库、分块、向量检索和证据回溯。
- **长期记忆**：保存学生学习事件、学习画像和偏好，为后续任务提供个性化上下文。
- **可恢复工作流**：基于 LangGraph checkpoint 支持中断、审批、拒绝重生成、恢复和幂等重试。
- **人机协同**：AI 负责生成和分析，教师保留最终审批权，适合教育场景中的可控交付。
- **可观测性**：提供任务进度事件、结构化工作流日志和 Prometheus 指标。

## 系统架构

```mermaid
flowchart LR
    UI[React / Vite 前端] --> API[FastAPI API]
    API --> OUTBOX[Task Outbox]
    OUTBOX --> WORKER[Celery Worker]
    WORKER --> GRAPH[LangGraph 工作流]
    GRAPH --> CHAT[Chat / LLM Provider]
    GRAPH --> RAG[课程资料检索]
    GRAPH --> MEMORY[Agent Memory]
    GRAPH --> CHECKPOINT[(PostgreSQL Checkpoint)]
    RAG --> PG[(PostgreSQL + pgvector)]
    WORKER --> REDIS[(Redis)]
    GRAPH --> ARTIFACT[DOCX / PPTX / Markdown / PDF]
```

当前 V2 工作流按角色隔离：

- 教师侧：`lesson_plan`、`teacher_exercise`。
- 学生侧：`review_material`、`teacher_homework`、`self_exercise`。
- 文档侧：`processing → parse → chunk → embed → persist`。

更多流程图见 [`docs/architecture/current-langgraph-workflow.md`](docs/architecture/current-langgraph-workflow.md)。

## Agent 能力

本项目的 Agent 能力不只体现在生成文本，还体现在工作流决策和工具协作：

| 能力 | 项目中的体现 |
| --- | --- |
| 任务理解 | 从教师或学生任务输入中识别角色、目标、课程和任务类型 |
| 规划与分解 | 将备课、复习和练习拆分为理解、检索、生成、校验和审批步骤 |
| 工具调用 | 按需调用课程检索、研究、记忆、题目生成和产物渲染能力 |
| 证据推理 | 使用课程资料生成带引用的教案、复习内容和练习题 |
| 个性化教学 | 根据学生答题结果、错题和学习画像调整后续任务 |
| 自我修正 | 根据质量校验结果或教师反馈重新生成内容 |
| 长期记忆 | 在跨任务场景中保留学习事件、偏好和能力画像 |
| 安全控制 | 对权限、审批、恢复事件和外部工具调用进行边界校验 |

## 快速体验

### 环境要求

- Docker Desktop 或 Docker Engine + Compose
- Windows、Linux 或 macOS
- 若执行本机 Python 测试：已有 Conda `Teach` 环境，Python 3.12

### 启动演示环境

```bash
git clone https://github.com/26516515111/teaching-system.git
cd teaching-system
docker compose up -d --build
```

等待服务健康后访问：<http://localhost:8080>

演示账号：

| 角色 | 用户名 | 密码 |
| --- | --- | --- |
| 教师 | `mvp_teacher` | `TeacherMvp!2026` |
| 学生 | `mvp_student` | `StudentMvp!2026` |

课程邀请码：`TEACHING-MVP-2026`

健康检查：

```bash
curl http://localhost:8000/api/health
docker compose ps
```

关闭服务但保留数据：

```bash
docker compose down
```

如需删除本地数据库、Redis 和对象存储数据，才执行 `docker compose down -v`。

## 演示流程

1. 以教师账号登录，进入课程工作区。
2. 上传或使用预置课程资料。
3. 创建教案或练习题任务。
4. 查看 Agent 生成内容、引用证据和工作流时间线。
5. 审批、要求修改或重新生成内容。
6. 切换到学生账号，创建复习任务并提交练习。
7. 查看学习反馈、错题和记忆画像变化。

## Agent 评测

仓库内置离线评测和标准基准结果适配器：

```bash
conda run -n Teach python Evaluation/evaluate_agents.py --repetitions 10
```

当前离线套件主要验证：

- 学生 Review 输出契约和重复运行确定性；
- 教师 5E 教案结构与证据引用约束；
- 题目数量、题型、难度、Bloom 层级和授权证据约束；
- 本地确定性逻辑的延迟基线。

该结果用于证明工作流契约和实现稳定性，不等同于真实 LLM 的语义质量、教学效果、成本或线上吞吐。评测设计和边界见 [`Evaluation/README.md`](Evaluation/README.md)。

运行项目测试：

```bash
make verify-local
make verify-compose
```

真实 API 流程冒烟测试：

```bash
conda run -n Teach python scripts/smoke_teacher.py --base-url http://localhost:8080
conda run -n Teach python scripts/smoke_student.py --base-url http://localhost:8080
```

## 技术栈

- **前端**：React、TypeScript、Vite、Nginx、Playwright
- **后端**：Python 3.12、FastAPI、SQLAlchemy、Alembic
- **Agent 编排**：LangGraph、LangChain Runnable、PostgreSQL Checkpoint
- **异步任务**：Celery、Redis、Task Outbox
- **数据与检索**：PostgreSQL、pgvector、S3 兼容对象存储
- **文档产物**：DOCX、PPTX、Markdown、PDF
- **可观测性**：Prometheus metrics、结构化工作流日志

## 目录结构

```text
backend/       FastAPI、LangGraph 工作流、记忆、检索和测试
frontend/      主前端与浏览器 E2E 测试
frontend-v2/   当前 Compose 使用的 V2 前端
mcp/           文档与研究相关 MCP 服务
Evaluation/    Agent 离线评测与标准基准结果适配器
scripts/       Smoke、数据库准备和黑盒验证脚本
docs/          架构、设计、部署和研究文档
```

## 配置真实模型

默认配置为 `FAKE_PROVIDERS=true`，不会访问外部模型服务。接入真实模型时，在 `.env` 中配置 Chat、Embedding 和可选的 Tavily 参数，并设置：

```env
FAKE_PROVIDERS=false
CHAT_API_KEY=your-chat-key
CHAT_BASE_URL=https://api.openai.com/v1
CHAT_MODEL=gpt-4.1-mini
EMBEDDING_API_KEY=your-embedding-key
EMBEDDING_BASE_URL=https://api.openai.com/v1
EMBEDDING_MODEL=text-embedding-3-small
```

生产环境还需要使用 S3 兼容对象存储、独立密钥和严格的 CORS 配置。完整变量说明见 [`docs/guides/LLM配置说明.md`](docs/guides/LLM配置说明.md) 和 [`docs/guides/启动与登录指南.md`](docs/guides/启动与登录指南.md)。

## 项目边界

- 默认 Compose 配置用于本地演示，不是生产部署配置。
- 离线 deterministic provider 只能验证结构契约和工作流稳定性，不能替代真实模型评测。
- 教学内容上线前应结合教师审批、脱敏教材、真实模型回归集和人工质量评分。
- 生产部署前必须配置真实模型、S3 存储、邮件服务、密钥轮换和独立数据库。

## 相关文档

- [当前 LangGraph 工作流](docs/architecture/current-langgraph-workflow.md)
- [Agent Memory 运维指南](docs/guides/agent-memory-operations.md)
- [本机开发与 Docker 部署](docs/research/local-development-vs-docker.md)
- [Agent 评测说明](Evaluation/README.md)
- [LLM 配置说明](docs/guides/LLM配置说明.md)
- [启动与登录指南](docs/guides/启动与登录指南.md)

## License

当前仓库未声明开源许可证。除非仓库所有者另行授权，请勿将其作为公开开源项目分发或用于商业用途。
