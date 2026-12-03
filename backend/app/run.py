"""后端启动入口。

Windows 默认的 ProactorEventLoop 无法运行 psycopg 异步连接，
因此先切换到 SelectorEventLoop，再启动 uvicorn。

运行：backend 目录下 .\\.venv\\Scripts\\python.exe -m app.run
"""

from __future__ import annotations

import os

from app.core.eventloop import ensure_selector_event_loop_policy

ensure_selector_event_loop_policy()

import uvicorn  # noqa: E402


def main() -> None:
    uvicorn.run(
        "app.main:app",
        host=os.getenv("HOST", "127.0.0.1"),
        port=int(os.getenv("PORT", "8000")),
        reload=os.getenv("RELOAD", "0") == "1",
        # Windows + psycopg：强制使用 SelectorEventLoop
        loop="app.core.eventloop:selector_loop_factory",
    )


if __name__ == "__main__":
    main()
