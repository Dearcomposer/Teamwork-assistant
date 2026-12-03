from __future__ import annotations

import json
import logging
import re
from typing import Any

from langgraph.types import interrupt
from sqlalchemy import delete, select

from app.agents import heuristics
from app.agents.llm import llm
from app.agents.nodes.common import (
    date_text,
    due_datetime,
    members_payload,
    members_prompt,
    merge_plan_edits,
    normalize_rubric,
    spec_prompt,
)
from app.agents.prompts.planning import (
    EXTRACT_SYSTEM,
    EXTRACT_USER_TEMPLATE,
    PLAN_SYSTEM,
    PLAN_USER_TEMPLATE,
)
from app.agents.state import PlanningState
from app.core.database import SessionLocal
from app.models import ChangeLog, Task, TaskDependency
from app.services import dependencies as dependency_service
from app.services import files as file_service
from app.services import messages as message_service
from app.services import projects as project_service
from app.services.common import ensure_utc, utcnow

logger = logging.getLogger(__name__)


def _normalize_title(value: Any) -> str:
    """标题归一化，仅用于重新发布时匹配延续任务。"""
    return re.sub(r"[\s\-—_、，。,:：;；/\\()（）\[\]【】「」\"'“”‘’]+", "", str(value or "").lower())


def _content_key(value: Any) -> str:
    """去掉“完成/部分/准备”等通用词，只保留任务内容，降低改写导致的失配。"""
    text = _normalize_title(value)
    for word in ("完成", "部分", "任务", "准备", "整理", "制作", "撰写", "阶段", "工作"):
        text = text.replace(word, "")
    return text


def attach_existing_task_ids(plan: dict[str, Any], old_tasks: list[Task]) -> dict[str, Any]:
    """把方案中的任务关联到看板已有任务，保证延续任务沿用原 ID。

    优先使用模型显式返回的 task_id；其次用归一化标题精确匹配。
    匹配不到的任务视为新增，未被引用的旧任务视为移除。
    """
    by_id = {task.id: task for task in old_tasks}
    used: set[int] = set()
    for item in plan.get("tasks") or []:
        if not isinstance(item, dict):
            continue
        candidate = item.get("task_id")
        try:
            candidate = int(candidate) if candidate is not None else None
        except (TypeError, ValueError):
            candidate = None
        if candidate in by_id and candidate not in used:
            item["task_id"] = candidate
            used.add(candidate)
            continue
        item.pop("task_id", None)
        normalized = _normalize_title(item.get("title"))
        if not normalized:
            continue
        matched = next(
            (task for task in old_tasks if task.id not in used and _normalize_title(task.title) == normalized),
            None,
        )
        if matched is None:
            # 兼容模型小幅改写标题：比较去掉通用词后的任务内容。
            content = _content_key(item.get("title"))
            if len(content) >= 4:
                matched = next(
                    (
                        task
                        for task in old_tasks
                        if task.id not in used
                        and len(_content_key(task.title)) >= 4
                        and (
                            _content_key(task.title) == content
                            or content in _content_key(task.title)
                            or _content_key(task.title) in content
                        )
                    ),
                    None,
                )
        if matched:
            item["task_id"] = matched.id
            used.add(matched.id)
    return plan


def _diff_fields(task: Task, item: dict[str, Any]) -> list[dict[str, str]]:
    changes: list[dict[str, str]] = []
    if str(item.get("title") or "").strip() != (task.title or "").strip():
        changes.append({"field": "标题", "from": task.title or "", "to": str(item.get("title") or "")})
    new_owner = item.get("owner_id")
    if new_owner != task.owner_id:
        changes.append(
            {"field": "负责人", "from": "待认领" if not task.owner_id else f"用户 {task.owner_id}",
             "to": str(item.get("owner_name") or "待认领")}
        )
    new_due = str(item.get("due_date") or "")[:10]
    old_due = task.due_date.date().isoformat() if task.due_date else ""
    if new_due != old_due:
        changes.append({"field": "截止日期", "from": old_due or "未设置", "to": new_due or "未设置"})
    if item.get("priority") and item["priority"] != task.priority:
        changes.append({"field": "优先级", "from": task.priority, "to": str(item["priority"])})
    if str(item.get("deliverable") or "").strip() != (task.deliverable or "").strip():
        changes.append(
            {"field": "交付物", "from": task.deliverable or "", "to": str(item.get("deliverable") or "")}
        )
    return changes


