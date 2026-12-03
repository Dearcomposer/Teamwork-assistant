from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.uid import extract_uid, is_valid_uid
from app.models import (
    AgentRun,
    ChangeLog,
    FileAsset,
    Membership,
    Project,
    Reminder,
    ReminderRead,
    Task,
    TaskDependency,
    User,
)
from app.schemas import (
    CollaboratorOut,
    MemberOut,
    ProjectCreate,
    ProjectDetailOut,
    ProjectOut,
    ProjectUpdate,
    RunOut,
)
from app.services.common import (
    ForbiddenError,
    NotFoundError,
    ValidationError,
    compute_stats,
    file_out,
    member_out,
    reminder_out,
    task_out,
    utcnow,
)


async def list_projects(session: AsyncSession, viewer_id: int | None = None) -> list[ProjectOut]:
    """列表只返回查看者参与的项目；未传查看者时返回空列表，避免越权浏览。"""
    if viewer_id is None:
        return []
    result = await session.execute(
        select(Project)
        .join(Membership, Membership.project_id == Project.id)
        .options(selectinload(Project.members).joinedload(Membership.user))
        .where(Membership.user_id == viewer_id)
        .order_by(Project.created_at.desc())
    )
    projects = result.scalars().unique().all()
    out: list[ProjectOut] = []
    for project in projects:
        tasks = (
            await session.execute(select(Task).where(Task.project_id == project.id, Task.archived.is_(False)))
        ).scalars().all()
        file_count = (
            await session.execute(select(func.count(FileAsset.id)).where(FileAsset.project_id == project.id))
        ).scalar_one()
        out.append(
            ProjectOut(
                id=project.id,
                title=project.title,
                course=project.course,
                description=project.description,
                status=project.status,
                deadline=project.deadline,
                requirement_text=project.requirement_text,
                rubric_text=project.rubric_text,
                submission_file_ids=list(project.submission_file_ids or []),
                submission_selection_set=bool(project.submission_selection_set),
                owner_id=project.owner_id,
                created_at=project.created_at,
                members=[member_out(m) for m in project.members],
                stats=compute_stats(project, tasks, file_count),
            )
        )
    return out


async def get_project(session: AsyncSession, project_id: int) -> Project:
    result = await session.execute(
        select(Project)
        .options(selectinload(Project.members).joinedload(Membership.user))
        .where(Project.id == project_id)
    )
    project = result.scalars().unique().one_or_none()
    if not project:
        raise NotFoundError(f"项目 {project_id} 不存在")
    return project


async def create_project(
    session: AsyncSession,
    payload: ProjectCreate,
    creator_id: int | None = None,
) -> Project:
    if not payload.title.strip():
        raise ValidationError("项目标题不能为空")
    if creator_id is None:
        raise ValidationError("缺少创建者身份，无法创建项目")
    creator = await session.get(User, creator_id)
    if not creator:
        raise ValidationError("创建者不存在")

    project = Project(
        title=payload.title.strip(),
        course=payload.course,
        description=payload.description,
        deadline=payload.deadline,
        requirement_text=payload.requirement_text,
        rubric_text=payload.rubric_text,
        owner_id=creator_id,
        status="draft",
    )
    session.add(project)
    await session.flush()

    # 创建者先成为队长；其他成员只能由队长后续按 UID / 邀请链接添加。
    session.add(Membership(project_id=project.id, user_id=creator_id, role="lead"))
    session.add(
        ChangeLog(
            project_id=project.id,
            actor_type="user",
            actor_id=creator_id,
            action="project_created",
            payload={"title": project.title},
        )
    )
    await session.commit()
    await session.refresh(project, attribute_names=["members"])
    return project


async def add_member_by_uid(
    session: AsyncSession,
    project_id: int,
    raw_uid: str,
    actor_id: int,
) -> Project:
    """按 UID / 邀请链接添加成员；仅返回成员公开字段，不触碰邮箱。"""
    project = await get_project(session, project_id)
    uid = extract_uid(raw_uid)
    if not is_valid_uid(uid):
        raise ValidationError("请输入 8 位 UID 或有效的邀请链接")
    target = (await session.execute(select(User).where(User.uid == uid))).scalars().first()
    if target is None:
        raise NotFoundError("未找到该 UID 对应的用户，请核对后重试")
    if any(member.user_id == target.id for member in project.members):
        raise ValidationError("该用户已经在项目中")

    session.add(Membership(project_id=project.id, user_id=target.id, role="member"))
    session.add(
        ChangeLog(
            project_id=project.id,
            actor_type="user",
            actor_id=actor_id,
            action="member_added",
            payload={"uid": target.uid, "name": target.name},
        )
    )
    await session.commit()
    await session.refresh(project, attribute_names=["members"])
    return project


