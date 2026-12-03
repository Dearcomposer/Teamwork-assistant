from __future__ import annotations

from math import ceil

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    ChangeLog,
    FileAsset,
    Membership,
    ProgressUpdate,
    Project,
    Task,
    TaskBatch,
    TaskDependency,
    TaskHandoffAck,
    User,
)
from app.schemas import (
    HandoffAckRequest,
    HandoffFileOut,
    MyNextStepsOut,
    NextStepItem,
    ProgressCreate,
    ProgressOut,
    TaskBatchResult,
    TaskBatchSave,
    TaskCreate,
    TaskHandoffOut,
    TaskOut,
    TaskUpdate,
    UpstreamHandoffOut,
    WaitingTaskOut,
)
from app.services import dependencies as dependency_service
from app.services.access import ensure_member, is_lead, member_ids
from app.services.common import (
    ForbiddenError,
    NotFoundError,
    ValidationError,
    ensure_utc,
    jsonable,
    task_out,
    utcnow,
)
from app.services.projects import get_project

# 只能由任务负责人本人修改的字段（状态由进度推导，不再单独存储）
PROGRESS_FIELDS = {"progress"}
# 只能由任务负责人填写的交接字段
HANDOFF_FIELDS = {"handoff_note", "handoff_file_ids"}
# 只能由项目队长修改的字段
LEAD_FIELDS = {
    "title",
    "description",
    "owner_id",
    "priority",
    "due_date",
    "deliverable",
    "estimated_hours",
    "rubric_refs",
    "depends_on",
}


async def _task_context(session: AsyncSession, project_id: int):
    tasks = (
        await session.execute(
            select(Task).where(Task.project_id == project_id, Task.archived.is_(False)).order_by(Task.order_index, Task.id)
        )
    ).scalars().all()
    task_ids = {t.id for t in tasks}
    deps = (await session.execute(select(TaskDependency))).scalars().all()
    deps_map: dict[int, list[int]] = {}
    for dep in deps:
        if dep.task_id in task_ids:
            deps_map.setdefault(dep.task_id, []).append(dep.depends_on_id)
    users = {u.id: u for u in (await session.execute(select(User))).scalars().all()}
    return tasks, deps_map, users


async def list_tasks(session: AsyncSession, project_id: int) -> list[TaskOut]:
    tasks, deps_map, users = await _task_context(session, project_id)
    return [
        task_out(t, deps_map.get(t.id), users[t.owner_id].name if t.owner_id in users else None)
        for t in tasks
    ]


async def get_task(session: AsyncSession, task_id: int) -> Task:
    task = await session.get(Task, task_id)
    if not task:
        raise NotFoundError(f"任务 {task_id} 不存在")
    return task


def _check_task_permission(project: Project, task: Task, actor: User, keys: set[str]) -> None:
    """字段级校验：进度只归负责人，分工与排期只归队长。"""
    # 队长例外：允许退回进度（是否允许提高在 update_task 里单独校验）
    if keys & PROGRESS_FIELDS and task.owner_id != actor.id and not is_lead(project, actor.id):
        raise ForbiddenError("只有任务负责人可以更新进度")
    if keys & HANDOFF_FIELDS and task.owner_id != actor.id:
        raise ForbiddenError("只有任务负责人可以填写交接说明与交付文件")
    if keys & LEAD_FIELDS and not is_lead(project, actor.id):
        raise ForbiddenError("只有项目队长可以调整任务分工与排期")


async def _replace_dependencies(
    session: AsyncSession,
    project_id: int,
    task_id: int,
    depends_on: list[int],
) -> None:
    if task_id in depends_on:
        raise ValidationError("任务不能依赖自己")
    if depends_on:
        valid = {
            t.id
            for t in (
                await session.execute(
                    select(Task).where(Task.project_id == project_id, Task.archived.is_(False))
                )
            ).scalars().all()
        }
        invalid = [item for item in depends_on if item not in valid]
        if invalid:
            raise ValidationError(f"依赖任务不存在：{invalid}")
    existing = (
        await session.execute(select(TaskDependency).where(TaskDependency.task_id == task_id))
    ).scalars().all()
    for dep in existing:
        await session.delete(dep)
    await session.flush()
    for depends_id in dict.fromkeys(depends_on):
        session.add(TaskDependency(task_id=task_id, depends_on_id=depends_id))
    await session.flush()
    # 与手动批量保存、Agent 发布共用同一项目级校验
    await dependency_service.validate_project_dependencies(session, project_id)


