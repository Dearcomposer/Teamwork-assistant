from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.agents import heuristics
from app.agents.llm import llm
from app.agents.nodes.monitoring import _load_board
from app.agents.prompts.chat import CHAT_SYSTEM, CHAT_USER_TEMPLATE
from app.core.config import settings
from app.services import messages as message_service
from app.services.common import ensure_utc, utcnow
from app.schemas import MessageOut
from app.services.projects import get_project


async def respond(
    session: AsyncSession,
    project_id: int,
    user_id: int | None,
    user_name: str,
    message: str,
) -> MessageOut:
    project, tasks, _deps, deps_map, files, members = await _load_board(session, project_id)
    findings = heuristics.inspect_health(
        project,
        tasks,
        deps_map,
        files,
        members,
        reminder_hours=settings.reminder_hours_before_due,
    )
    deadline = ensure_utc(project.deadline)
    days_left = max((deadline - utcnow()).days, 0) if deadline else None
    owner_names = {m["user_id"]: m["name"] for m in members}

    reply = None
    generated_by = "rules"
    if llm.available:
        task_summary = "\n".join(
            f"- {t.title} | 进度 {t.progress}%"
            + (f" | 受阻：{t.blocked_reason or '未填原因'}" if t.is_blocked else "")
            + f" | {owner_names.get(t.owner_id, '未分配')} | {t.due_date or '无截止'}"
            for t in tasks
        ) or "（暂无任务）"
        reply = await llm.complete_text(
            CHAT_SYSTEM,
            CHAT_USER_TEMPLATE.format(
                user_name=user_name,
                title=project.title,
                course=project.course or "未填写",
                status=project.status,
                deadline=deadline.strftime("%Y-%m-%d %H:%M") if deadline else "未设置",
                days_left=days_left if days_left is not None else "未知",
                members="、".join(m["name"] for m in members) or "暂无",
                task_summary=task_summary,
                findings="\n".join(f"- {f.get('message')}" for f in findings[:5]) or "无",
                message=message,
            ),
        )
        if reply:
            generated_by = "llm"

    reply = reply or heuristics.chat_reply(project, tasks, findings, user_name, message)
    return await message_service.add_message(
        session,
        project_id=project_id,
        content=reply,
        sender_type="agent",
        meta={"kind": "chat_reply", "user_id": user_id, "generated_by": generated_by},
    )
