# 学生 Review Agent 的教学设计依据

## 结论摘要

面向学生的 Review Agent 不应只是把课程资料重新摘要一遍。更合适的主流学习科学取向是：

以 Mayer 的 SOI 信息加工理论作为顶层框架：Selecting（选择关键信息）、Organizing（组织信息结构）、Integrating（将新信息与先验知识整合）。

1. 以检索练习（retrieval/practice testing）作为复习主线；
2. 用间隔复习（distributed practice/spacing）安排后续复习；
3. 用精加工、自我解释和概念联系帮助学生理解；
4. 根据学生作答或暴露出的薄弱点提供反馈和下一步建议；
5. 在新旧知识之间交替和混合练习，而不是只进行连续重复阅读。

在 Prompt 中，retrieval practice、self-explanation、elaboration、feedback 和 spacing 是 SOI 框架下的具体教学策略：retrieval practice 支持信息提取，self-explanation 和 elaboration 支持组织与整合，feedback 修正错误模型，spacing 支持长期保持。

## 主要来源与设计含义

### Dunlosky 等：学习技术综述

来源：[Improving Students’ Learning With Effective Learning Techniques](https://doi.org/10.1177/1529100612453266)，`Psychological Science in the Public Interest`，2013。

该综述将 practice testing 和 distributed practice 评为高效用学习技术；self-explanation、elaborative interrogation 和 interleaving 具有一定效用，但效果依赖任务与学习者。对 Review Agent 的直接启示是：输出应包含主动回忆、解释原因、知识联系和后续间隔安排，而不是默认输出长篇重述。

### Roediger 与 Karpicke：测试增强学习

来源：[Test-Enhanced Learning](https://doi.org/10.1111/j.1467-9280.2006.01693.x)，`Psychological Science`，2006。

研究主题支持“从记忆中提取”本身能够增强长期保持。因此 Review Agent 应优先生成低风险的回忆提示、简短自测和答案核对线索，让学生先尝试回忆，再查看解释。

### Kalyuga 等：问题解决与示例学习

来源：[When problem solving is superior to studying worked examples](https://doi.org/10.1037/0022-0663.93.3.579)，`Journal of Educational Psychology`，2001。

该研究支持在具备一定先备知识时，让学习者进行问题解决可能优于单纯阅读完整示例。对 Review Agent 的启示是：复习内容可以从概念解释过渡到提示式问题和自我解释，而不是只展示最终答案。

## Review Agent V1 的提示词原则

### 内容结构

Review Agent 每次生成的复习材料应尽量体现以下类型的教学行为和 sections：

- `concept_summary`：核心概念的准确、简洁解释；
- `connections`：概念之间的因果、层级或对比关系；
- `retrieval_prompts`：不立即给答案的主动回忆提示；
- `self_explanation`：要求学生解释“为什么”和“如何判断”；
- `common_misconceptions`：结合证据说明常见误解；
- `next_review`：根据难度和薄弱点给出后续间隔复习建议。

这些是 Agent 的设计原则，不是固定执行步骤。Agent 可以根据任务、可用上下文和工具结果自主决定是否读取学习画像、检索课程资料或使用外部搜索；Prompt 不应强制规定工具调用顺序。

当前 `StudentReviewContent` 只有 `heading` 和 `body`，因此 V1 可以先用 section heading 承载这些类型；后续如果需要前端结构化渲染，再扩展内容模型。

### Agent 行为

- 先调用授权课程 `course_rag_tool`；
- 将课程证据作为唯一事实来源；
- 生成主动回忆问题时，不在同一段立即泄露完整答案；
- 根据 `memory_context` 和历史薄弱点调整难度与复习重点；
- 明确区分课程证据、学生记忆和外部搜索证据；
- 外部 `search_tool` 只用于补充背景，不覆盖课程事实；
- 生成结果必须通过 `StudentReviewContent` 校验。

## 对 Exercise Agent 的结论

Exercise Agent 不需要重新设计一套题目提示词。教师的 `question_agent.py` 已经包含：

- RBT/Bloom 目标；
- 题型、数量和难度约束；
- `course_rag_tool` 使用要求；
- `ExerciseDraft` 输出示例；
- objective/subjective 评分契约。

因此建议直接复用：

- `QUESTION_SYSTEM_PROMPT`；
- `QUESTION_PROMPT`；
- `QUESTION_OUTPUT_PARSER`；
- `QUESTION_OUTPUT_EXAMPLE`；
- `GeneratedExerciseSet`。

学生侧只需补充或覆盖运行时变量：

- 学生的 `memory_context`；
- 学生选择的课程范围；
- `question_types`、`difficulty`、`question_count`；
- 学生当前薄弱知识点；
- 自主练习的任务目标。

这样可以保证教师命题和学生自主练习使用同一套题目质量标准，避免两个 Agent 产生不一致的题目数据契约。

## 对当前实现的建议

1. 新建学生 Review Prompt 模块，负责教学复习策略和 `StudentReviewContent` 输出。
2. Exercise Agent 直接导入教师 `question_agent.py` 的 parser、example 和 prompt 常量。
3. 在调用 Exercise Prompt 时增加学生上下文变量，而不是复制一份 Question Prompt。
4. 后续扩展 `StudentReviewContent`，将复习提示、答案揭示、误区和间隔建议从纯文本 section 中结构化出来。

## 学生面板数据注入

Review Agent 应在需要诊断学习状态时，通过独立的 `student_learning_profile_tool` 读取学生面板聚合统计，不把知识点掌握度、薄弱点或错误模式预先拼接进 Human Prompt。建议工具至少提供：知识点作答数量、正确数量、掌握度/错误率、近期错误次数、最近复习时间和错误模式。

这些数据用于确定复习优先级：低掌握度、较高错误率、近期连续错误或长期未复习的知识点可以优先进入复习材料。工具结果不能被当作学生能力的绝对判定；样本量不足时，Agent 应降低诊断语气并优先安排低风险检索练习。

当前实现注意：`frontend/src/features/analytics/StudentAnalytics.tsx` 主要基于学生任务列表在前端估算最近测验和薄弱点，并不提供一个可供后端 Agent 直接调用的学生学习画像接口。因此，正式接入 `student_learning_profile_tool` 前，需要把同一套聚合逻辑下沉到后端服务或新增学生分析 API，再由工作流运行时按 `student_id` 和 `course_id` 注入。
