from __future__ import annotations

import time
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.checkpointer import checkpointer_manager
from app.agents.llm import llm
from app.api.deps import current_user
from app.core.config import settings
from app.core.database import get_session
from app.models import Reminder, ReminderRead, SchedulerRun, User
from app.schemas import ReminderOut
from app.scheduler.jobs import inspect_project
from app.scheduler.worker import scheduler_status
from app.services.access import ensure_member
from app.services.common import NotFoundError, reminder_out
from app.services.projects import get_project, reminder_read_map

router = APIRouter(tags=["system"])


class ReminderUpdate(BaseModel):
    status: Literal["open", "read", "resolved"]


@router.get("/health")
async def health():
    return {"status": "ok", "app": settings.app_name}


@router.get("/system/info")
async def system_info(_user: Annotated[User, Depends(current_user)]):
    return {
        "app": settings.app_name,
        "llm_enabled": llm.available,
        "llm_model": settings.llm_model if llm.available else None,
        "llm_base_url": settings.llm_base_url if llm.available else None,
        "llm_last_error": llm.last_error,
        "llm_last_success_at": llm.last_success_at,
        "llm_last_latency_ms": llm.last_latency_ms,
        "checkpointer": checkpointer_manager.backend,
        "database": "postgresql",
        "scheduler": scheduler_status(),
        "reminder_hours_before_due": settings.reminder_hours_before_due,
    }


@router.get("/system/llm-check")
async def llm_check(_user: Annotated[User, Depends(current_user)]):
    """真实调用一次模型，确认 key、模型名与 JSON 输出是否可用（需登录）。"""
    if not llm.available:
        return {
            "enabled": False,
            "ok": False,
            "error": "未配置 LLM key（支持 LLM_API_KEY / DEEPSEEK_API_KEY / OPENAI_API_KEY）",
        }
    started = time.monotonic()
    data = await llm.complete_json(
        "你是一个测试助手，只输出 JSON，不要解释。",
        '请输出 JSON：{"ok": true, "message": "pong"}',
    )
    return {
        "enabled": True,
        "model": settings.llm_model,
        "base_url": settings.llm_base_url,
        "ok": bool(data and data.get("ok") is True),
        "response": data,
        "error": llm.last_error,
        "latency_ms": round((time.monotonic() - started) * 1000),
    }


@router.post("/projects/{project_id}/scheduler/check")
async def run_project_check(
    project_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
):
    project = await get_project(session, project_id)
    ensure_member(project, user.id, "执行项目巡检")
    return await inspect_project(session, project_id, trigger="manual")


@router.get("/projects/{project_id}/scheduler/runs")
async def scheduler_runs(
    project_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
    limit: int = 20,
):
    rows = (
        await session.execute(
            select(SchedulerRun)
            .where(SchedulerRun.project_id == project_id)
            .order_by(SchedulerRun.created_at.desc())
            .limit(limit)
        )
    ).scalars().all()
    return [
        {
            "id": r.id,
            "trigger": r.trigger,
            "summary": r.summary,
            "findings": r.findings,
            "created_at": r.created_at,
        }
        for r in rows
    ]


@router.get("/projects/{project_id}/reminders", response_model=list[ReminderOut])
async def list_reminders(
    project_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
    status: str | None = None,
):
    project = await get_project(session, project_id)
    ensure_member(project, user.id, "查看提醒")
    stmt = select(Reminder).where(Reminder.project_id == project_id)
    if status in {"open", "resolved"}:
        stmt = stmt.where(Reminder.status == status)
    stmt = stmt.order_by(Reminder.created_at.desc())
    rows = list((await session.execute(stmt)).scalars().all())
    reads = await reminder_read_map(session, [row.id for row in rows], user.id)
    if status == "read":
        rows = [row for row in rows if row.id in reads]
    elif status == "unread":
        rows = [row for row in rows if row.id not in reads]
    return [reminder_out(row, reads.get(row.id)) for row in rows]


@router.patch("/reminders/{reminder_id}", response_model=ReminderOut)
async def update_reminder(
    reminder_id: int,
    payload: ReminderUpdate,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
):
    reminder = await session.get(Reminder, reminder_id)
    if not reminder:
        raise NotFoundError(f"提醒 {reminder_id} 不存在")
    project = await get_project(session, reminder.project_id)
    ensure_member(project, user.id, "处理提醒")

    if payload.status == "read":
        # 已读只记录到当前用户，不影响其他成员，也不改变风险是否解决。
        record = (
            await session.execute(
                select(ReminderRead).where(
                    ReminderRead.reminder_id == reminder.id,
                    ReminderRead.user_id == user.id,
                )
            )
        ).scalars().first()
        if record is None:
            record = ReminderRead(reminder_id=reminder.id, user_id=user.id)
            session.add(record)
            await session.commit()
            await session.refresh(record)
        return reminder_out(reminder, record.read_at)

    reminder.status = payload.status
    if payload.status == "open":
        # 重新打开时清除所有人的已读，确保风险再次被看到。
        await session.execute(delete(ReminderRead).where(ReminderRead.reminder_id == reminder.id))
    await session.commit()
    await session.refresh(reminder)
    return reminder_out(reminder)
