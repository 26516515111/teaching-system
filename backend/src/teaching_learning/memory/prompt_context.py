"""Single bounded renderer from Memory values to model prompt text."""

from dataclasses import dataclass

from teaching_learning.memory.schemas import RetrievedEpisode, SemanticSnapshot


@dataclass(frozen=True)
class MemoryPromptContext:
    max_chars: int

    def render(
        self,
        *,
        task_input: dict[str, object],
        snapshot: SemanticSnapshot,
        episodes: list[RetrievedEpisode],
    ) -> str:
        sections = [
            self._task_requirements(task_input),
            self._profile(snapshot),
            self._episodes(episodes),
        ]
        return "\n\n".join(section for section in sections if section)[: self.max_chars]

    @staticmethod
    def _task_requirements(task_input: dict[str, object]) -> str:
        requirements = [
            f"{key}={value}"
            for key, value in sorted(task_input.items())
            if key in {"verbosity", "difficulty"} and isinstance(value, str)
        ]
        return f"本次任务明确要求: {', '.join(requirements)}" if requirements else ""

    @staticmethod
    def _profile(snapshot: SemanticSnapshot) -> str:
        if not snapshot.labels:
            return ""
        values = [f"{label.semantic_key}={label.value}" for label in snapshot.labels]
        return "用户偏好参考（仅影响输出风格，不是课程事实）: " + ", ".join(values)

    @staticmethod
    def _episodes(episodes: list[RetrievedEpisode]) -> str:
        summaries = [
            episode.summary for episode in episodes if not episode.task_archived
        ]
        return (
            "历史任务线索，不是课程事实或引用来源: " + " | ".join(summaries)
            if summaries
            else ""
        )
