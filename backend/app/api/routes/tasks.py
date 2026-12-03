from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import current_user
from app.core.database import get_session
from app.models import User
from app.schemas import (
    BlockRequest,
    HandoffAckRequest,
    MyNextStepsOut,
    ProgressCreate,
    ProgressOut,
    TaskBatchResult,
    TaskBatchSave,
    TaskCreate,
    TaskHandoffOut,
    TaskOut,
    TaskUpdate,
)
from app.services import projects as project_service
from app.services import tasks as task_service
from app.services.access import ensure_lead, ensure_member

router = APIRouter(tags=["tasks"])


@router.get("/projects/{project_id}/tasks", response_model=list[TaskOut])
async def list_tasks(
    project_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
):
    project = await project_service.get_project(session, project_id)
    ensure_member(project, user.id, "查看看板")
    return await task_service.list_tasks(session, project_id)


@router.get("/my/next-steps", response_model=MyNextStepsOut)
async def my_next_steps(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
):
    return await task_service.my_next_steps(session, user.id)


@router.post("/projects/{project_id}/tasks", response_model=TaskOut, status_code=201)
async def create_task(
    project_id: int,
    payload: TaskCreate,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
):
    project = await project_service.get_project(session, project_id)
    ensure_lead(project, user.id, "新增任务")
    return await task_service.create_task(session, project, payload, actor_id=user.id)


@router.put("/projects/{project_id}/tasks/batch", response_model=TaskBatchResult)
async def save_tasks_batch(
    project_id: int,
    payload: TaskBatchSave,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
):
    project = await project_service.get_project(session, project_id)
    ensure_lead(project, user.id, "批量编排任务")
    return await task_service.save_tasks_batch(session, project, payload, actor_id=user.id)


@router.delete("/tasks/{task_id}", status_code=204)
async def delete_task(
    task_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
):
    task = await task_service.get_task(session, task_id)
    project = await project_service.get_project(session, task.project_id)
    ensure_lead(project, user.id, "删除任务")
    await task_service.delete_task(session, task, actor_id=user.id)
    return None


@router.patch("/tasks/{task_id}", response_model=TaskOut)
async def update_task(
    task_id: int,
    payload: TaskUpdate,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
):
    task = await task_service.get_task(session, task_id)
    project = await project_service.get_project(session, task.project_id)
    ensure_member(project, user.id, "更新任务")
    return await task_service.update_task(session, task_id, payload, actor=user, project=project)


@router.post("/tasks/{task_id}/block", response_model=TaskOut)
async def block_task(
    task_id: int,
    payload: BlockRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
):
    return await task_service.set_blocked(session, task_id, payload.reason, actor=user)


@router.post("/tasks/{task_id}/unblock", response_model=TaskOut)
async def unblock_task(
    task_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
):
    return await task_service.unblock_task(session, task_id, actor=user)


@router.post("/tasks/{task_id}/progress", response_model=ProgressOut, status_code=201)
async def create_progress(
    task_id: int,
    payload: ProgressCreate,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
):
    return await task_service.add_progress(session, task_id, payload, actor=user)


@router.get("/tasks/{task_id}/progress", response_model=list[ProgressOut])
async def progress_history(
    task_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
):
    task = await task_service.get_task(session, task_id)
    project = await project_service.get_project(session, task.project_id)
    ensure_member(project, user.id, "查看进度记录")
    return await task_service.task_progress_history(session, task_id)


@router.get("/tasks/{task_id}/handoff", response_model=TaskHandoffOut)
async def task_handoff(
    task_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
):
    return await task_service.task_handoff_detail(session, task_id, actor=user)


@router.post("/tasks/{task_id}/handoff/ack", response_model=TaskHandoffOut)
async def ack_task_handoff(
    task_id: int,
    payload: HandoffAckRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
):
    return await task_service.ack_task_handoff(session, task_id, payload, actor=user)


@router.get("/projects/{project_id}/changelog")
async def project_changelog(
    project_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
):
    project = await project_service.get_project(session, project_id)
    ensure_member(project, user.id, "查看变更记录")
    return await task_service.project_changelog(session, project_id)
