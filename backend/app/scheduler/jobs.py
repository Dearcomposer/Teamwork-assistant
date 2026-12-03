from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents import heuristics
from app.agents.nodes.monitoring import _load_board
from app.core.config import settings
from app.core.database import SessionLocal
from app.models import ChangeLog, Project, Reminder, SchedulerRun
from app.services import messages as message_service
from app.services import projects as project_service
from app.services.common import ensure_utc, utcnow

REMINDER_KIND = {
    "overdue": "deadline",
    "due_soon": "deadline",
    "deadline_risk": "deadline",
    "deadline_passed": "deadline",
    "low_progress": "deadline",
    "blocked": "blocked",
    "dependency_blocked": "blocked",
    "missing_material": "missing_material",
    "no_materials": "missing_material",
    "unassigned": "adjustment",
    "no_plan": "adjustment",
}


async def inspect_project(
    session: AsyncSession,
    project_id: int,
    trigger: str = "scheduled",
) -> dict:
    project = await project_service.get_project(session, project_id)
    _project, tasks, _deps, deps_map, files, members = await _load_board(session, project_id)
    findings = heuristics.inspect_health(
        project,
        tasks,
        deps_map,
        files,
        members,
        reminder_hours=settings.reminder_hours_before_due,
    )
    task_map = {t.id: t for t in tasks}

    existing = {
        (r.task_id, r.kind, r.message)
        for r in (
            await session.execute(
                select(Reminder).where(Reminder.project_id == project_id, Reminder.status == "open")
            )
        ).scalars().all()
    }

    created = 0
    for finding in findings:
        if finding.get("severity") not in {"high", "medium"}:
            continue
        task = task_map.get(finding.get("task_id")) if finding.get("task_id") else None
        kind = REMINDER_KIND.get(finding.get("type", ""), "deadline")
        message = finding.get("message", "")
        signature = (finding.get("task_id"), kind, message)
        if signature in existing:
            continue
        session.add(
            Reminder(
                project_id=project_id,
                task_id=task.id if task else None,
                user_id=(task.owner_id if task else None) or project.owner_id,
                kind=kind,
                message=message,
                due_at=task.due_date if task else project.deadline,
                status="open",
            )
        )
        existing.add(signature)
        created += 1

    high_count = sum(1 for f in findings if f.get("severity") == "high")
    summary = f"巡检发现 {len(findings)} 个问题（高风险 {high_count} 个），新增提醒 {created} 条。"
    if not findings:
        summary = "巡检完成，未发现问题。"

    session.add(
        SchedulerRun(
            project_id=project_id,
            trigger=trigger,
            summary=summary,
            findings=findings,
        )
    )
    session.add(
        ChangeLog(
            project_id=project_id,
            actor_type="system",
            action="scheduled_health_check",
            payload={"trigger": trigger, "findings": len(findings), "reminders_created": created},
        )
    )
    await session.commit()

    if trigger == "manual" and findings:
        await message_service.add_message(
            session,
            project_id=project_id,
            content=summary + " 可在「巡检」中生成调整建议。",
            sender_type="agent",
            meta={"kind": "health_check", "findings": findings, "trigger": trigger},
        )

    latest_reminders = (
        await session.execute(
            select(Reminder)
            .where(Reminder.project_id == project_id, Reminder.status == "open")
            .order_by(Reminder.created_at.desc())
            .limit(20)
        )
    ).scalars().all()

    return {
        "project_id": project_id,
        "summary": summary,
        "findings": findings,
        "reminders_created": created,
        "reminders": [
            {
                "id": r.id,
                "task_id": r.task_id,
                "user_id": r.user_id,
                "kind": r.kind,
                "message": r.message,
                "due_at": ensure_utc(r.due_at).isoformat() if r.due_at else None,
                "status": r.status,
            }
            for r in latest_reminders
        ],
        "checked_at": utcnow().isoformat(),
    }


async def run_all_checks(trigger: str = "scheduled") -> list[dict]:
    async with SessionLocal() as session:
        projects = (
            await session.execute(
                select(Project).where(
                    Project.status.in_(["active", "review", "planning"]),
                    Project.deadline.is_not(None),
                )
            )
        ).scalars().all()
        results = []
        for project in projects:
            try:
                results.append(await inspect_project(session, project.id, trigger))
            except Exception as exc:  # noqa: BLE001
                results.append({"project_id": project.id, "error": str(exc)})
        return results


async def due_reminder_count(session: AsyncSession, project_id: int) -> int:
    now = utcnow()
    rows = (
        await session.execute(
            select(Reminder).where(
                Reminder.project_id == project_id,
                Reminder.status == "open",
                Reminder.created_at >= now - timedelta(days=7),
            )
        )
    ).scalars().all()
    return len(rows)