async def create_task(
    session: AsyncSession,
    project: Project,
    payload: TaskCreate,
    actor_id: int | None = None,
) -> TaskOut:
    title = payload.title.strip()
    if not title:
        raise ValidationError("任务标题不能为空")
    if payload.owner_id is not None and payload.owner_id not in member_ids(project):
        raise ValidationError("负责人必须是项目成员")
    max_order = (
        await session.execute(
            select(Task.order_index).where(Task.project_id == project.id).order_by(Task.order_index.desc()).limit(1)
        )
    ).scalar_one_or_none()
    task = Task(
        project_id=project.id,
        title=title,
        description=payload.description,
        owner_id=payload.owner_id,
        priority=payload.priority,
        progress=0,
        is_blocked=False,
        due_date=payload.due_date,
        estimated_hours=payload.estimated_hours,
        deliverable=payload.deliverable,
        rubric_refs=payload.rubric_refs,
        order_index=(max_order or 0) + 1,
    )
    session.add(task)
    await session.flush()
    await _replace_dependencies(session, project.id, task.id, payload.depends_on)
    session.add(
        ChangeLog(
            project_id=project.id,
            actor_type="user" if actor_id else "system",
            actor_id=actor_id,
            action="task_created",
            payload={"task_id": task.id, "title": task.title, "owner_id": task.owner_id},
        )
    )
    await session.commit()
    await session.refresh(task)
    users = {u.id: u for u in (await session.execute(select(User))).scalars().all()}
    deps = (
        await session.execute(select(TaskDependency).where(TaskDependency.task_id == task.id))
    ).scalars().all()
    return task_out(task, [d.depends_on_id for d in deps], users[task.owner_id].name if task.owner_id in users else None)


async def delete_task(session: AsyncSession, task: Task, actor_id: int | None = None) -> None:
    task.archived = True
    deps = (
        await session.execute(
            select(TaskDependency).where(
                (TaskDependency.task_id == task.id) | (TaskDependency.depends_on_id == task.id)
            )
        )
    ).scalars().all()
    for dep in deps:
        await session.delete(dep)
    session.add(
        ChangeLog(
            project_id=task.project_id,
            actor_type="user" if actor_id else "system",
            actor_id=actor_id,
            action="task_archived",
            payload={"task_id": task.id, "title": task.title},
        )
    )
    await session.commit()


