# 知径 · 教学工作台 v2

`frontend-v2` 是完全独立的 React 前端，不导入或打包 `frontend/` 中的任何源码。它拥有自己的 API 客户端、类型、路由、页面、组件、视觉系统、测试和容器配置；v1 可继续单独维护和部署。

## 功能范围

- 教师与学生注册、登录、会话和角色导航
- 教师工作台、学生学习首页和课程轨道
- 课程创建/加入、邀请码、资料上传与解析状态
- 教学设计、备课、练习与复习任务
- 工作流进度、内容预览、审批、作答、发布和产物下载
- 课程学情、个人学习分析、历史记录与资料汇总
- 任务反馈、检查点历史、回滚和偏好记忆管理

## 本地开发

```powershell
cd frontend-v2
npm install
npm run dev
```

默认把 `/api` 和 `/metrics` 代理到 `http://127.0.0.1:8000`。可在 `frontend-v2/.env.local` 中配置：

```dotenv
VITE_DEV_API_PROXY_TARGET=http://127.0.0.1:8000
```

检查：

```powershell
npm test -- --run
npm run typecheck
npm run build
```

## 独立 Docker 镜像

构建上下文只需 `frontend-v2`：

```powershell
docker build -t teaching-learning-frontend-v2 ./frontend-v2
docker run --rm -p 8080:80 `
  -e BACKEND_UPSTREAM=host.docker.internal:8000 `
  teaching-learning-frontend-v2
```

在 Compose 网络中，`BACKEND_UPSTREAM` 默认是 `api:8000`，与当前项目的 API 服务名一致。部署到其他环境时可将其改为任意可访问的后端主机与端口。

Nginx 提供：

- SPA 路由回退到 `index.html`
- `/api/`、`/metrics` 反向代理
- SSE 所需的关闭代理缓冲与长读取超时
- 带长期缓存的指纹静态资源
- `/healthz` 容器健康检查

## 设计方向

设计参考中国大学 MOOC 的高密度课程入口和明确行动区，但不复制其品牌。签名元素是首页“课程轨道”，用墨蓝、教学绿、纸白和提示橙表达课程、进度与待办状态。
