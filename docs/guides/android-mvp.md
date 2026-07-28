# Android APK MVP

## 固定配置

- 应用名：教学工作台
- application ID：`com.teachinglearning.app`
- 最低系统：Android 10（API 29）
- 前端容器：Capacitor WebView
- 测试 API：构建时由 `VITE_API_BASE_URL` 固定；实体机当前使用远端服务器 `http://1.95.64.39:8000`，本机 Docker 验收才使用 `http://192.168.1.248:18000`（模拟器可用 `http://10.0.2.2:18000`）
- 会话：Android Preferences 保存短期 access token；过期后重新登录
- 任务进度：Android 每 3 秒轮询，进入等待操作或终态后停止

## MVP 页面与 API

| 角色 | 保留页面 | 主要 API | 移动改造 |
| --- | --- | --- | --- |
| 通用 | 登录、注册、课程、资料、历史 | `/api/auth/*`、`/api/courses`、`/api/tasks` | Bearer 登录、会话持久化、401 退出 |
| 教师 | 工作台、课程详情、审批、教师分析、任务详情 | `/api/courses/*`、`/api/tasks/*`、`/api/approvals/*`、课程分析接口 | 文件选择上传、任务轮询、产物分享 |
| 学生 | 学习首页、加入课程、练习、学生分析、任务详情 | `/api/courses/join`、`/api/tasks/*/attempts`、学生分析接口 | 任务轮询、练习提交、产物分享 |

登录、首页、课程和任务页均保留；上传沿用系统 WebView 文件选择器。完整实时通知、生产环境切换和商店发布延后。

## 构建

1. 在 `frontend` 目录将 `.env.android.example` 复制为 `.env.android.local`，填写设备可访问的 FastAPI 地址。
2. 后端 `FRONTEND_ORIGINS` 加入 Capacitor 来源 `https://localhost`。测试后端使用 HTTPS 时仍建议填写明确来源，不使用通配符。
3. 执行 `npm run android:sync` 同步 Web 资源和 Capacitor 插件。
4. 执行 `npm run android:apk` 生成 debug APK。

APK 输出：`frontend/android/app/build/outputs/apk/debug/app-debug.apk`。

2026-07-24 本地构建已通过。该 APK 大小约 11 MB，SHA-256 为
`7a89b5772b9ebe8c7976fac2df640c98b932c86a5898235d06ecf113934ea1dc`，
并已验证包名、API 29 最低版本和 Android debug v2 签名。

安装到已开启 USB 调试的设备：

```bash
adb install -r frontend/android/app/build/outputs/apk/debug/app-debug.apk
```

## MVP 验收

教师流程：登录 -> 创建课程 -> 查看邀请码 -> 上传资料 -> 创建任务 -> 审批 -> 下载并打开产物。

学生流程：登录 -> 使用邀请码加入课程 -> 进入学习任务 -> 完成练习 -> 查看评分 -> 打开学习产物。

2026-07-24 已在 Android Emulator `emulator-5554`（API 37）完成内部调试验收：

- 教师 `android_teacher` 登录、强制停止后重启仍保留 Bearer 会话；系统返回键从课程详情返回工作台。
- 课程 `ac1acd1a-5c90-4e93-b3b8-8084601ffce1`（Android MVP Real LLM）创建后，APK 前台恢复/课程查询可见。
- 上传 `android-mvp.md` 后文档状态由 `pending` 处理为 `ready`。
- 任务 `aed29986-163f-4e8c-a0d9-0707cd069e17` 经 `queued -> running -> waiting_approval -> completed` 完成；Worker 日志确认调用 `https://api.deepseek.com/chat/completions` 并返回 200，实际使用云端 Chat provider。
- 审批后 APK 展示版本内容及 DOCX/PPTX “打开或分享”入口；系统文件选择器和分享面板仍需人工点按确认。

模拟器和真实设备各执行一次。记录设备版本、课程 ID、两个任务 ID、上传文件名、关键状态与截图；当前环境已完成模拟器主链路，尚未连接独立真实 Android 设备。

## 后续增强（本分支不实现）

以下内容仅展示，不属于本 MVP：Android Keystore 与 refresh token 轮换、认证和 CSRF 安全审计、弱网和后台常驻优化、SSE 或推送通知、全格式兼容、设备矩阵、Android CI、正式签名、AAB、商店发布、生产 HTTPS/监控/备份，以及性能、无障碍、隐私与合规建设。

## 已知限制

- access token 过期后需要重新登录。
- HTTP 测试后端只用于内部调试；正式环境应使用 HTTPS。
- 只交付 debug APK，不包含正式签名或 AAB。
- 当前环境无法替代真实设备完成系统文件选择器和分享面板验收。
