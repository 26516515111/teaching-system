# Agent 性能评测

运行离线基线（使用仓库内 deterministic provider，不访问网络）：

```powershell
conda run -n Teach python Evaluation/evaluate_agents.py
```

脚本会在 `Evaluation/results/latest.json` 写入机器可读结果，在
`Evaluation/results/latest.md` 写入摘要；`--repetitions N` 可增加每个异步用例
的重复次数，`--output-dir PATH` 可指定报告目录。

当前套件覆盖：

- 学生 Review Agent：Pydantic 输出契约、证据到章节的覆盖率、重复运行确定性、端到端本地延迟。
- 教师 Lesson Plan Validator：5E（Engage/Explore/Explain/Elaborate/Evaluate）阶段和证据引用校验。
- Question Agent Validator：题量、题型、难度对应 Bloom/RBT 层级和授权 evidence 引用。

默认门槛是所有固定用例通过且 P95 延迟不超过 100 ms。延迟只代表本机确定性
逻辑，不代表远程 LLM 的首 token、生成质量、费用或并发吞吐。当前已知边界是：
空 evidence 会使 `deterministic_review_generator` 生成空 sections，而
`StudentReviewContent` 要求至少一个 section；该场景应在后续产品决策（拒绝请求
或返回兜底内容）后加入数据集。真实 Provider 评测还需要脱敏数据、API 凭据、成本
预算和单独的并发/质量协议，不能直接用本报告替代。

## AgentBench / HASEB 标准基准

标准基准由各自平台负责执行；本仓库只负责接收导出结果并统一汇总，绝不在缺少
平台结果时生成“标准分数”。适配器位于 `Evaluation/run_standard_benchmarks.py`，
接受 JSON、JSONL，或包含 `results` / `records` 数组的 JSON。每条记录至少应包含
`task_id`（或 `id`）和 `success`（也接受 `passed`）；可选字段为
`capability`/`category`、`score`/`reward`、`latency_ms`/`latency`。

典型流程：

1. 按 [AgentBench 官方仓库](https://github.com/THUDM/AgentBench) 的环境说明安装
   依赖，并用项目 Agent 的 API/CLI 作为被测对象运行所需任务。保存平台原始
   JSON/JSONL 导出，不要手工改写分数。
2. 按 HASEB 发布方提供的 runner/数据集运行安全、记忆或其他能力任务，保存原始
   导出；如字段不同，在导出阶段映射到上述通用字段。
3. 汇总一个或两个平台的结果：

```powershell
conda run -n Teach python Evaluation/run_standard_benchmarks.py `
  --agentbench-results path\to\agentbench-results.jsonl `
  --haseb-results path\to\haseb-results.jsonl `
  --output Evaluation/results/standard-benchmarks.json
```

报告按 `benchmark × capability` 输出样本数、成功率、平均分和 P95 延迟。请在报告
旁记录平台 commit/tag、任务清单、运行时间、并发度和配置摘要；不同版本、任务子集
或提示词产生的分数不可直接横向比较。
