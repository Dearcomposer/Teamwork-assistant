from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.orchestrator import orchestrator
from app.api.deps import current_user
from app.core.database import get_session
from app.models import User
from app.schemas import ResumeRequest, RunOut
from app.services import projects as project_service
from app.services.access import ensure_lead, ensure_member

router = APIRouter(tags=["agent"])


async def _require_lead(session: AsyncSession, project_id: int, user: User, action: str):
    project = await project_service.get_project(session, project_id)
    ensure_lead(project, user.id, action)


@router.post("/projects/{project_id}/agent/plan", response_model=RunOut, status_code=201)
async def start_planning(
    project_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
):
    await _require_lead(session, project_id, user, "生成分工方案")
    run = await orchestrator.start(session, project_id=project_id, graph_name="planning", user_id=user.id)
    return RunOut.model_validate(run)


@router.post("/projects/{project_id}/agent/monitor", response_model=RunOut, status_code=201)
async def start_monitoring(
    project_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
):
    await _require_lead(session, project_id, user, "发起巡检")
    run = await orchestrator.start(session, project_id=project_id, graph_name="monitoring", user_id=user.id)
    return RunOut.model_validate(run)


@router.post("/projects/{project_id}/agent/review", response_model=RunOut, status_code=201)
async def start_review(
    project_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
):
    await _require_lead(session, project_id, user, "发起评审")
    run = await orchestrator.start(session, project_id=project_id, graph_name="review", user_id=user.id)
    return RunOut.model_validate(run)


@router.get("/projects/{project_id}/agent/runs", response_model=list[RunOut])
async def list_runs(
    project_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
    graph: str | None = None,
):
    project = await project_service.get_project(session, project_id)
    ensure_member(project, user.id, "查看 Agent 运行记录")
    runs = await orchestrator.list_runs(session, project_id)
    if graph:
        runs = [r for r in runs if r.graph == graph]
    return [RunOut.model_validate(r) for r in runs]


@router.get("/projects/{project_id}/agent/runs/latest", response_model=RunOut | None)
async def latest_run(
    project_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
    graph: str | None = None,
):
    project = await project_service.get_project(session, project_id)
    ensure_member(project, user.id, "查看 Agent 运行记录")
    run = await orchestrator.latest_run(session, project_id, graph)
    return RunOut.model_validate(run) if run else None


@router.get("/agent/runs/{run_id}", response_model=RunOut)
async def get_run(
    run_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
):
    run = await orchestrator.get_run(session, run_id)
    project = await project_service.get_project(session, run.project_id)
    ensure_member(project, user.id, "查看 Agent 运行记录")
    return RunOut.model_validate(run)


@router.post("/agent/runs/{run_id}/resume", response_model=RunOut)
async def resume_run(
    run_id: int,
    payload: ResumeRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
):
    run = await orchestrator.get_run(session, run_id)
    await _require_lead(session, run.project_id, user, "确认或搁置 Agent 方案")
    run = await orchestrator.resume(session, run_id=run_id, payload=payload.model_dump(exclude_none=True))
    return RunOut.model_validate(run)