async def remove_member(
    session: AsyncSession,
    project_id: int,
    target_user_id: int,
    actor_id: int,
) -> Project:
    """移除项目成员：保留任务进度与材料，负责人清空为待认领，并给队长生成提醒。"""
    project = await get_project(session, project_id)
    if target_user_id == project.owner_id:
        raise ForbiddenError("队长不能移除自己，请先转让队长")
    membership = next((m for m in project.members if m.user_id == target_user_id), None)
    if membership is None:
        raise NotFoundError("该用户不是项目成员")
    target = membership.user

    tasks = (
        await session.execute(
            select(Task).where(
                Task.project_id == project_id,
                Task.owner_id == target_user_id,
                Task.archived.is_(False),
            )
        )
    ).scalars().all()
    task_ids = [task.id for task in tasks]
    task_titles = [task.title for task in tasks]
    for task in tasks:
        # 只清空负责人，进度、受阻标记、材料与依赖历史全部保留。
        task.owner_id = None

    await session.delete(membership)

    if task_titles:
        preview = "、".join(f"「{title}」" for title in task_titles[:5])
        if len(task_titles) > 5:
            preview += " 等"
        message = (
            f"{target.name} 已被移出项目，{len(task_titles)} 个任务变为待认领：{preview}。"
            "请在看板顶部「待认领」入口改派给其他成员。"
        )
    else:
        message = f"{target.name} 已被移出项目，名下没有需要改派的任务。"
    session.add(
        Reminder(
            project_id=project_id,
            task_id=None,
            user_id=project.owner_id,
            kind="member_removed",
            message=message,
        )
    )
    session.add(
        ChangeLog(
            project_id=project_id,
            actor_type="user",
            actor_id=actor_id,
            action="member_removed",
            payload={
                "operator_id": actor_id,
                "removed_user_id": target.id,
                "removed_uid": target.uid,
                "removed_name": target.name,
                "removed_at": utcnow().isoformat(),
                "affected_task_count": len(task_ids),
                "task_ids": task_ids,
                "task_titles": task_titles,
            },
        )
    )
    await session.commit()
    await session.refresh(project, attribute_names=["members"])
    return project


async def collaborator_candidates(
    session: AsyncSession,
    project: Project,
    viewer_id: int,
) -> list[CollaboratorOut]:
    """按历史共同项目推导“合作过的成员”，仅返回尚未加入当前项目的人。"""
    current_ids = [member.user_id for member in project.members]
    my_projects = select(Membership.project_id).where(Membership.user_id == viewer_id)
    shared = (
        select(
            Membership.user_id.label("user_id"),
            func.count(func.distinct(Membership.project_id)).label("shared_projects"),
        )
        .where(Membership.project_id.in_(my_projects), Membership.user_id != viewer_id)
        .group_by(Membership.user_id)
        .subquery()
    )
    rows = (
        await session.execute(
            select(User, shared.c.shared_projects)
            .join(shared, shared.c.user_id == User.id)
            .where(~User.id.in_(current_ids))
            .order_by(shared.c.shared_projects.desc(), User.name)
        )
    ).all()
    return [
        CollaboratorOut(
            uid=user.uid,
            name=user.name,
            avatar_color=user.avatar_color,
            shared_projects=int(count),
        )
        for user, count in rows
    ]


async def update_project(session: AsyncSession, project_id: int, payload: ProjectUpdate) -> Project:
    project = await get_project(session, project_id)
    data = payload.model_dump(exclude_unset=True)
    for key, value in data.items():
        setattr(project, key, value)
    await session.commit()
    await session.refresh(project)
    return project


async def reminder_read_map(
    session: AsyncSession,
    reminder_ids: list[int],
    viewer_id: int | None,
) -> dict[int, datetime]:
    """返回指定查看者对这些提醒的已读时间；未登录查看者视为全部未读。"""
    if not viewer_id or not reminder_ids:
        return {}
    rows = (
        await session.execute(
            select(ReminderRead).where(
                ReminderRead.reminder_id.in_(reminder_ids),
                ReminderRead.user_id == viewer_id,
            )
        )
    ).scalars().all()
    return {row.reminder_id: row.read_at for row in rows}


