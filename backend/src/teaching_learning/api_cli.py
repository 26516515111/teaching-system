"""Uvicorn entry point with Windows-compatible async database support."""

from __future__ import annotations

import asyncio
import sys

import uvicorn


def selector_loop_factory() -> asyncio.AbstractEventLoop:
    """Return the Windows event loop supported by Psycopg async connections."""
    return asyncio.SelectorEventLoop()


def main() -> None:
    """Configure the event loop before Uvicorn creates the application loop."""
    if sys.platform == "win32" and "--loop" not in sys.argv:
        sys.argv.extend(["--loop", f"{__name__}:selector_loop_factory"])
    uvicorn.main()


if __name__ == "__main__":
    main()