async def update_task(
    session: AsyncSession,
    task_id: int,
    payload: TaskUpdate,
    actor: User | None = None,
    project: Project | None = None,
) -> TaskOut:
    task = await get_task(session, task_id)
    if project is None:
        project = await get_project_or_404(session, task.project_id)
    data = payload.model_dump(exclude_unset=True)
    depends_on = data.pop("depends_on", None)
    progress_note = (data.pop("progress_note", None) or "").strip()
    if actor is None:
        raise ForbiddenError("缺少操作人身份，无法修改任务")
    keys = set(data.keys()) | ({"depends_on"} if depends_on is not None else set())
    _check_task_permission(project, task, actor, keys)
    if "owner_id" in data and data["owner_id"] is not None and data["owner_id"] not in member_ids(project):
        raise ValidationError("负责人必须是项目成员")
    if "handoff_note" in data:
        data["handoff_note"] = (data["handoff_note"] or "").strip()[:500]
    if "handoff_file_ids" in data:
        data["handoff_file_ids"] = await _validate_handoff_files(
            session, project.id, data["handoff_file_ids"] or []
        )
    if "progress" in data and task.owner_id != actor.id:
        # 队长只能把进度退回，用来处理“负责人标了 100% 但实际未完成”的情况
        if data["progress"] >= task.progress:
            raise ForbiddenError("队长不能替负责人提高进度，只能退回进度")
        if not progress_note:
            raise ValidationError("退回进度必须填写说明")
    old_progress = task.progress
    changes: dict[str, tuple] = {}

    for key, value in data.items():
        old = getattr(task, key)
        if old != value:
            changes[key] = (old, value)
            setattr(task, key, value)

    if depends_on is not None:
        await _replace_dependencies(session, project.id, task.id, depends_on)

    if keys & HANDOFF_FIELDS:
        # 交接内容清空时同步清掉交接时间，避免下游误以为仍有交付。
        has_handoff = bool((task.handoff_note or "").strip()) or bool(task.handoff_file_ids)
        task.handed_off_at = utcnow() if has_handoff else None
        if any(key in changes for key in HANDOFF_FIELDS):
            # 上游重新交付（或撤回）后，下游之前“已接收/需要补充”的反馈已失效，
            # 清掉旧反馈让下游重新确认，否则会一直停留在“需要补充”且无法接收。
            await session.execute(
                delete(TaskHandoffAck).where(TaskHandoffAck.upstream_task_id == task.id)
            )

    if changes or task.progress != old_progress:
        session.add(
            ChangeLog(
                project_id=task.project_id,
                actor_type="user",
                actor_id=actor.id,
                action="task_updated",
                payload={"task_id": task.id, "changes": jsonable({k: list(v) for k, v in changes.items()})},
            )
        )
    if task.progress != old_progress:
        session.add(
            ProgressUpdate(
                task_id=task.id,
                user_id=actor.id,
                progress=task.progress,
                note=progress_note or "进度更新",
            )
        )
    await session.commit()
    await session.refresh(task)
    users = {u.id: u for u in (await session.execute(select(User))).scalars().all()}
    deps = (
        await session.execute(select(TaskDependency).where(TaskDependency.task_id == task.id))
    ).scalars().all()
    return task_out(task, [d.depends_on_id for d in deps], users[task.owner_id].name if task.owner_id in users else None)


async def _validate_handoff_files(
    session: AsyncSession, project_id: int, file_ids: list[int]
) -> list[int]:
    """交付文件必须属于本项目，返回去重后的 ID 列表。"""
    unique_ids = list(dict.fromkeys(int(item) for item in file_ids))
    if not unique_ids:
        return []
    valid = set(
        (
            await session.execute(
                select(FileAsset.id).where(
                    FileAsset.project_id == project_id, FileAsset.id.in_(unique_ids)
                )
            )
        ).scalars().all()
    )
    invalid = [file_id for file_id in unique_ids if file_id not in valid]
    if invalid:
        raise ValidationError(f"交付文件不属于该项目：{invalid}")
    return unique_ids


def _handoff_file_out(file: FileAsset) -> HandoffFileOut:
    return HandoffFileOut(
        id=file.id,
        filename=file.filename,
        kind=file.kind,
        created_at=file.created_at,
        download_url=f"/api/files/{file.id}/download",
    )


