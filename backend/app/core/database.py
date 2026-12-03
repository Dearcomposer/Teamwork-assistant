from __future__ import annotations

import logging
from collections.abc import AsyncIterator

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.core.config import settings

logger = logging.getLogger(__name__)


class Base(DeclarativeBase):
    pass


engine = create_async_engine(
    settings.sqlalchemy_url,
    echo=False,
    pool_pre_ping=True,
)

SessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False, autoflush=False)


async def get_session() -> AsyncIterator[AsyncSession]:
    async with SessionLocal() as session:
        yield session


async def _backfill_user_uids() -> None:
    """为已有用户回填唯一短 UID；重复或空值重新生成。"""
    from sqlalchemy import select

    from app.core.uid import generate_uid
    from app.models import User

    async with SessionLocal() as session:
        users = (await session.execute(select(User).order_by(User.id))).scalars().all()
        used: set[str] = set()
        changed = False
        backfilled = 0
        for user in users:
            previous = user.uid
            uid = (previous or "").strip().upper()
            if uid and uid not in used:
                used.add(uid)
                if previous != uid:
                    user.uid = uid
                    changed = True
                    backfilled += 1
                continue
            new_uid = generate_uid()
            while new_uid in used:
                new_uid = generate_uid()
            user.uid = new_uid
            used.add(new_uid)
            changed = True
            backfilled += 1
        if changed:
            await session.commit()
            logger.info("已为 %d 个用户回填/修正 UID", backfilled)


async def init_db() -> None:
    """初始化 PostgreSQL：校验连接、按模型建表（幂等）。"""
    from app import models  # noqa: F401  确保模型注册到 Base.metadata

    if not settings.is_postgres:
        raise RuntimeError("本项目仅支持 PostgreSQL，已拒绝启动（不会回退到 SQLite）。")

    settings.upload_path.mkdir(parents=True, exist_ok=True)

    async with engine.begin() as conn:
        version = (await conn.execute(text("SHOW server_version"))).scalar_one()
        logger.info("PostgreSQL connected: server_version=%s", version)
        await conn.run_sync(Base.metadata.create_all)
        # 轻量迁移：为旧库补充登录与 UID 所需字段（幂等）。
        await conn.exec_driver_sql(
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS password_hash VARCHAR(200) NOT NULL DEFAULT ''"
        )
        await conn.exec_driver_sql("ALTER TABLE users ADD COLUMN IF NOT EXISTS uid VARCHAR(8)")
        for col, ddl in [
            ("school", "ALTER TABLE users ADD COLUMN IF NOT EXISTS school VARCHAR(120) NOT NULL DEFAULT ''"),
            ("college", "ALTER TABLE users ADD COLUMN IF NOT EXISTS college VARCHAR(120) NOT NULL DEFAULT ''"),
            ("class_name", "ALTER TABLE users ADD COLUMN IF NOT EXISTS class_name VARCHAR(60) NOT NULL DEFAULT ''"),
            ("student_id", "ALTER TABLE users ADD COLUMN IF NOT EXISTS student_id VARCHAR(40) NOT NULL DEFAULT ''"),
            ("bio", "ALTER TABLE users ADD COLUMN IF NOT EXISTS bio VARCHAR(500) NOT NULL DEFAULT ''"),
        ]:
            await conn.exec_driver_sql(ddl)
            _ = col
        # 队长选定的「本次提交」文件集合
        await conn.exec_driver_sql(
            "ALTER TABLE projects ADD COLUMN IF NOT EXISTS submission_file_ids JSON NOT NULL DEFAULT '[]'::json"
        )
        # 是否已设置过提交清单；旧库中非空清单视为已设置，避免回退到“自动带入旧最终稿”
        await conn.exec_driver_sql(
            "ALTER TABLE projects ADD COLUMN IF NOT EXISTS submission_selection_set BOOLEAN NOT NULL DEFAULT FALSE"
        )
        await conn.exec_driver_sql(
            "UPDATE projects SET submission_selection_set = TRUE "
            "WHERE submission_file_ids IS NOT NULL AND submission_file_ids::text NOT IN ('[]', 'null')"
        )
        # 合并「最终提交」文件类型与「本次提交」清单：
        # 1) 尚未设置过清单的项目，把旧的最终稿带入清单（主动清空过的项目保持为空）；
        # 2) 之后把旧的 submission 类型统一为阶段材料，只保留「加入本次提交」一个动作。
        await conn.exec_driver_sql(
            "UPDATE projects p SET submission_file_ids = COALESCE(("
            "SELECT json_agg(f.id ORDER BY f.created_at) FROM files f "
            "WHERE f.project_id = p.id AND f.kind = 'submission'"
            "), '[]'::json), submission_selection_set = TRUE "
            "WHERE p.submission_selection_set = FALSE AND EXISTS ("
            "SELECT 1 FROM files f WHERE f.project_id = p.id AND f.kind = 'submission')"
        )
        await conn.exec_driver_sql("UPDATE files SET kind = 'material' WHERE kind = 'submission'")
        # 任务交接：交付文件、交接说明与交接时间
        await conn.exec_driver_sql(
            "ALTER TABLE tasks ADD COLUMN IF NOT EXISTS handoff_note TEXT NOT NULL DEFAULT ''"
        )
        await conn.exec_driver_sql(
            "ALTER TABLE tasks ADD COLUMN IF NOT EXISTS handoff_file_ids JSON NOT NULL DEFAULT '[]'::json"
        )
        await conn.exec_driver_sql(
            "ALTER TABLE tasks ADD COLUMN IF NOT EXISTS handed_off_at TIMESTAMPTZ"
        )
        # 提醒：记录风险类型与等级，并把旧的共享已读状态恢复为未解决（已读改为按用户记录）
        await conn.exec_driver_sql("ALTER TABLE reminders ADD COLUMN IF NOT EXISTS code VARCHAR(30) NOT NULL DEFAULT ''")
        await conn.exec_driver_sql(
            "ALTER TABLE reminders ADD COLUMN IF NOT EXISTS severity VARCHAR(10) NOT NULL DEFAULT 'medium'"
        )
        await conn.exec_driver_sql("UPDATE reminders SET status = 'open' WHERE status = 'read'")

    await _backfill_user_uids()

    async with engine.begin() as conn:
        await conn.exec_driver_sql("CREATE UNIQUE INDEX IF NOT EXISTS ix_users_uid ON users (uid)")
        await conn.exec_driver_sql("ALTER TABLE users ALTER COLUMN uid SET NOT NULL")
        logger.info("数据库表结构已就绪（create_all + UID 迁移）")
