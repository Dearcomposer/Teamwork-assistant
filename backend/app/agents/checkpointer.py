from __future__ import annotations

import logging

from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from app.core.config import settings

logger = logging.getLogger(__name__)


class CheckpointerManager:
    """LangGraph 检查点存储：只使用 PostgreSQL，失败即报错，不回退 SQLite。

    使用连接池而不是单条长连接：数据库重启后池会丢弃失效连接并自动重连，
    避免此后所有 Agent 运行都因 “server closed the connection unexpectedly” 失败。
    """

    def __init__(self) -> None:
        self._pool: AsyncConnectionPool | None = None
        self.saver = None
        self.backend = "uninitialized"

    async def start(self) -> None:
        if self.saver is not None:
            return
        if not settings.is_postgres:
            raise RuntimeError("LangGraph 检查点仅支持 PostgreSQL，本项目不再使用 SQLite。")

        from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

        pool = AsyncConnectionPool(
            conninfo=settings.psycopg_dsn,
            min_size=1,
            max_size=5,
            open=False,
            kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
            check=AsyncConnectionPool.check_connection,
        )
        await pool.open()
        try:
            self.saver = AsyncPostgresSaver(conn=pool)
            await self.saver.setup()
        except Exception:
            await pool.close()
            self.saver = None
            raise
        self._pool = pool
        self.backend = "postgres"
        logger.info("LangGraph checkpointer: postgres (connection pool)")

    async def stop(self) -> None:
        self.saver = None
        if self._pool is not None:
            await self._pool.close()
        self._pool = None
        self.backend = "stopped"


checkpointer_manager = CheckpointerManager()
