# LLM 配置说明

## 是否必须使用 LLM

项目支持 LLM，但本地默认运行不强制依赖真实模型。

- `FAKE_PROVIDERS=true` 时使用本地 Fake Chat/Embedding Provider，不需要模型 API Key。
- 当前 MVP 备课 Worker 使用确定性工作流节点，基础备课和资料解析可在 Fake 模式下运行。
- 接入真实模型后，聊天 Provider 会调用 OpenAI 兼容接口的 `/chat/completions`，Embedding Provider 会调用 `/embeddings`，对象存储可切换到 S3 兼容服务。

相关实现：

- `backend/src/teaching_learning/config.py`
- `backend/src/teaching_learning/providers/chat.py`
- `backend/src/teaching_learning/providers/embeddings_openai.py`
- `backend/src/teaching_learning/providers/storage_s3.py`
- `backend/src/teaching_learning/providers/runtime.py`

## 三种运行模式

| 模式 | FAKE_PROVIDERS | STORAGE_BACKEND | 用途 |
| --- | --- | --- | --- |
| 离线演示 | `true` | `local` | 本地 MVP，无外部依赖 |
| 真实 AI + 本地存储 | `false` | `local` | 接入真实模型，文件仍存本地 |
| 生产 | `false` | `s3` | 真实模型 + S3 兼容对象存储 |

`APP_ENV=production` 时强制走第三种模式：缺任意密钥或 `STORAGE_BACKEND=local` 都会拒绝启动，详见 `config.py` 的 `validate_production_runtime`。

## OpenAI 兼容接口配置（Chat）

在运行环境变量中配置：

```env
FAKE_PROVIDERS=false
CHAT_API_KEY=你的模型API_KEY
CHAT_BASE_URL=https://api.openai.com/v1
CHAT_MODEL=gpt-4.1-mini
```

使用其他兼容 OpenAI API 的服务时，只需替换服务地址、密钥和模型名称：

```env
CHAT_BASE_URL=https://你的服务地址/v1
CHAT_API_KEY=对应服务的密钥
CHAT_MODEL=对应模型名称
```

项目实际请求地址为：

```text
{CHAT_BASE_URL}/chat/completions
```

`CHAT_BASE_URL` 必须使用 HTTPS（或 localhost 的 HTTP），不能包含查询参数、用户名或密码。

## Embedding Provider 配置

`FAKE_PROVIDERS=false` 时必须配置真实 Embedding Provider，否则资料向量化会失败：

```env
EMBEDDING_API_KEY=你的Embedding_API_KEY
EMBEDDING_BASE_URL=https://api.openai.com/v1
EMBEDDING_MODEL=text-embedding-3-small
EMBEDDING_DIMENSION=1536
```

实际请求地址：

```text
{EMBEDDING_BASE_URL}/embeddings
```

请求体会带 `dimensions` 字段，所以 OpenAI 的 `text-embedding-3-small`/`text-embedding-3-large` 等支持自定义维度的模型可直接用；维度必须与 `EMBEDDING_DIMENSION` 一致，否则会触发 `EmbeddingBatchError`。

### 弹性与成本控制

OpenAI 兼容 Embedding Provider 内置以下保护机制（参数均可通过环境变量调整）：

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `EMBEDDING_TIMEOUT_SECONDS` | `30` | 单次请求超时 |
| `EMBEDDING_MAX_CONNECTIONS` | `20` | 并发上限（asyncio.Semaphore） |
| `EMBEDDING_MAX_BATCH_SIZE` | `64` | 单次请求最大文本数 |
| `EMBEDDING_MAX_INPUT_CHARS_PER_REQUEST` | `1000000` | 单次请求最大字符数 |
| `EMBEDDING_BUDGET_TOKENS` | `2000000` | 滚动窗口内 token 预算 |
| `EMBEDDING_BUDGET_WINDOW_SECONDS` | `3600` | 预算窗口长度 |
| `EMBEDDING_CIRCUIT_FAILURE_THRESHOLD` | `5` | 连续失败几次后熔断 |
| `EMBEDDING_CIRCUIT_RECOVERY_SECONDS` | `60` | 熔断打开多久后进入 half-open |

错误分类：

- `429` → `EmbeddingRateLimitError`（可重试）
- `5xx` / `408` → `EmbeddingTransientError`（可重试）
- `401` / `403` / `422` / `400` / `404` → `EmbeddingResponseError`（不可重试）
- 超时 → `EmbeddingTimeoutError`
- 维度或数量不符 → `EmbeddingBatchError`
- 预算耗尽 → `EmbeddingBudgetExceededError`
- 熔断打开 → `EmbeddingCircuitOpenError`

这些错误会被 ingestion graph 转换为 `embedding_failed:xxx` 写入 `Document.error_summary`，可在任务列表里追踪。

## 对象存储配置

### 本地存储（默认）

```env
STORAGE_BACKEND=local
STORAGE_ROOT=/data/storage
```

文件存到容器内 `/data/storage`，由 Compose 的 `storage_data` 卷持久化。重启容器数据仍在，但容器迁移/扩容时需要手动搬运卷。

### S3 兼容存储（生产）

```env
STORAGE_BACKEND=s3
STORAGE_S3_ENDPOINT_URL=https://你的S3兼容服务地址
STORAGE_S3_BUCKET=teaching-learning-prod
STORAGE_S3_REGION=us-east-1
STORAGE_S3_ACCESS_KEY_ID=最小权限服务账号AccessKey
STORAGE_S3_SECRET_ACCESS_KEY=对应SecretKey
STORAGE_S3_USE_TLS=true
STORAGE_S3_USE_PATH_STYLE=false
```