async def task_handoff_detail(
    session: AsyncSession,
    task_id: int,
    actor: User,
) -> TaskHandoffOut:
    """返回任务的上游交付、下游等待者与自己的交接说明。"""
    task = await get_task(session, task_id)
    project = await get_project_or_404(session, task.project_id)
    ensure_member(project, actor.id, "查看任务交接")

    deps = (
        await session.execute(select(TaskDependency).where(TaskDependency.task_id == task.id))
    ).scalars().all()
    upstream_ids = [dep.depends_on_id for dep in deps]
    downstream = (
        await session.execute(
            select(TaskDependency).where(TaskDependency.depends_on_id == task.id)
        )
    ).scalars().all()
    downstream_ids = [dep.task_id for dep in downstream]

    related_ids = set(upstream_ids) | set(downstream_ids) | {task.id}
    tasks = {
        item.id: item
        for item in (
            await session.execute(select(Task).where(Task.id.in_(related_ids)))
        ).scalars().all()
    }
    users = {u.id: u for u in (await session.execute(select(User))).scalars().all()}
    ack_rows = (
        await session.execute(select(TaskHandoffAck).where(TaskHandoffAck.task_id.in_(related_ids)))
    ).scalars().all()
    ack_map = {(row.task_id, row.upstream_task_id): row for row in ack_rows}
    files = {
        file.id: file
        for file in (
            await session.execute(select(FileAsset).where(FileAsset.project_id == task.project_id))
        ).scalars().all()
    }

    upstream_out: list[UpstreamHandoffOut] = []
    for upstream_id in upstream_ids:
        upstream = tasks.get(upstream_id)
        if upstream is None:
            continue
        delivered = [
            _handoff_file_out(files[file_id])
            for file_id in (upstream.handoff_file_ids or [])
            if int(file_id) in files
        ]
        ack = ack_map.get((task.id, upstream_id))
        has_handoff = (
            upstream.handed_off_at is not None
            or bool((upstream.handoff_note or "").strip())
            or bool(delivered)
        )
        status = ack.status if ack else ("delivered" if has_handoff else "waiting")
        upstream_out.append(
            UpstreamHandoffOut(
                upstream_task_id=upstream.id,
                upstream_task_title=upstream.title,
                owner_name=users[upstream.owner_id].name if upstream.owner_id in users else None,
                note=upstream.handoff_note or "",
                handed_off_at=upstream.handed_off_at,
                files=delivered,
                status=status,
                ack_note=ack.note if ack else "",
                ack_at=ack.updated_at if ack else None,
            )
        )

    waiting_out = [
        WaitingTaskOut(
            task_id=downstream_task.id,
            task_title=downstream_task.title,
            owner_name=(
                users[downstream_task.owner_id].name
                if downstream_task.owner_id in users
                else None
            ),
            ack_status=(
                ack_map[(downstream_task.id, task.id)].status
                if (downstream_task.id, task.id) in ack_map
                else None
            ),
        )
        for downstream_task in (tasks.get(task_id) for task_id in downstream_ids)
        if downstream_task is not None
    ]

    return TaskHandoffOut(
        task_id=task.id,
        handoff_note=task.handoff_note or "",
        handoff_file_ids=[int(item) for item in (task.handoff_file_ids or [])],
        handed_off_at=task.handed_off_at,
        upstream=upstream_out,
        waiting=waiting_out,
    )


async def ack_task_handoff(
    session: AsyncSession,
    task_id: int,
    payload: HandoffAckRequest,
    actor: User,
) -> TaskHandoffOut:
    """接手者反馈上游交付：已接收 / 需要补充。"""
    task = await get_task(session, task_id)
    project = await get_project_or_404(session, task.project_id)
    ensure_member(project, actor.id, "反馈任务交接")
    dependency = (
        await session.execute(
            select(TaskDependency).where(
                TaskDependency.task_id == task.id,
                TaskDependency.depends_on_id == payload.upstream_task_id,
            )
        )
    ).scalars().first()
    if dependency is None:
        raise ValidationError("该任务不依赖所选的上游任务")
    if task.owner_id != actor.id and not is_lead(project, actor.id):
        raise ForbiddenError("只有任务负责人或队长可以反馈交接")

    note = payload.note.strip()[:500]
    ack = (
        await session.execute(
            select(TaskHandoffAck).where(
                TaskHandoffAck.task_id == task.id,
                TaskHandoffAck.upstream_task_id == payload.upstream_task_id,
            )
        )
    ).scalars().first()
    if ack is None:
        ack = TaskHandoffAck(task_id=task.id, upstream_task_id=payload.upstream_task_id)
        session.add(ack)
    ack.status = payload.status
    ack.note = note
    ack.actor_id = actor.id
    session.add(
        ChangeLog(
            project_id=task.project_id,
            actor_type="user",
            actor_id=actor.id,
            action="handoff_acknowledged",
            payload={
                "task_id": task.id,
                "upstream_task_id": payload.upstream_task_id,
                "status": payload.status,
                "note": note,
            },
        )
    )
    await session.commit()
    return await task_handoff_detail(session, task.id, actor)


