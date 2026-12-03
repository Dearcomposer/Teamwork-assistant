from __future__ import annotations

import asyncio
import sys


def ensure_selector_event_loop_policy() -> None:
    """Windows 上 psycopg 异步模式不支持默认的 ProactorEventLoop。

    必须在创建事件循环之前调用；uvicorn 启动入口见 app/run.py。
    """
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())


def selector_loop_factory(use_subprocess: bool = False):
    """传给 uvicorn 的自定义 loop 工厂（返回事件循环实例）。"""
    return asyncio.SelectorEventLoop()
