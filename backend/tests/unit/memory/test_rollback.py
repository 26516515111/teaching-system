import pytest

from teaching_learning.memory.rollback import (
    RollbackRejectedError,
    validate_rollback_patch,
)


def test_rollback_patch_rejects_non_whitelisted_state() -> None:
    with pytest.raises(RollbackRejectedError, match="rollback_patch_not_allowed"):
        validate_rollback_patch({"authenticated_profile": {"id": "other"}})


@pytest.mark.asyncio
async def test_fork_checkpoint_lets_langgraph_infer_source_node() -> None:
    calls: list[object] = []

    class Graph:
        async def aupdate_state(self, target, update, *, as_node=None):
            calls.append(as_node)
            return {"configurable": {"thread_id": "forked"}}

        async def ainvoke(self, value, *, config):
            return {"status": "completed"}

    from teaching_learning.memory.rollback import fork_checkpoint

    result = await fork_checkpoint(
        Graph(),
        thread_id="thread",
        checkpoint_ns="",
        checkpoint_id="checkpoint",
        branch_id="branch",
        input_patch={},
    )

    assert result == {"status": "completed"}
    assert calls == [None]