async def my_next_steps(session: AsyncSession, viewer_id: int) -> MyNextStepsOut:
    """聚合当前用户的三类下一步：即将到期、上游已交付、需自己补充。"""
    project_ids = list(
        (
            await session.execute(
                select(Membership.project_id).where(Membership.user_id == viewer_id)
            )
        ).scalars().all()
    )
    if not project_ids:
        return MyNextStepsOut()

    projects = {
        project.id: project
        for project in (
            await session.execute(select(Project).where(Project.id.in_(project_ids)))
        ).scalars().all()
    }
    tasks = list(
        (
            await session.execute(
                select(Task).where(
                    Task.project_id.in_(project_ids), Task.archived.is_(False)
                )
            )
        ).scalars().all()
    )
    task_map = {task.id: task for task in tasks}
    task_ids = set(task_map)
    deps = (
        (
            await session.execute(
                select(TaskDependency).where(TaskDependency.task_id.in_(task_ids))
            )
        ).scalars().all()
        if task_ids
        else []
    )
    deps_map: dict[int, list[int]] = {}
    for dep in deps:
        deps_map.setdefault(dep.task_id, []).append(dep.depends_on_id)
    acks = (
        (
            await session.execute(
                select(TaskHandoffAck).where(TaskHandoffAck.task_id.in_(task_ids))
            )
        ).scalars().all()
        if task_ids
        else []
    )
    ack_map = {(row.task_id, row.upstream_task_id): row for row in acks}

    def project_title(project_id: int) -> str:
        project = projects.get(project_id)
        return project.title if project else f"项目 #{project_id}"

    now = utcnow()
    due_soon: list[NextStepItem] = []
    ready_to_start: list[NextStepItem] = []
    needs_more: list[NextStepItem] = []

    for task in tasks:
        if task.owner_id != viewer_id or task.progress >= 100:
            continue
        due = ensure_utc(task.due_date)
        if due is not None:
            seconds = (due - now).total_seconds()
            if seconds <= 3 * 86400:
                if seconds < 0:
                    message = f"已逾期 {max(1, ceil(-seconds / 86400))} 天"
                else:
                    message = f"剩 {max(1, ceil(seconds / 86400))} 天到期"
                due_soon.append(
                    NextStepItem(
                        kind="due_soon",
                        project_id=task.project_id,
                        project_title=project_title(task.project_id),
                        task_id=task.id,
                        task_title=task.title,
                        due_date=due,
                        message=message,
                    )
                )
        for upstream_id in deps_map.get(task.id, []):
            upstream = task_map.get(upstream_id)
            if upstream is None or upstream.handed_off_at is None:
                continue
            if (task.id, upstream_id) in ack_map:
                continue
            ready_to_start.append(
                NextStepItem(
                    kind="ready_to_start",
                    project_id=task.project_id,
                    project_title=project_title(task.project_id),
                    task_id=task.id,
                    task_title=task.title,
                    message=f"上游「{upstream.title}」已交付，可以开始",
                    upstream_task_id=upstream.id,
                    upstream_task_title=upstream.title,
                )
            )

    for (consumer_id, upstream_id), ack in ack_map.items():
        if ack.status != "needs_more":
            continue
        upstream = task_map.get(upstream_id)
        if upstream is None or upstream.owner_id != viewer_id:
            continue
        consumer = task_map.get(consumer_id)
        message = f"「{consumer.title if consumer else '下游任务'}」需要你补充交付材料"
        if ack.note:
            message += f"：{ack.note}"
        needs_more.append(
            NextStepItem(
                kind="needs_more",
                project_id=upstream.project_id,
                project_title=project_title(upstream.project_id),
                task_id=upstream.id,
                task_title=upstream.title,
                message=message,
                upstream_task_id=consumer_id,
                upstream_task_title=consumer.title if consumer else None,
            )
        )

    due_soon.sort(key=lambda item: item.due_date or now)
    return MyNextStepsOut(
        due_soon=due_soon[:8],
        ready_to_start=ready_to_start[:8],
        needs_more=needs_more[:8],
    )


