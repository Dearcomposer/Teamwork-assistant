from __future__ import annotations

import json
import logging
from typing import Any

from langgraph.types import interrupt
from sqlalchemy import select

from app.agents import heuristics
from app.agents.llm import llm
from app.agents.nodes.common import (
    date_text,
    due_datetime,
    members_payload,
    normalize_adjustments,
    normalize_rubric,
)
from app.agents.prompts.monitoring import MONITOR_SYSTEM, MONITOR_USER_TEMPLATE
from app.agents.state import MonitoringState
from app.core.config import settings
from app.core.database import SessionLocal
from app.models import ChangeLog, FileAsset, Project, Reminder, Task, TaskDependency
from app.services import messages as message_service
from app.services import projects as project_service
from app.services.common import ensure_utc, iso, status_from_progress, utcnow

logger = logging.getLogger(__name__)


async def _load_board(session, project_id: int):
    project = await project_service.get_project(session, project_id)
    tasks = list(
        (
            await session.execute(
                select(Task).where(Task.project_id == project_id, Task.archived.is_(False)).order_by(Task.order_index)
            )
        ).scalars().all()
    )
    task_map = {t.id: t for t in tasks}
    deps = [
        d
        for d in (await session.execute(select(TaskDependency))).scalars().all()
        if d.task_id in task_map and d.depends_on_id in task_map
    ]
    files = list(
        (await session.execute(select(FileAsset).where(FileAsset.project_id == project_id))).scalars().all()
    )
    members = members_payload(project)
    deps_map: dict[int, list[int]] = {}
    for dep in deps:
        deps_map.setdefault(dep.task_id, []).append(dep.depends_on_id)
    return project, tasks, deps, deps_map, files, members


def _task_brief(task: Task, owner_name: str | None) -> dict[str, Any]:
    return {
        "id": task.id,
        "title": task.title,
        "description": task.description,
        "status": status_from_progress(task.progress),
        "is_blocked": task.is_blocked,
        "blocked_reason": task.blocked_reason or "",
        "progress": task.progress,
        "owner_id": task.owner_id,
        "owner_name": owner_name,
        "priority": task.priority,
        "start_date": iso(task.start_date),
        "due_date": iso(task.due_date),
        "estimated_hours": task.estimated_hours,
        "deliverable": task.deliverable,
        "rubric_refs": task.rubric_refs or [],
    }


async def collect_health(state: MonitoringState) -> dict[str, Any]:
    async with SessionLocal() as session:
        project, tasks, deps, deps_map, files, members = await _load_board(session, state["project_id"])
        findings = heuristics.inspect_health(
            project,
            tasks,
            deps_map,
            files,
            members,
            reminder_hours=settings.reminder_hours_before_due,
        )
        owner_names = {m["user_id"]: m["name"] for m in members}
        deadline = ensure_utc(project.deadline)
        now = utcnow()
        snapshot = {
            "project": {
                "id": project.id,
                "title": project.title,
                "course": project.course,
                "status": project.status,
                "deadline": iso(project.deadline),
                "days_left": max((deadline - now).days, 0) if deadline else None,
            },
            "members": members,
            "tasks": [_task_brief(t, owner_names.get(t.owner_id)) for t in tasks],
            "dependencies": [{"task_id": d.task_id, "depends_on_id": d.depends_on_id} for d in deps],
            "findings": findings,
            "stats": {
                "total": len(tasks),
                "done": sum(1 for t in tasks if t.progress >= 100),
                "overdue": sum(1 for f in findings if f.get("type") == "overdue"),
                "blocked": sum(1 for t in tasks if t.is_blocked),
                "materials": len([f for f in files if f.kind in {"material", "submission"}]),
            },
        }
        return {"snapshot": snapshot, "findings": findings}


