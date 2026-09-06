"""Safe setup and health command for Agent Memory infrastructure."""

import asyncio
import sys
from selectors import SelectSelector

from teaching_learning.config import get_settings
from teaching_learning.memory.backend import build_memory_backend


async def setup_memory() -> None:
    backend = build_memory_backend(get_settings())
    async with backend.open(setup=True) as opened:
        await opened.store.alist_namespaces(limit=1)
    print("store=ok saver=ok vector=ok")


if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.run(
            setup_memory(),
            loop_factory=lambda: asyncio.SelectorEventLoop(SelectSelector()),
        )
    else:
        asyncio.run(setup_memory())