def build_plan_diff(old_tasks: list[Task], plan: dict[str, Any]) -> dict[str, Any]:
    """生成发布前的看板差异：新增 / 修改 / 移除。"""
    by_id = {task.id: task for task in old_tasks}
    used: set[int] = set()
    added: list[dict[str, Any]] = []
    modified: list[dict[str, Any]] = []
    for item in plan.get("tasks") or []:
        if not isinstance(item, dict):
            continue
        try:
            task_id = int(item.get("task_id")) if item.get("task_id") is not None else None
        except (TypeError, ValueError):
            task_id = None
        task = by_id.get(task_id) if task_id else None
        if task and task.id not in used:
            used.add(task.id)
            changes = _diff_fields(task, item)
            if changes:
                modified.append(
                    {
                        "task_id": task.id,
                        "title": str(item.get("title") or task.title),
                        "progress": task.progress,
                        "changes": changes,
                    }
                )
        else:
            added.append(
                {
                    "title": str(item.get("title") or "未命名任务"),
                    "owner_name": str(item.get("owner_name") or "待认领"),
                    "due_date": str(item.get("due_date") or "")[:10],
                }
            )
    removed = [
        {"task_id": task.id, "title": task.title, "progress": task.progress}
        for task in old_tasks
        if task.id not in used
    ]
    return {
        "added": added,
        "modified": modified,
        "removed": removed,
        "kept_count": len(used) - len(modified),
        "has_changes": bool(added or modified or removed),
    }


async def extract_requirements(state: PlanningState) -> dict[str, Any]:
    async with SessionLocal() as session:
        project = await project_service.get_project(session, state["project_id"])
        members = members_payload(project)
        corpus = await file_service.requirement_corpus(session, project.id)
        requirement_text = "\n\n".join(part for part in [project.requirement_text, corpus] if part)[:20_000]
        rubric_text = project.rubric_text or ""
        rubric_items = heuristics.parse_rubric(rubric_text)

        spec: dict[str, Any] = {
            "summary": f"{project.title}：小组协作完成并提交课程作业",
            "deliverables": heuristics.extract_deliverables(requirement_text),
            "rubric_items": rubric_items,
            "constraints": heuristics.extract_constraints(requirement_text),
            "key_requirements": heuristics.extract_requirements(requirement_text)[:8],
            "risks": [],
            "source": {"rubric": "项目评分标准" if rubric_text.strip() else "默认评分模板"},
        }

        if llm.available and (requirement_text.strip() or rubric_text.strip()):
            raw = await llm.complete_json(
                EXTRACT_SYSTEM,
                EXTRACT_USER_TEMPLATE.format(
                    course=project.course or "未填写",
                    title=project.title,
                    deadline=date_text(project.deadline),
                    requirement_text=requirement_text or "（未提供文本，仅有附件）",
                    rubric_text=rubric_text or "（未提供评分标准）",
                ),
            )
            if raw:
                if not rubric_text.strip():
                    spec["rubric_items"] = normalize_rubric(raw.get("rubric_items")) or rubric_items
                deliverables = [str(x) for x in (raw.get("deliverables") or []) if str(x).strip()]
                if deliverables:
                    spec["deliverables"] = deliverables[:8]
                constraints = [str(x) for x in (raw.get("constraints") or []) if str(x).strip()]
                if constraints:
                    spec["constraints"] = constraints[:8]
                keys = [str(x) for x in (raw.get("key_requirements") or []) if str(x).strip()]
                if keys:
                    spec["key_requirements"] = keys[:10]
                risks = [str(x) for x in (raw.get("risks") or []) if str(x).strip()]
                if risks:
                    spec["risks"] = risks[:6]
                if raw.get("summary"):
                    spec["summary"] = str(raw["summary"])[:300]
                spec["source"]["extracted_by"] = "llm"
            else:
                spec["source"]["extracted_by"] = "rules"
        else:
            spec["source"]["extracted_by"] = "rules"

        return {"spec": spec, "members": members}


