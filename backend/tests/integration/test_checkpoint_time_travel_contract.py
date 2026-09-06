import os
from typing import TypedDict
from uuid import uuid4

import pytest
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.graph import END, START, StateGraph

from teaching_learning.memory.rollback import fork_checkpoint


class ContractState(TypedDict):
    value: int
    branch_id: str


def _postgres_url() -> str:
    return os.environ["DATABASE_URL"].replace(
        "postgresql+psycopg://", "postgresql://", 1
    )


def _graph(checkpointer: object) -> object:
    graph = StateGraph(ContractState)
    graph.add_node("increment", lambda state: {"value": state["value"] + 1})
    graph.add_edge(START, "increment")
    graph.add_edge("increment", END)
    return graph.compile(checkpointer=checkpointer)


@pytest.mark.asyncio
async def test_checkpoint_can_fork_without_overwriting_history() -> None:
    thread_id = f"memory-contract-{uuid4()}"
    async with AsyncPostgresSaver.from_conn_string(_postgres_url()) as saver:
        await saver.setup()
        graph = _graph(saver)
        base = {"configurable": {"thread_id": thread_id}}
        await graph.ainvoke({"value": 1, "branch_id": "branch-1"}, config=base)
        history = [snapshot async for snapshot in graph.aget_state_history(base)]
        fork = await graph.aupdate_state(
            history[-1].config,
            {"branch_id": "branch-2", "value": 10},
            as_node="increment",
        )
        await graph.ainvoke(None, config=fork)
        final = [snapshot async for snapshot in graph.aget_state_history(base)]
        assert any(item.values.get("branch_id") == "branch-1" for item in final)
        assert any(item.values.get("branch_id") == "branch-2" for item in final)
        await saver.adelete_thread(thread_id)
        assert [item async for item in graph.aget_state_history(base)] == []


@pytest.mark.asyncio
async def test_memory_rollback_fork_infers_source_node_and_preserves_history() -> None:
    thread_id = f"memory-rollback-contract-{uuid4()}"
    async with AsyncPostgresSaver.from_conn_string(_postgres_url()) as saver:
        await saver.setup()
        graph = _graph(saver)
        base = {"configurable": {"thread_id": thread_id}}
        await graph.ainvoke({"value": 1, "branch_id": "branch-1"}, config=base)
        history = [snapshot async for snapshot in graph.aget_state_history(base)]
        target = history[-1]
        checkpoint_id = target.config["configurable"]["checkpoint_id"]
        await fork_checkpoint(
            graph,
            thread_id=thread_id,
            checkpoint_ns="",
            checkpoint_id=checkpoint_id,
            branch_id="branch-2",
            input_patch={},
        )
        final = [snapshot async for snapshot in graph.aget_state_history(base)]
        assert any(item.values.get("branch_id") == "branch-1" for item in final)
        assert any(item.values.get("branch_id") == "branch-2" for item in final)
        await saver.adelete_thread(thread_id)
