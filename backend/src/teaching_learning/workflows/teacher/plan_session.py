"""Graph-external, one-time session seed creation."""

from pydantic import BaseModel, ConfigDict, Field

from .lesson_plan_constraints import render_length_requirement, render_style_requirement


class PlanAgentSessionSeed(BaseModel):
    model_config = ConfigDict(extra="forbid")
    prompt_revision: str = "plan-v1"
    initial_messages: list[dict[str, object]] = Field(default_factory=list)
    trusted_knowledge_scope: dict[str, object]
    selected_document_descriptors: list[dict[str, str]] = Field(default_factory=list)
    generation_options: dict[str, str]


class PlanAgentSessionInitializer:
    def __init__(self, *, prompt_revision: str = "plan-v1") -> None:
        self.prompt_revision = prompt_revision

    def initialize(self, request: dict[str, object]) -> PlanAgentSessionSeed:
        options = request.get("generation_options") or {
            "length": "standard",
            "style": "lecture",
        }
        scope = request.get("knowledge_scope") or {
            "mode": "all_documents",
            "selected_document_ids": [],
        }
        prompt = str(request.get("plan_prompt") or request.get("topic") or "").strip()
        if not prompt:
            raise ValueError("plan_prompt_required")
        length_requirement = render_length_requirement(
            str(options.get("length", "standard"))
        )
        style_requirement = render_style_requirement(
            str(options.get("style", "lecture"))
        )
        messages = [
            {
                "role": "system",
                "content": (
                    "你是中文教学设计 Plan Agent。使用 5E，最终只输出结构化 JSON。"
                ),
            },
            {
                "role": "user",
                "content": (
                    f"## 教学任务\n{prompt}\n\n## 生成约束\n"
                    f"- 长度：{length_requirement}\n"
                    f"- 风格：{style_requirement}\n"
                    f"- 知识库范围：{scope}"
                ),
            },
        ]
        return PlanAgentSessionSeed(
            prompt_revision=self.prompt_revision,
            initial_messages=messages,
            trusted_knowledge_scope=scope,
            generation_options=options,
        )