def _tasks_prompt(snapshot: dict[str, Any]) -> str:
    tasks = snapshot.get("tasks") or []
    titles = {t["id"]: t["title"] for t in tasks}
    progress_map = {t["id"]: t["progress"] for t in tasks}
    dep_map: dict[int, list[int]] = {}
    for dep in snapshot.get("dependencies") or []:
        dep_map.setdefault(dep["task_id"], []).append(dep["depends_on_id"])
    lines = []
    for task in tasks:
        prereqs = dep_map.get(task["id"]) or []
        dep_text = "、".join(
            f"#{pid} {titles.get(pid, '未知任务')}(进度={progress_map.get(pid, 0)}%)" for pid in prereqs
        ) or "无"
        blocked_text = f" | 受阻={task.get('blocked_reason') or '未填原因'}" if task.get("is_blocked") else ""
        lines.append(
            f"- id={task['id']} | {task['title']} | 负责人={task.get('owner_name') or '未分配'} | "
            f"进度={task['progress']}%（{status_from_progress(task['progress'])}）{blocked_text} | "
            f"截止={task.get('due_date') or '未设置'} | "
            f"交付物={task.get('deliverable') or '无'} | 前置依赖={dep_text}"
        )
    return "\n".join(lines) or "（暂无任务）"


async def propose_adjustments(state: MonitoringState) -> dict[str, Any]:
    snapshot = state.get("snapshot") or {}
    findings = state.get("findings") or []
    feedback = (state.get("feedback") or "").strip()
    revision = int(state.get("revision") or 0) + 1

    async with SessionLocal() as session:
        project, tasks, _deps, _deps_map, _files, members = await _load_board(session, state["project_id"])
        fallback = heuristics.suggest_adjustments(findings, tasks, members, project.deadline)

        raw = None
        if llm.available and findings:
            members_text = "\n".join(
                f"- id={m['user_id']} {m['name']}（{m['role']}，未完成任务合计 "
                f"{sum(t.estimated_hours for t in tasks if t.owner_id == m['user_id'] and t.progress < 100):.1f} 小时）"
                for m in members
            )
            raw = await llm.complete_json(
                MONITOR_SYSTEM,
                MONITOR_USER_TEMPLATE.format(
                    now=utcnow().strftime("%Y-%m-%d %H:%M"),
                    deadline=date_text(project.deadline),
                    days_left=snapshot.get("project", {}).get("days_left", "未知"),
                    tasks=_tasks_prompt(snapshot),
                    dependencies=snapshot.get("dependencies") or "无",
                    findings="\n".join(f"- [{f.get('severity')}] {f.get('message')}" for f in findings),
                    members=members_text,
                )
                + (f"\n\n用户修改意见：{feedback}" if feedback else ""),
            )

        task_ids = {t.id for t in tasks}
        member_ids = {m["user_id"] for m in members}
        llm_adjustments = normalize_adjustments(
            (raw or {}).get("adjustments"), task_ids, member_ids
        )
        result = {
            "summary": (raw or {}).get("summary") or fallback["summary"],
            "adjustments": llm_adjustments or fallback["adjustments"],
            "escalation": (raw or {}).get("escalation") or fallback["escalation"],
            "generated_by": "llm" if llm_adjustments else "rules",
        }
        if llm.available and findings and not llm_adjustments:
            logger.warning(
                "巡检 LLM 调整输出未通过校验，回退规则引擎。raw=%s",
                json.dumps(raw, ensure_ascii=False)[:1500] if raw else llm.last_error,
            )
        return {
            "adjustments": result,
            "feedback": feedback,
            "revision": revision,
        }