行为约定：

- 所有对象使用 SHA-256 内容寻址 key：`objects/{digest[:2]}/{digest}{ext}`，与本地存储完全一致，方便双向迁移。
- 写入时启用 SSE-S3 服务端加密（`ServerSideEncryption=AES256`）。
- `delete` 对不存在的 key 幂等；`get_bytes` 对不存在的 key 抛 `FileNotFoundError`。
- 生产建议在 S3 服务端开启版本控制、生命周期规则和跨区域复制；这些不在应用代码内配置。

### 本地 MinIO（开发/预发）

仓库内置 MinIO 服务，默认不启动，需要显式启用 `storage-s3` profile：

```powershell
docker compose --profile storage-s3 up -d --build
```

MinIO 默认监听：

- API：<http://localhost:9000>
- 控制台：<http://localhost:9001>（账号密码由 `STORAGE_S3_ACCESS_KEY_ID` / `STORAGE_S3_SECRET_ACCESS_KEY` 决定）

配套的环境变量：

```env
STORAGE_BACKEND=s3
STORAGE_S3_ENDPOINT_URL=http://localhost:9000
STORAGE_S3_BUCKET=teaching-learning-local
STORAGE_S3_ACCESS_KEY_ID=minio-access-key
STORAGE_S3_SECRET_ACCESS_KEY=minio-secret-key-change-me
STORAGE_S3_USE_TLS=false
STORAGE_S3_USE_PATH_STYLE=true
```

注意：MinIO 默认密码仅用于本地测试，生产请改用真实云对象存储并轮换密钥。

## 搜索 Provider（可选）

备课 Worker 的网络检索能力由 Tavily 提供：

```env
TAVILY_API_KEY=你的Tavily_API_KEY
TAVILY_BASE_URL=https://api.tavily.com
```

`FAKE_PROVIDERS=false` 时若缺失 `TAVILY_API_KEY`，相关接口会直接报错。本地演示可继续用 Fake Search Provider。

## Docker Compose 配置

`docker-compose.yml` 已在 `api` 和 `worker` 共享的 `&backend_environment` 中列出全部相关变量（`STORAGE_BACKEND` / `STORAGE_S3_*` / `CHAT_*` / `EMBEDDING_*` / `TAVILY_*`），从 `.env` 文件读取即可。

最小真实 Provider `.env` 示例：

```env
APP_ENV=production
APP_SECRET_KEY=请替换为足够长的随机串
FAKE_PROVIDERS=false

DATABASE_URL=postgresql+psycopg://user:pass@host:5432/db
REDIS_URL=redis://host:6379/0

CHAT_API_KEY=sk-xxx
CHAT_MODEL=gpt-4.1-mini

EMBEDDING_API_KEY=sk-xxx
EMBEDDING_MODEL=text-embedding-3-small
EMBEDDING_DIMENSION=1536

TAVILY_API_KEY=tvly-xxx

STORAGE_BACKEND=s3
STORAGE_S3_ENDPOINT_URL=https://s3.example.com
STORAGE_S3_BUCKET=teaching-learning-prod
STORAGE_S3_REGION=us-east-1
STORAGE_S3_ACCESS_KEY_ID=AKIAXXX
STORAGE_S3_SECRET_ACCESS_KEY=xxx
STORAGE_S3_USE_TLS=true
STORAGE_S3_USE_PATH_STYLE=false
```

修改后重建 API 和 Worker：

```powershell
docker compose up -d --build api worker
```

不要把真实 API Key 提交到 Git。建议使用本地 `.env`、部署平台密钥或 CI Secret；生产环境进一步用 Secret Manager / Vault / Kubernetes External Secrets 注入（任务 1 范围）。

## 故障排查

| 报错信息 | 原因 | 处理 |
| --- | --- | --- |
| `production_embedding_provider_not_configured` | 已废弃，旧版本残留 | 升级到本次版本后不再出现 |
| `embedding_api_key_required_when_fake_providers_disabled` | `FAKE_PROVIDERS=false` 但未配 `EMBEDDING_API_KEY` | 补齐环境变量 |
| `storage_s3_credentials_required_when_backend_is_s3` | `STORAGE_BACKEND=s3` 但未配 S3 凭据 | 补齐 `STORAGE_S3_ACCESS_KEY_ID` / `STORAGE_S3_SECRET_ACCESS_KEY` |
| `storage_s3_bucket_required_when_backend_is_s3` | `STORAGE_BACKEND=s3` 但未配 bucket | 补齐 `STORAGE_S3_BUCKET` |
| `CHAT_API_KEY is required in production` | `APP_ENV=production` 缺 chat key | 由 `validate_production_runtime` 校验，补齐即可 |
| `STORAGE_BACKEND must be 's3' in production` | 生产环境用了 local 存储 | 切换到 `s3` |
| `embedding_failed:embedding_circuit_open` | 上游连续失败触发熔断 | 查 Worker 日志定位上游故障，等待 `EMBEDDING_CIRCUIT_RECOVERY_SECONDS` 后自动进入 half-open |
| `embedding_failed:embedding_budget_exhausted` | 滚动窗口 token 用尽 | 提高 `EMBEDDING_BUDGET_TOKENS` 或等待窗口滚动 |

## 切换模式后的数据迁移

从 `local` 切换到 `s3` 时，原有本地存储中的对象需要先迁移到 S3：

```sh
# 用 aws-cli / mc 同步内容寻址目录
aws s3 sync /data/storage/ s3://teaching-learning-prod/ --endpoint-url $STORAGE_S3_ENDPOINT_URL
```

由于 key 是内容寻址的 SHA-256 路径，两边数据完全等价，无需重写数据库引用。