async def add_progress(
    session: AsyncSession,
    task_id: int,
    payload: ProgressCreate,
    actor: User,
) -> ProgressOut:
    task = await get_task(session, task_id)
    project = await get_project(session, task.project_id)
    ensure_member(project, actor.id, "填写进度")
    if task.owner_id != actor.id:
        raise ForbiddenError("只有任务负责人可以填写进度，队长不能代填")
    payload.user_id = actor.id
    task.progress = payload.progress
    record = ProgressUpdate(
        task_id=task.id,
        user_id=payload.user_id,
        progress=payload.progress,
        note=payload.note,
    )
    session.add(record)
    session.add(
        ChangeLog(
            project_id=task.project_id,
            actor_type="user" if payload.user_id else "system",
            actor_id=payload.user_id,
            action="progress_updated",
            payload={"task_id": task.id, "progress": payload.progress, "note": payload.note},
        )
    )
    await session.commit()
    await session.refresh(record)
    return ProgressOut.model_validate(record)


async def _task_out_full(session: AsyncSession, task: Task) -> TaskOut:
    users = {u.id: u for u in (await session.execute(select(User))).scalars().all()}
    deps = (
        await session.execute(select(TaskDependency).where(TaskDependency.task_id == task.id))
    ).scalars().all()
    owner_name = users[task.owner_id].name if task.owner_id in users else None
    blocker_name = users[task.blocked_by].name if task.blocked_by in users else None
    return task_out(task, [d.depends_on_id for d in deps], owner_name, blocker_name)


async def set_blocked(
    session: AsyncSession,
    task_id: int,
    reason: str,
    actor: User,
) -> TaskOut:
    """标记受阻：与进度无关，负责人可标自己的任务，队长可标任意任务。"""
    task = await get_task(session, task_id)
    project = await get_project(session, task.project_id)
    ensure_member(project, actor.id, "标记受阻")
    if not is_lead(project, actor.id) and task.owner_id != actor.id:
        raise ForbiddenError("只能给自己负责的任务标记受阻")
    clean = reason.strip()
    if not clean:
        raise ValidationError("请填写受阻原因")
    task.is_blocked = True
    task.blocked_reason = clean[:500]
    task.blocked_at = utcnow()
    task.blocked_by = actor.id
    session.add(
        ChangeLog(
            project_id=task.project_id,
            actor_type="user",
            actor_id=actor.id,
            action="task_blocked",
            payload={"task_id": task.id, "reason": task.blocked_reason},
        )
    )
    await session.commit()
    await session.refresh(task)
    return await _task_out_full(session, task)


async def unblock_task(
    session: AsyncSession,
    task_id: int,
    actor: User,
) -> TaskOut:
    task = await get_task(session, task_id)
    project = await get_project(session, task.project_id)
    ensure_member(project, actor.id, "解除受阻")
    if not is_lead(project, actor.id) and task.owner_id != actor.id:
        raise ForbiddenError("只能解除自己负责任务的受阻状态")
    previous = task.blocked_reason
    task.is_blocked = False
    task.blocked_reason = ""
    task.blocked_at = None
    task.blocked_by = None
    session.add(
        ChangeLog(
            project_id=task.project_id,
            actor_type="user",
            actor_id=actor.id,
            action="task_unblocked",
            payload={"task_id": task.id, "previous_reason": previous},
        )
    )
    await session.commit()
    await session.refresh(task)
    return await _task_out_full(session, task)