async def generate_plan(state: PlanningState) -> dict[str, Any]:
    spec = state.get("spec") or {}
    members = state.get("members") or []
    feedback = (state.get("feedback") or "").strip()
    revision = int(state.get("revision") or 0) + 1

    async with SessionLocal() as session:
        project = await project_service.get_project(session, state["project_id"])
        deadline = ensure_utc(project.deadline)
        now = utcnow()
        days_left = max((deadline - now).days, 0) if deadline else None
        owner_names = {m.user_id: m.user.name for m in project.members}
        old_tasks = list(
            (
                await session.execute(
                    select(Task)
                    .where(Task.project_id == project.id, Task.archived.is_(False))
                    .order_by(Task.order_index, Task.id)
                )
            ).scalars().all()
        )
        existing_prompt = (
            "\n".join(
                f"- task_id={task.id} | {task.title} | 负责人={owner_names.get(task.owner_id, '待认领')} | "
                f"截止={date_text(task.due_date)} | 当前进度={task.progress}% | 交付物={task.deliverable or '无'}"
                for task in old_tasks
            )
            or "（看板暂无任务，本次为首次发布）"
        )

        raw = None
        if llm.available:
            raw = await llm.complete_json(
                PLAN_SYSTEM,
                PLAN_USER_TEMPLATE.format(
                    now=now.strftime("%Y-%m-%d"),
                    deadline=date_text(deadline),
                    days_left=days_left if days_left is not None else "未设置",
                    spec=spec_prompt(spec),
                    members=members_prompt(members),
                    existing_tasks=existing_prompt,
                    feedback=feedback or "无（第一版方案）",
                ),
            )
            if raw is None:
                logger.warning("规划 LLM 调用失败，回退规则引擎: %s", llm.last_error)

    if raw:
        plan = heuristics.normalize_llm_plan(raw, members, deadline, spec, now, feedback, revision)
    else:
        plan = heuristics.build_plan(spec, members, deadline, now, feedback, revision)

    # 把方案任务关联到看板已有任务：延续任务保留原 ID / 进度 / 附件。
    attach_existing_task_ids(plan, old_tasks)

    if llm.available and plan.get("generated_by") != "llm":
        logger.warning(
            "LLM 规划输出未通过校验，回退规则引擎。raw=%s",
            json.dumps(raw, ensure_ascii=False)[:1500] if raw else None,
        )

    plan["feedback"] = feedback
    plan["project_id"] = state["project_id"]
    plan["extraction_by"] = (spec.get("source") or {}).get("extracted_by", "rules")
    return {"plan": plan, "revision": revision, "feedback": feedback}


async def await_confirmation(state: PlanningState) -> dict[str, Any]:
    plan = state.get("plan") or {}
    async with SessionLocal() as session:
        old_tasks = list(
            (
                await session.execute(
                    select(Task)
                    .where(Task.project_id == state["project_id"], Task.archived.is_(False))
                    .order_by(Task.order_index, Task.id)
                )
            ).scalars().all()
        )
    diff = build_plan_diff(old_tasks, plan)
    payload = interrupt(
        {
            "type": "plan_confirmation",
            "run_id": state.get("run_id"),
            "project_id": state.get("project_id"),
            "title": "分工与排期方案待确认",
            "plan": plan,
            "diff": diff,
            "instructions": (
                "approve: 确认并写入看板（延续任务保留原 ID、进度与附件，仅归档被移除的任务）；"
                "revise: 提交修改意见后重新生成；reject: 放弃本方案。"
                "也可以直接修改 plan.tasks 中的 owner_id / due_date / title 后 approve。"
            ),
        }
    )
    payload = payload if isinstance(payload, dict) else {}
    updated_plan = merge_plan_edits(dict(plan), payload.get("plan"))
    confirmation = {
        "decision": payload.get("decision") or "approve",
        "feedback": str(payload.get("feedback") or "")[:1000],
    }
    return {
        "confirmation": confirmation,
        "feedback": confirmation["feedback"],
        "plan": updated_plan,
    }


def route_after_confirmation(state: PlanningState) -> str:
    decision = (state.get("confirmation") or {}).get("decision")
    if decision == "approve":
        return "persist"
    if decision == "revise":
        return "revise"
    return "reject"


