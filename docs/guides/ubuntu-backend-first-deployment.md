# 后端首次部署执行方案（Windows 本地 -> Ubuntu 服务器）

本方案用于在一台全新的 Ubuntu Linux 服务器部署本项目后端。部署目标只包含 PostgreSQL、Redis、FastAPI API 和 Celery Worker；不迁移本机课程、账号、上传文件或 Docker 数据卷。

后端镜像不包含环境变量、数据库数据或文件存储。真实密钥仅放在服务器的 `.env` 文件中，不能写入镜像或提交到 Git。

## 0. 部署前填写的变量

将下面的占位符替换为自己的实际信息，后续命令直接使用：

```text
SERVER_USER=deploy
SERVER_IP=服务器公网 IP 或域名
SERVER_DIR=/opt/teaching-learning
IMAGE_TAG=20260725
```

假设本机 Windows 项目目录为：

```text
E:\新建文件夹\LangGraphy\code\TeachingLearning
```

以下镜像构建命令默认远程 Ubuntu 是 Intel/AMD `amd64` 架构。若服务器是 ARM64，请在构建前改用 `docker buildx build --platform linux/arm64 ... --load`。

---

## 一、本地 Windows：构建和上传

### 1. 确认本地 Docker 可用

打开 WSL 终端，在项目根目录执行：

```bash
cd "/mnt/e/新建文件夹/LangGraphy/code/TeachingLearning"
docker version
```

应同时显示 Docker Client 和 Docker Server 信息。Docker Desktop 必须保持启动。

### 2. 构建后端镜像

```bash
docker build \
  -t teaching-learning-backend:20260725 \
  ./backend
```

确认镜像存在：

```bash
docker images | rg teaching-learning-backend
```

预期包含：

```text
teaching-learning-backend   20260725
```

### 3. 导出镜像并压缩

```bash
docker save teaching-learning-backend:20260725 \
  | gzip > teaching-learning-backend-20260725.tar.gz

ls -lh teaching-learning-backend-20260725.tar.gz
```

该文件是后端 Python 运行环境、应用代码、数据库迁移和生成文档所需字体的完整镜像。

### 4. 创建服务器专用 Compose 文件

在本地项目根目录复制 Compose 文件：

```bash
cp docker-compose.yml docker-compose.server.yml
```

编辑 `docker-compose.server.yml`，在 `api` 服务中将：

```yaml
build:
  context: ./backend
```

替换为：

```yaml
image: teaching-learning-backend:20260725
```

在 `worker` 服务中执行相同替换：

```yaml
image: teaching-learning-backend:20260725
```

服务器不部署 Web 前端，因此保留 `frontend` 服务定义即可，但启动命令只指定 `postgres redis api worker`。

### 5. 禁止数据库和 Redis 暴露到公网

在 `docker-compose.server.yml` 中删除 `postgres` 的以下内容：

```yaml
ports:
  - "${POSTGRES_PORT:-5432}:5432"
```

删除 `redis` 的以下内容：

```yaml
ports:
  - "${REDIS_PORT:-6393}:6379"
```

保留 `api` 的端口映射：

```yaml
ports:
  - "${API_PORT:-8000}:8000"
```

首次测试可通过 `8000` 访问 API；正式 Android 客户端应在后续接入 HTTPS 域名和反向代理。

### 6. 创建服务器专用环境变量文件

复制模板：

```bash
cp .env.example .env.server
```

编辑 `.env.server`。不要把本机 `.env` 原样复制到服务器；应使用独立的生产密码与独立的 Provider 密钥。

最小真实 Provider 配置如下。所有 `REPLACE_*` 值均必须替换，且不能提交到 Git：

```env
APP_ENV=production
APP_SECRET_KEY=REPLACE_WITH_A_NEW_RANDOM_SECRET
FAKE_PROVIDERS=false

POSTGRES_DB=teaching_learning
POSTGRES_USER=teaching_learning
POSTGRES_PASSWORD=REPLACE_WITH_A_STRONG_DATABASE_PASSWORD
DATABASE_URL=postgresql+psycopg://teaching_learning:REPLACE_WITH_A_STRONG_DATABASE_PASSWORD@postgres:5432/teaching_learning
REDIS_URL=redis://redis:6379/0

STORAGE_BACKEND=local
STORAGE_ROOT=/data/storage

API_PORT=8000
FRONTEND_ORIGINS=https://localhost

CHAT_API_KEY=REPLACE_WITH_CHAT_PROVIDER_KEY
CHAT_BASE_URL=https://api.deepseek.com
CHAT_MODEL=deepseek-v4-flash
CHAT_TIMEOUT_SECONDS=90

EMBEDDING_API_KEY=REPLACE_WITH_EMBEDDING_PROVIDER_KEY
EMBEDDING_BASE_URL=REPLACE_WITH_EMBEDDING_PROVIDER_BASE_URL
EMBEDDING_MODEL=Qwen/Qwen3-Embedding-8B
EMBEDDING_DIMENSION=4096
EMBEDDING_SEND_DIMENSIONS=false

TAVILY_API_KEY=REPLACE_WITH_TAVILY_KEY
```

生成 `APP_SECRET_KEY`：

```bash
openssl rand -hex 32
```

若只验证容器能启动、不验证真实 LLM，可临时设置：

```env
FAKE_PROVIDERS=true
```

此时无需填写 Chat、Embedding 和 Tavily 密钥。

### 7. 通过 SSH 上传三个文件