async def await_adjustment_confirmation(state: MonitoringState) -> dict[str, Any]:
    adjustments = state.get("adjustments") or {}
    payload = interrupt(
        {
            "type": "adjustment_confirmation",
            "run_id": state.get("run_id"),
            "project_id": state.get("project_id"),
            "findings": state.get("findings") or [],
            "adjustments": adjustments,
            "instructions": (
                "approve: 应用调整；revise: 提交修改意见重新生成；reject: 不应用。"
                "可直接修改 adjustments.adjustments 中的 new_due_date / new_owner_id / action 后 approve。"
            ),
        }
    )
    payload = payload if isinstance(payload, dict) else {}
    merged = dict(adjustments)
    if payload.get("adjustments"):
        merged["adjustments"] = payload["adjustments"]
    confirmation = {
        "decision": payload.get("decision") or "approve",
        "feedback": str(payload.get("feedback") or "")[:1000],
    }
    return {"confirmation": confirmation, "adjustments": merged, "feedback": confirmation["feedback"]}


def route_after_adjustment(state: MonitoringState) -> str:
    decision = (state.get("confirmation") or {}).get("decision")
    if decision == "approve":
        return "apply"
    if decision == "revise":
        return "revise"
    return "reject"


async def apply_adjustments(state: MonitoringState) -> dict[str, Any]:
    adjustments = (state.get("adjustments") or {}).get("adjustments") or []
    applied: list[dict[str, Any]] = []

    async with SessionLocal() as session:
        project = await project_service.get_project(session, state["project_id"])
        member_ids = {m.user_id for m in project.members}
        tasks = {
            t.id: t
            for t in (
                await session.execute(select(Task).where(Task.project_id == project.id))
            ).scalars().all()
        }

        for item in adjustments:
            task = tasks.get(item.get("task_id")) if item.get("task_id") else None
            action = item.get("action")
            note = item.get("message") or item.get("reason") or "巡检调整"
            owner_id = task.owner_id if task else None

            if task and action == "reschedule":
                task.due_date = due_datetime(item.get("new_due_date")) or task.due_date
                if item.get("new_priority"):
                    task.priority = item["new_priority"]
            elif task and action == "reassign" and item.get("new_owner_id") in member_ids:
                task.owner_id = item["new_owner_id"]
                owner_id = task.owner_id
            elif task and action == "unblock":
                task.is_blocked = False
                task.blocked_reason = ""
                task.blocked_at = None
                task.blocked_by = None
                task.priority = "high"

            session.add(
                Reminder(
                    project_id=project.id,
                    task_id=task.id if task else None,
                    user_id=owner_id or project.owner_id,
                    kind="adjustment" if action else "deadline",
                    message=note,
                    due_at=task.due_date if task else project.deadline,
                )
            )
            applied.append(
                {
                    "task_id": task.id if task else None,
                    "task_title": task.title if task else "整体",
                    "action": action,
                    "message": note,
                    "new_due_date": iso(task.due_date) if task else None,
                    "new_owner_id": task.owner_id if task else None,
                }
            )

        if applied:
            project.status = "active"
            session.add(
                ChangeLog(
                    project_id=project.id,
                    actor_type="agent",
                    action="adjustments_applied",
                    payload={"run_id": state.get("run_id"), "applied": applied},
                )
            )
            await message_service.add_message(
                session,
                project_id=project.id,
                content=f"巡检调整已确认并生效，共 {len(applied)} 项。组员可在看板查看新的截止时间与负责人。",
                sender_type="agent",
                meta={"kind": "adjustments_applied", "run_id": state.get("run_id"), "applied": applied},
            )
        await session.commit()

        result = {
            "applied": len(applied),
            "items": applied,
            "summary": (state.get("adjustments") or {}).get("summary", ""),
            "escalation": (state.get("adjustments") or {}).get("escalation", ""),
        }
        return {"result": result}


async def finalize_adjustment_rejected(state: MonitoringState) -> dict[str, Any]:
    async with SessionLocal() as session:
        await message_service.add_message(
            session,
            project_id=state["project_id"],
            content="本次巡检调整建议未应用，看板保持不变。",
            sender_type="agent",
            meta={"kind": "adjustments_rejected", "run_id": state.get("run_id")},
        )
        await session.commit()
    return {"result": {"applied": 0, "rejected": True}}
