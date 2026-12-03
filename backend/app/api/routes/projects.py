from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import current_user
from app.core.database import get_session
from app.models import User
from app.schemas import (
    AddMemberRequest,
    CollaboratorOut,
    MemberOut,
    ProjectCreate,
    ProjectDetailOut,
    ProjectOut,
    ProjectUpdate,
    SubmissionSelection,
    TransferLeadRequest,
)
from app.services import projects as project_service
from app.services.access import ensure_lead, ensure_member

router = APIRouter(prefix="/projects", tags=["projects"])


@router.get("", response_model=list[ProjectOut])
async def list_projects(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
):
    return await project_service.list_projects(session, viewer_id=user.id)


@router.post("", response_model=ProjectDetailOut, status_code=201)
async def create_project(
    payload: ProjectCreate,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
):
    project = await project_service.create_project(session, payload, creator_id=user.id)
    return await project_service.project_detail(session, project.id, viewer_id=user.id)


@router.get("/{project_id}", response_model=ProjectDetailOut)
async def get_project_detail(
    project_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
):
    project = await project_service.get_project(session, project_id)
    ensure_member(project, user.id, "查看该项目")
    return await project_service.project_detail(session, project_id, viewer_id=user.id)


@router.patch("/{project_id}", response_model=ProjectOut)
async def update_project(
    project_id: int,
    payload: ProjectUpdate,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
):
    project = await project_service.get_project(session, project_id)
    ensure_lead(project, user.id, "修改项目设置")
    await project_service.update_project(session, project_id, payload)
    detail = await project_service.project_detail(session, project_id, viewer_id=user.id)
    return ProjectOut(**detail.model_dump(exclude={"tasks", "files", "reminders", "latest_run", "pending_runs"}))


@router.get("/{project_id}/members", response_model=list[MemberOut])
async def list_members(
    project_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
):
    project = await project_service.get_project(session, project_id)
    ensure_member(project, user.id, "查看项目成员")
    return await project_service.project_members(session, project_id)


@router.post("/{project_id}/members", response_model=list[MemberOut], status_code=201)
async def add_member(
    project_id: int,
    payload: AddMemberRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
):
    project = await project_service.get_project(session, project_id)
    ensure_lead(project, user.id, "添加项目成员")
    await project_service.add_member_by_uid(session, project_id, payload.uid, actor_id=user.id)
    return await project_service.project_members(session, project_id)


@router.delete("/{project_id}/members/{user_id}", response_model=list[MemberOut])
async def remove_member(
    project_id: int,
    user_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
):
    project = await project_service.get_project(session, project_id)
    ensure_lead(project, user.id, "移除项目成员")
    await project_service.remove_member(session, project_id, user_id, actor_id=user.id)
    return await project_service.project_members(session, project_id)


@router.get("/{project_id}/collaborator-candidates", response_model=list[CollaboratorOut])
async def collaborator_candidates(
    project_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
):
    project = await project_service.get_project(session, project_id)
    ensure_member(project, user.id, "查看合作过的成员")
    return await project_service.collaborator_candidates(session, project, viewer_id=user.id)


@router.put("/{project_id}/submission", response_model=SubmissionSelection)
async def set_submission(
    project_id: int,
    payload: SubmissionSelection,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
):
    project = await project_service.get_project(session, project_id)
    ensure_lead(project, user.id, "设置本次提交文件")
    file_ids = await project_service.set_submission_files(session, project_id, payload.file_ids, actor_id=user.id)
    return SubmissionSelection(file_ids=file_ids)


@router.post("/{project_id}/transfer-lead", response_model=list[MemberOut])
async def transfer_lead(
    project_id: int,
    payload: TransferLeadRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
):
    project = await project_service.get_project(session, project_id)
    ensure_lead(project, user.id, "转让队长")
    return await project_service.transfer_lead(session, project_id, payload.user_id, actor_id=user.id)
