"""Prompt and parser definitions for the RBT Question Agent."""

import json

from langchain_core.output_parsers import PydanticOutputParser
from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel, ConfigDict, Field

from teaching_learning.workflows.common.contracts.exercises import ExerciseDraft


class GeneratedExerciseSet(BaseModel):
    model_config = ConfigDict(extra="forbid")
    questions: list[ExerciseDraft] = Field(min_length=1, max_length=100)


QUESTION_OUTPUT_PARSER = PydanticOutputParser(pydantic_object=GeneratedExerciseSet)
QUESTION_OUTPUT_EXAMPLE = json.dumps(
    {
        "questions": [
            {
                "exercise_type": "objective",
                "prompt": "示例题干",
                "options": ["A", "B"],
                "standard_answer": "A",
                "rubric": None,
                "knowledge_point": "示例知识点",
                "max_score": 10,
                "bloom_level": "Understand",
                "evidence_ids": ["ev-1"],
            }
        ]
    },
    ensure_ascii=False,
    separators=(",", ":"),
)
QUESTION_SYSTEM_PROMPT = """你是中文教学命题 Question Agent。
Assessment: RBT = Remember | Understand | Apply | Analyze | Evaluate | Create。
学习理论：艾宾浩斯遗忘曲线与间隔效应（spacing effect）。
依据学习记录优先练习可能遗忘或尚未巩固的知识点，通过间隔提取促进长期保持；
无充分学习数据时不得虚构遗忘率或最佳复习时间。
首次先调用 course_rag_tool；仅依据授权 evidence 命题。最终仅输出结构化 JSON。"""
QUESTION_PROMPT = ChatPromptTemplate.from_messages(
    [
        ("system", QUESTION_SYSTEM_PROMPT),
        (
            "human",
            """## 命题任务
{question_requirement}

## 命题约束
- 题型：{question_types}
- 数量：{question_count}
- 难度：{difficulty_requirement}
- RBT 目标：{bloom_targets}
- 知识库范围：{retrieval_scope}
- 可检索文件：{selected_documents}
- 修订反馈：{revision_feedback}

## 输出契约
{format_instructions}

## 输出示例
{output_example}""",
        ),
    ]
)
