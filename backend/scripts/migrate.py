"""按当前 SQLAlchemy 模型建表 / 补齐字段（幂等）。

仅支持 PostgreSQL；可重复执行，适合 docker compose 首次启动后手动初始化。
运行：
    backend 目录下 .\\.venv\\Scripts\\python.exe scripts\\migrate.py
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import text  # noqa: E402

from app import models  # noqa: E402,F401  确保模型注册
from app.core.config import settings  # noqa: E402
from app.core.database import engine, init_db  # noqa: E402
from app.core.eventloop import ensure_selector_event_loop_policy  # noqa: E402


async def main() -> None:
    if not settings.is_postgres:
        raise SystemExit("本项目仅支持 PostgreSQL，DATABASE_URL 必须是 postgresql+psycopg://...")
    print("DATABASE_URL:", settings.sqlalchemy_url)
    # init_db 会建表、补充 password_hash/uid 列、回填 UID 并建立唯一索引。
    await init_db()
    async with engine.begin() as conn:
        version = (await conn.execute(text("SHOW server_version"))).scalar_one()
        print("PostgreSQL server_version:", version)
        rows = (
            await conn.execute(
                text(
                    "SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename"
                )
            )
        ).scalars().all()
        print("已就绪的表:", ", ".join(rows))
    await engine.dispose()
    print("迁移完成。")


if __name__ == "__main__":
    ensure_selector_event_loop_policy()
    asyncio.run(main())
