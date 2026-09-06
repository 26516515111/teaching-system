"""Single source of truth for plan length/style prompt and validation rules."""

from typing import Literal

LENGTH_REQUIREMENTS: dict[str, str] = {
    "concise": "正文约 1800–2500 个中文字符；完整覆盖 5E；建议 5–8 页课件。",
    "standard": (
        "正文约 3000–4500 个中文字符；每个 5E 阶段包含活动与评价；建议 8–12 页课件。"
    ),
    "detailed": (
        "正文约 5000–8000 个中文字符；包含差异化指导、常见误解和评价量规；"
        "建议 12–18 页课件。"
    ),
}
STYLE_REQUIREMENTS: dict[str, str] = {
    "lecture": "以清晰讲解和示范为主，但仍保留 Explore 与 Evaluate 活动。",
    "interactive": "每个阶段至少包含一次提问、讨论、同伴反馈或即时检查。",
    "inquiry": "强调问题、假设、证据、解释和反思链条。",
    "project_based": "以真实成果任务组织 5E，明确里程碑、分工和评价量规。",
}


def render_length_requirement(
    value: Literal["concise", "standard", "detailed"] | str,
) -> str:
    return LENGTH_REQUIREMENTS.get(value, LENGTH_REQUIREMENTS["standard"])


def render_style_requirement(
    value: Literal["lecture", "interactive", "inquiry", "project_based"] | str,
) -> str:
    return STYLE_REQUIREMENTS.get(value, STYLE_REQUIREMENTS["lecture"])
