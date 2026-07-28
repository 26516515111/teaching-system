# 角色化界面重设计 — 实施完成（第一期）

依据 `docs/design/设计方案-教师与学生界面.md`（原型 `docs/design/prototype.html`）完成前端实施。`typecheck` / `lint` / 测试 32/32 / 生产构建全部通过，Docker 栈已重建并运行（http://localhost:8080）。

## 交付内容

### 1. 角色化导航与路由
- 教师导航：工作台 / 审批（待办计数徽章）/ 课程 / 资料 / 历史
- 学生导航：学习 / 任务（待办徽章）/ 分析 / 资料 / 历史
- 新路由：`/workspace`、`/approvals`、`/learn`、`/me/analytics`；`/` 按角色重定向；登录后进入角色首页
- 徽章计数 = 需要"我"行动的任务数（教师=waiting_approval，学生=waiting_answer），活跃时 5s 轮询

### 2. 教师首页（features/home/TeacherWorkspace.tsx）
KPI 统计条（待审批 hot 强调）→ 待审批队列（审阅 CTA）→ 进行中任务（TaskProgress）→ 课程入口卡。

### 3. 审批队列页（features/approval/ApprovalsPage.tsx）
全量 waiting_approval 列表 + 空态引导。

### 4. 学生首页（features/home/StudentHome.tsx）
「继续学习」墨绿主卡（待作答任务 + 赭陶 CTA）→ 薄弱点聚合 chips → 最近成绩（得分率变色条）→ 课程入口行。

### 5. 任务页分态布局（TaskConsolePage.tsx）
- **审批态**：步骤条（创建✓→生成✓→审批→完成）+ 左 7 右 5 对比布局，版本全文 + sticky 审批面板
- **作答态**：44rem 单栏专注布局；ExerciseForm 新增 sticky 提交条（作答进度 x/n + 进度条，role=progressbar）
- 其余状态：保留三栏监控态

### 6. 栏目升级
- 课程详情：新增任务段（行动优先排序 + 进度条）
- 资料页：状态筛选 chip 组（全部/解析中/就绪/失败 + 计数）、课程组聚合"x/y 就绪"、文档状态徽章
- 历史页：结果筛选 chip 组；学生行显示分数 + 得分率变色条，教师行显示状态徽章

### 7. 学生分析页（features/analytics/StudentAnalytics.tsx）
KPI 条、成绩趋势 SVG 折线（均值参考线）、知识点掌握度条形图（升序+色阶）、薄弱点明细卡（remediation + 跳转课程生成针对性复习）。数据全部来自现有 Attempt/Score，无新后端字段。

### 8. 设计系统 CSS（AppShell.css 新增 ~600 行）
nav-badge、stat-row/hot、q-card、hero-action、chips、score-row、task-progress-row、f-chip 组、bar/trend 图表、steps、approval-grid、answer-focus/submit-bar 等，全部接入既有 token；移动端断点适配同步补齐。

## 测试适配（4 处）
- auth.test：登录后断言改为角色首页「学习」
- navigation.test：任务导航用学生角色；历史断言限定 `.task-status` 选择器
- courses.test：导航断言更新为新角色化链接

## 已知限制
- 教师「学情」分析未实施：需要后端按课程聚合学生作答的新端点（现有 API 只有本人任务），已在方案中标注
- 课程卡未显示邀请码/学生数：列表端点不返回这些数据（邀请码仅创建时返回一次）
- 本地栈当前以 FAKE_PROVIDERS=true 运行（.env 的真实 Provider 配置会让 seed 守卫拒绝启动：seed_requires_non_production_fake_providers）