async def project_detail(
    session: AsyncSession,
    project_id: int,
    viewer_id: int | None = None,
) -> ProjectDetailOut:
    project = await get_project(session, project_id)
    task_rows = (
        await session.execute(
            select(Task).where(Task.project_id == project_id, Task.archived.is_(False)).order_by(Task.order_index, Task.id)
        )
    ).scalars().all()
    dep_rows = (await session.execute(select(TaskDependency))).scalars().all()
    deps_map: dict[int, list[int]] = {}
    task_ids = {t.id for t in task_rows}
    for dep in dep_rows:
        if dep.task_id in task_ids:
            deps_map.setdefault(dep.task_id, []).append(dep.depends_on_id)

    users = {
        u.id: u
        for u in (await session.execute(select(User))).scalars().all()
    }
    files = (
        await session.execute(
            select(FileAsset).where(FileAsset.project_id == project_id).order_by(FileAsset.created_at.desc())
        )
    ).scalars().all()
    # 只把风险尚未解决的提醒展示给当前查看者，并按查看者过滤掉自己已读的。
    reminder_rows = (
        await session.execute(
            select(Reminder)
            .where(Reminder.project_id == project_id, Reminder.status != "resolved")
            .order_by(Reminder.created_at.desc())
        )
    ).scalars().all()
    reads = await reminder_read_map(session, [row.id for row in reminder_rows], viewer_id)
    reminders = [
        reminder_out(row, reads.get(row.id))
        for row in reminder_rows
        if viewer_id is None or row.id not in reads
    ][:20]

    latest_run = (
        await session.execute(
            select(AgentRun)
            .where(AgentRun.project_id == project_id)
            .order_by(AgentRun.created_at.desc())
            .limit(1)
        )
    ).scalars().first()
    pending_runs = (
        await session.execute(
            select(AgentRun)
            .where(AgentRun.project_id == project_id, AgentRun.status == "waiting_confirmation")
            .order_by(AgentRun.created_at.desc())
        )
    ).scalars().all()

    out = ProjectOut(
        id=project.id,
        title=project.title,
        course=project.course,
        description=project.description,
        status=project.status,
        deadline=project.deadline,
        requirement_text=project.requirement_text,
        rubric_text=project.rubric_text,
        submission_file_ids=list(project.submission_file_ids or []),
        submission_selection_set=bool(project.submission_selection_set),
        owner_id=project.owner_id,
        created_at=project.created_at,
        members=[member_out(m) for m in project.members],
        stats=compute_stats(project, task_rows, len(files)),
    )
    detail = ProjectDetailOut(
        **out.model_dump(),
        tasks=[
            task_out(t, deps_map.get(t.id), users[t.owner_id].name if t.owner_id in users else None)
            for t in task_rows
        ],
        files=[
            file_out(f, users[f.uploader_id].name if f.uploader_id in users else None) for f in files
        ],
        reminders=reminders,
        latest_run=RunOut.model_validate(latest_run) if latest_run else None,
        pending_runs=[RunOut.model_validate(run) for run in pending_runs],
    )
    return detail


async def set_submission_files(
    session: AsyncSession,
    project_id: int,
    file_ids: list[int],
    actor_id: int,
) -> list[int]:
    """队长选定「本次提交」文件集合；仅允许本项目文件。"""
    project = await get_project(session, project_id)
    unique_ids = list(dict.fromkeys(int(item) for item in file_ids))
    if unique_ids:
        valid = {
            file_id
            for file_id in (
                await session.execute(
                    select(FileAsset.id).where(
                        FileAsset.project_id == project_id, FileAsset.id.in_(unique_ids)
                    )
                )
            ).scalars().all()
        }
        invalid = [file_id for file_id in unique_ids if file_id not in valid]
        if invalid:
            raise ValidationError(f"以下文件不属于该项目：{invalid}")
    project.submission_file_ids = unique_ids
    project.submission_selection_set = True
    session.add(
        ChangeLog(
            project_id=project.id,
            actor_type="user",
            actor_id=actor_id,
            action="submission_selected",
            payload={"file_ids": unique_ids},
        )
    )
    await session.commit()
    return unique_ids


async def project_members(session: AsyncSession, project_id: int) -> list[MemberOut]:
    project = await get_project(session, project_id)
    return [member_out(m) for m in project.members]


async def transfer_lead(
    session: AsyncSession,
    project_id: int,
    new_lead_id: int,
    actor_id: int | None = None,
) -> list[MemberOut]:
    project = await get_project(session, project_id)
    if new_lead_id not in {m.user_id for m in project.members}:
        raise ValidationError("新队长必须是项目成员")
    previous = project.owner_id
    project.owner_id = new_lead_id
    for membership in project.members:
        membership.role = "lead" if membership.user_id == new_lead_id else "member"
    session.add(
        ChangeLog(
            project_id=project.id,
            actor_type="user" if actor_id else "system",
            actor_id=actor_id,
            action="lead_transferred",
            payload={"from": previous, "to": new_lead_id},
        )
    )
    await session.commit()
    await session.refresh(project, attribute_names=["members"])
    return [member_out(m) for m in project.members]
