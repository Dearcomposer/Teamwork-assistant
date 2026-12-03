from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Message, User
from app.schemas import MessageOut


async def list_messages(session: AsyncSession, project_id: int, limit: int = 100) -> list[MessageOut]:
    rows = (
        await session.execute(
            select(Message)
            .where(Message.project_id == project_id)
            .order_by(Message.created_at.desc())
            .limit(limit)
        )
    ).scalars().all()
    users = {u.id: u for u in (await session.execute(select(User))).scalars().all()}
    out: list[MessageOut] = []
    for row in reversed(rows):
        item = MessageOut.model_validate(row)
        if row.sender_id and row.sender_id in users:
            item.sender_name = users[row.sender_id].name
        elif row.sender_type == "agent":
            item.sender_name = "小组作业助手"
        else:
            item.sender_name = "系统"
        out.append(item)
    return out


async def add_message(
    session: AsyncSession,
    *,
    project_id: int,
    content: str,
    sender_type: str = "user",
    sender_id: int | None = None,
    meta: dict | None = None,
) -> MessageOut:
    message = Message(
        project_id=project_id,
        sender_type=sender_type,
        sender_id=sender_id,
        content=content,
        meta=meta or {},
    )
    session.add(message)
    await session.commit()
    await session.refresh(message)
    return MessageOut.model_validate(message)