async def task_progress_history(session: AsyncSession, task_id: int) -> list[ProgressOut]:
    rows = (
        await session.execute(
            select(ProgressUpdate)
            .where(ProgressUpdate.task_id == task_id)
            .order_by(ProgressUpdate.created_at.desc())
        )
    ).scalars().all()
    return [ProgressOut.model_validate(r) for r in rows]


async def project_changelog(session: AsyncSession, project_id: int, limit: int = 100):
    rows = (
        await session.execute(
            select(ChangeLog)
            .where(ChangeLog.project_id == project_id)
            .order_by(ChangeLog.created_at.desc())
            .limit(limit)
        )
    ).scalars().all()
    return [
        {
            "id": r.id,
            "actor_type": r.actor_type,
            "actor_id": r.actor_id,
            "action": r.action,
            "payload": r.payload,
            "created_at": r.created_at,
        }
        for r in rows
    ]


async def overdue_tasks(session: AsyncSession, project_id: int) -> list[Task]:
    now = utcnow()
    rows = (
        await session.execute(
            select(Task).where(
                Task.project_id == project_id,
                Task.archived.is_(False),
                Task.progress < 100,
                Task.due_date.is_not(None),
                Task.due_date < now,
            )
        )
    ).scalars().all()
    return list(rows)


async def project_tasks(session: AsyncSession, project_id: int) -> list[Task]:
    return list(
        (
            await session.execute(
                select(Task).where(Task.project_id == project_id, Task.archived.is_(False)).order_by(Task.order_index)
            )
        ).scalars().all()
    )


async def _batch_replay(
    session: AsyncSession, project_id: int, batch_id: str
) -> TaskBatchResult | None:
    existing = (
        await session.execute(
            select(TaskBatch).where(TaskBatch.project_id == project_id, TaskBatch.batch_id == batch_id)
        )
    ).scalars().first()
    if existing is None:
        return None
    return TaskBatchResult(batch_id=batch_id, replayed=True, tasks=await list_tasks(session, project_id))