以下命令在 WSL 项目根目录执行。将 `deploy` 和 `SERVER_IP` 换成实际服务器信息：

```bash
scp teaching-learning-backend-20260725.tar.gz \
  deploy@SERVER_IP:/tmp/

scp docker-compose.server.yml \
  deploy@SERVER_IP:/tmp/docker-compose.yml

scp .env.server \
  deploy@SERVER_IP:/tmp/.env
```

SSH 传输加密，但 `.env.server` 仍包含敏感信息。确认上传完成后，不要在聊天记录、截图或 Git 提交中泄露其内容。

---

## 二、远程 Linux Ubuntu：导入和启动

### 1. SSH 登录服务器

```bash
ssh deploy@SERVER_IP
```

### 2. 安装 Docker Compose

Ubuntu 22.04/24.04 执行：

```bash
sudo apt update
sudo apt install -y ca-certificates curl
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker "$USER"
```

退出并重新 SSH 登录，使 Docker 用户组权限生效：

```bash
exit
ssh deploy@SERVER_IP
```

检查环境：

```bash
docker --version
docker compose version
```

### 3. 创建部署目录并放置文件

```bash
sudo mkdir -p /opt/teaching-learning
sudo chown -R "$USER":"$USER" /opt/teaching-learning

mv /tmp/teaching-learning-backend-20260725.tar.gz /opt/teaching-learning/
mv /tmp/docker-compose.yml /opt/teaching-learning/docker-compose.yml
mv /tmp/.env /opt/teaching-learning/.env

cd /opt/teaching-learning
chmod 600 .env
ls -la
```

部署目录应为：

```text
/opt/teaching-learning/
├── .env
├── docker-compose.yml
└── teaching-learning-backend-20260725.tar.gz
```

### 4. 导入后端镜像

```bash
cd /opt/teaching-learning

gunzip teaching-learning-backend-20260725.tar.gz
docker load -i teaching-learning-backend-20260725.tar
docker images | grep teaching-learning-backend
```

预期输出：

```text
teaching-learning-backend   20260725
```

### 5. 检查 Compose 配置

```bash
docker compose config
```

确认 `api` 和 `worker` 服务使用：

```yaml
image: teaching-learning-backend:20260725
```

不能仍然显示：

```yaml
build:
  context: ./backend
```

### 6. 启动后端服务

```bash
docker compose up -d postgres redis api worker
```

第一次执行会自动下载 PostgreSQL 和 Redis 官方镜像，并创建新的空数据库、Redis 数据卷和文件存储卷。

查看状态：

```bash
docker compose ps
```

等待 API 与 Worker 变为 `healthy`。首次启动时 API 会自动执行数据库迁移和种子初始化。

### 7. 查看启动日志

API 日志：

```bash
docker compose logs -f api
```

Worker 日志：

```bash
docker compose logs -f worker
```

停止实时日志查看：

```text
Ctrl+C
```

这不会停止容器。

### 8. 验证 API 与 Worker

服务器本机检查 API：

```bash
curl http://127.0.0.1:8000/api/health
```

检查 Worker：

```bash
docker compose exec worker \
  celery -A teaching_learning.celery_app:celery_app inspect ping
```

输出包含 `pong` 即表示 Worker 可用。

### 9. 设置防火墙（临时 HTTP 验收）

如果需要通过服务器公网 IP 进行临时 APK 验收，开放 SSH 与 API 端口：

```bash
sudo ufw allow OpenSSH
sudo ufw allow 8000/tcp
sudo ufw enable
sudo ufw status
```

从本机测试：

```bash
curl http://SERVER_IP:8000/api/health
```

PostgreSQL 与 Redis 不应出现在防火墙开放列表中。

---

## 三、Android APK 指向服务器

后端服务启动并通过健康检查后，本地编辑：

```text
frontend/.env.android.local
```

临时公网 HTTP 验收：

```env
VITE_API_BASE_URL=http://SERVER_IP:8000
```

正式使用应先配置 HTTPS 域名，然后改为：

```env
VITE_API_BASE_URL=https://api.example.com
```

重新构建 APK：

```bash
cd frontend
npm run android:apk
```

APK 输出位置：

```text
frontend/android/app/build/outputs/apk/debug/app-debug.apk
```

真实设备不能使用 `http://10.0.2.2:8000`，该地址只适用于 Android 模拟器。

---

## 四、常用运维命令

进入部署目录：

```bash
cd /opt/teaching-learning
```

查看状态：

```bash
docker compose ps
```

查看最近日志：

```bash
docker compose logs --tail=100 api worker
```

重启 API 和 Worker：

```bash
docker compose restart api worker
```

停止服务但保留数据卷：

```bash
docker compose down
```

不要执行：

```bash
docker compose down -v
```

该命令会删除 PostgreSQL、Redis 和本地文件存储卷；即使本次是首次部署，后续产生的数据也会丢失。

---

## 五、首次部署完成标准

以下全部满足时，服务器后端部署完成：

- `docker compose ps` 中 `postgres`、`redis`、`api` 和 `worker` 均正常运行，API 与 Worker 为 `healthy`。
- `curl http://127.0.0.1:8000/api/health` 返回健康状态。
- `celery inspect ping` 返回 `pong`。
- 使用真实 Provider 时，Worker 日志出现 Chat Provider 的成功 HTTP 响应。
- Android APK 的 `VITE_API_BASE_URL` 已改为服务器地址并重新构建。

HTTPS、域名、反向代理、自动备份和 CI/CD 均属于首次部署之后的增强工作，不在本执行方案内。