async def persist_plan(state: PlanningState) -> dict[str, Any]:
    plan = state.get("plan") or {}
    tasks = plan.get("tasks") or []
    if not tasks:
        return {"result": {"published": False, "error": "方案为空，未写入看板"}}

    async with SessionLocal() as session:
        project = await project_service.get_project(session, state["project_id"])
        member_ids = {m.user_id for m in project.members}
        now = utcnow()

        old_tasks = list(
            (
                await session.execute(
                    select(Task)
                    .where(Task.project_id == project.id, Task.archived.is_(False))
                    .order_by(Task.order_index, Task.id)
                )
            ).scalars().all()
        )
        old_by_id = {task.id: task for task in old_tasks}

        key_to_task: dict[str, Task] = {}
        created: list[Task] = []
        kept: list[Task] = []
        kept_ids: set[int] = set()
        for index, item in enumerate(tasks):
            if not isinstance(item, dict):
                continue
            owner_id = item.get("owner_id") if item.get("owner_id") in member_ids else None
            priority = item.get("priority") if item.get("priority") in {"high", "medium", "low"} else "medium"
            values = {
                "title": str(item.get("title") or f"任务 {index + 1}")[:200],
                "description": str(item.get("description") or "")[:2000],
                "owner_id": owner_id,
                "priority": priority,
                "start_date": due_datetime(item.get("start_date")),
                "due_date": due_datetime(item.get("due_date")),
                "estimated_hours": float(item.get("estimated_hours") or 3),
                "deliverable": str(item.get("deliverable") or "")[:255],
                "rubric_refs": [str(x) for x in (item.get("rubric_refs") or [])][:6],
                "order_index": index,
                "source_run_id": state.get("run_id"),
            }

            try:
                existing_id = int(item.get("task_id")) if item.get("task_id") is not None else None
            except (TypeError, ValueError):
                existing_id = None
            existing = old_by_id.get(existing_id) if existing_id else None

            if existing is not None and existing.id not in kept_ids:
                # 延续任务：原地更新排期与分工，保留进度、受阻状态与历史附件。
                for field, value in values.items():
                    setattr(existing, field, value)
                key_to_task[str(item.get("key") or f"t{index + 1}")] = existing
                kept.append(existing)
                kept_ids.add(existing.id)
            else:
                task = Task(project_id=project.id, progress=0, is_blocked=False, **values)
                session.add(task)
                await session.flush()
                key_to_task[str(item.get("key") or f"t{index + 1}")] = task
                created.append(task)

        # 只有本方案中缺席的旧任务才归档；不清理进度、受阻原因与附件历史。
        removed = [task for task in old_tasks if task.id not in kept_ids]
        removed_ids = [task.id for task in removed]
        if removed_ids:
            await session.execute(
                delete(TaskDependency).where(
                    (TaskDependency.task_id.in_(removed_ids)) | (TaskDependency.depends_on_id.in_(removed_ids))
                )
            )
            for task in removed:
                task.archived = True

        # 重建当前方案内任务的依赖，避免残留指向已归档任务的依赖。
        current_ids = [task.id for task in key_to_task.values()]
        if current_ids:
            await session.execute(delete(TaskDependency).where(TaskDependency.task_id.in_(current_ids)))
            await session.flush()
        for item in tasks:
            if not isinstance(item, dict):
                continue
            task = key_to_task.get(str(item.get("key") or ""))
            if not task:
                continue
            for dep_key in item.get("depends_on_keys") or []:
                dep_task = key_to_task.get(str(dep_key))
                if dep_task and dep_task.id != task.id:
                    session.add(TaskDependency(task_id=task.id, depends_on_id=dep_task.id))

        await session.flush()
        # 与手动编排共用同一项目级依赖校验，循环时给出完整链路
        await dependency_service.validate_project_dependencies(session, project.id)

        project.status = "active"
        project.updated_at = now

        summary = plan.get("summary") or "分工方案已确认"
        all_tasks = kept + created
        last_due = max((t.due_date for t in all_tasks if t.due_date), default=None)
        diff_counts = {
            "added": len(created),
            "kept": len(kept),
            "archived": len(removed),
        }
        session.add(
            ChangeLog(
                project_id=project.id,
                actor_type="agent",
                action="plan_published",
                payload={
                    "run_id": state.get("run_id"),
                    "task_count": len(all_tasks),
                    "summary": summary,
                    "task_ids": [t.id for t in all_tasks],
                    "created_task_ids": [t.id for t in created],
                    "kept_task_ids": [t.id for t in kept],
                    "archived_task_ids": removed_ids,
                },
            )
        )
        await message_service.add_message(
            session,
            project_id=project.id,
            content=(
                f"分工方案已确认并写入看板：新增 {len(created)} 个、延续 {len(kept)} 个"
                + (f"、归档 {len(removed)} 个" if removed else "")
                + f"任务，最后交付节点 {date_text(last_due)}。"
                "延续任务保留原有进度与附件，请各成员继续更新进度并及时上传材料。"
            ),
            sender_type="agent",
            meta={
                "kind": "plan_published",
                "run_id": state.get("run_id"),
                "task_count": len(all_tasks),
                "diff": diff_counts,
                "checkpoints": plan.get("checkpoints") or [],
                "summary": summary,
            },
        )
        await session.commit()

        result = {
            "published": True,
            "task_count": len(all_tasks),
            "task_ids": [t.id for t in all_tasks],
            "created_task_ids": [t.id for t in created],
            "kept_task_ids": [t.id for t in kept],
            "archived_task_ids": removed_ids,
            "diff": diff_counts,
            "summary": summary,
            "checkpoints": plan.get("checkpoints") or [],
            "risks": plan.get("risks") or [],
        }
        return {"result": result}


async def finalize_rejected(state: PlanningState) -> dict[str, Any]:
    confirmation = state.get("confirmation") or {}
    async with SessionLocal() as session:
        await message_service.add_message(
            session,
            project_id=state["project_id"],
            content="分工方案未通过确认"
            + (f"，反馈：{confirmation.get('feedback')}" if confirmation.get("feedback") else "。")
            + " 可修改要求后重新生成。",
            sender_type="agent",
            meta={"kind": "plan_rejected", "run_id": state.get("run_id")},
        )
        session.add(
            ChangeLog(
                project_id=state["project_id"],
                actor_type="agent",
                action="plan_rejected",
                payload={"run_id": state.get("run_id"), "feedback": confirmation.get("feedback", "")},
            )
        )
        await session.commit()
    return {"result": {"published": False, "rejected": True, "feedback": confirmation.get("feedback", "")}}