async def save_tasks_batch(
    session: AsyncSession,
    project: Project,
    payload: TaskBatchSave,
    actor_id: int,
) -> TaskBatchResult:
    """手动编排的批量保存：整批校验 + 写入同一事务，同一 batch_id 重试幂等。"""
    project_id = project.id
    batch_id = payload.batch_id.strip()
    if not batch_id:
        raise ValidationError("缺少批次标识")
    if len(batch_id) > 80:
        raise ValidationError("批次标识过长")

    replay = await _batch_replay(session, project_id, batch_id)
    if replay is not None:
        return replay

    items = payload.tasks
    keys = [item.client_key.strip() for item in items]
    if any(not key for key in keys):
        raise ValidationError("任务缺少客户端标识")
    if len(set(keys)) != len(keys):
        raise ValidationError("批次中存在重复的任务标识")

    allowed_owners = member_ids(project)
    for item in items:
        if not item.title.strip():
            raise ValidationError("任务标题不能为空")
        if item.owner_id is not None and item.owner_id not in allowed_owners:
            raise ValidationError("负责人必须是项目成员")

    existing_tasks = list(
        (
            await session.execute(
                select(Task).where(Task.project_id == project_id, Task.archived.is_(False))
            )
        ).scalars().all()
    )
    existing_by_id = {task.id: task for task in existing_tasks}
    used_ids: set[int] = set()
    for item in items:
        if item.id is None:
            continue
        if item.id not in existing_by_id:
            raise ValidationError(f"任务 {item.id} 不存在或已归档")
        if item.id in used_ids:
            raise ValidationError("同一任务在批次中重复出现")
        used_ids.add(item.id)

    deleted_ids = list(dict.fromkeys(payload.deleted_task_ids))
    for task_id in deleted_ids:
        if task_id not in existing_by_id:
            raise ValidationError(f"删除的任务 {task_id} 不存在或已归档")
        if task_id in used_ids:
            raise ValidationError("同一任务不能既更新又删除")

    key_set = set(keys)
    for item in items:
        for dep_key in item.depends_on_keys:
            if dep_key == item.client_key:
                raise ValidationError(f"任务不能依赖自己：「{item.title.strip()}」")
            if dep_key not in key_set:
                raise ValidationError(f"任务「{item.title.strip()}」依赖的任务不在本次保存中：{dep_key}")

    key_to_task: dict[str, Task] = {}
    created_ids: list[int] = []
    updated_ids: list[int] = []
    for index, item in enumerate(items):
        if item.id is not None:
            task = existing_by_id[item.id]
            # 保留进度、受阻状态、附件历史，以及编辑器未提交的扩展字段
            task.title = item.title.strip()[:200]
            task.owner_id = item.owner_id
            task.priority = item.priority
            task.due_date = item.due_date
            task.deliverable = (item.deliverable or "")[:255]
            task.order_index = index
            if item.description is not None:
                task.description = item.description[:2000]
            if item.start_date is not None:
                task.start_date = item.start_date
            if item.estimated_hours is not None:
                task.estimated_hours = item.estimated_hours
            if item.rubric_refs is not None:
                task.rubric_refs = [str(ref) for ref in item.rubric_refs][:6]
            updated_ids.append(task.id)
        else:
            task = Task(
                project_id=project_id,
                title=item.title.strip()[:200],
                description=(item.description or "")[:2000],
                owner_id=item.owner_id,
                priority=item.priority,
                start_date=item.start_date,
                due_date=item.due_date,
                estimated_hours=item.estimated_hours if item.estimated_hours is not None else 4,
                deliverable=(item.deliverable or "")[:255],
                rubric_refs=[str(ref) for ref in (item.rubric_refs or [])][:6],
                order_index=index,
                progress=0,
                is_blocked=False,
            )
            session.add(task)
            await session.flush()
            created_ids.append(task.id)
        key_to_task[item.client_key] = task

    for task_id in deleted_ids:
        existing_by_id[task_id].archived = True
    if deleted_ids:
        await session.execute(
            delete(TaskDependency).where(
                (TaskDependency.task_id.in_(deleted_ids))
                | (TaskDependency.depends_on_id.in_(deleted_ids))
            )
        )

    touched_ids = [task.id for task in key_to_task.values()]
    if touched_ids:
        await session.execute(delete(TaskDependency).where(TaskDependency.task_id.in_(touched_ids)))
        await session.flush()
    for item in items:
        task = key_to_task[item.client_key]
        for dep_key in dict.fromkeys(item.depends_on_keys):
            session.add(
                TaskDependency(task_id=task.id, depends_on_id=key_to_task[dep_key].id)
            )
    await session.flush()
    await dependency_service.validate_project_dependencies(session, project_id)

    project.updated_at = utcnow()
    result_payload = {
        "batch_id": batch_id,
        "created_task_ids": created_ids,
        "updated_task_ids": updated_ids,
        "archived_task_ids": deleted_ids,
        "task_ids": [task.id for task in key_to_task.values()],
    }
    session.add(
        ChangeLog(
            project_id=project_id,
            actor_type="user",
            actor_id=actor_id,
            action="tasks_batch_saved",
            payload=result_payload,
        )
    )
    session.add(TaskBatch(project_id=project_id, batch_id=batch_id, result=result_payload))
    try:
        await session.commit()
    except IntegrityError:
        # 同一批次并发提交时由唯一约束兜底：后到者整体回滚并返回先到者的结果
        await session.rollback()
        replay = await _batch_replay(session, project_id, batch_id)
        if replay is not None:
            return replay
        raise ValidationError("同一批次正在保存，请稍后重试")

    return TaskBatchResult(
        batch_id=batch_id,
        replayed=False,
        tasks=await list_tasks(session, project_id),
    )


async def get_project_or_404(session: AsyncSession, project_id: int) -> Project:
    project = await session.get(Project, project_id)
    if not project:
        raise NotFoundError(f"项目 {project_id} 不存在")
    return project
