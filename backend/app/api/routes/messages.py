from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents import chat as chat_agent
from app.api.deps import current_user
from app.core.database import get_session
from app.models import User
from app.schemas import MessageCreate, MessageOut
from app.services import messages as message_service
from app.services import projects as project_service
from app.services.access import ensure_member

router = APIRouter(tags=["messages"])


@router.get("/projects/{project_id}/messages", response_model=list[MessageOut])
async def list_messages(
    project_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
    limit: int = 100,
):
    project = await project_service.get_project(session, project_id)
    ensure_member(project, user.id, "查看项目聊天")
    return await message_service.list_messages(session, project_id, limit)


@router.post("/projects/{project_id}/messages", response_model=list[MessageOut], status_code=201)
async def send_message(
    project_id: int,
    payload: MessageCreate,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
):
    project = await project_service.get_project(session, project_id)
    ensure_member(project, user.id, "在项目里发言")
    content = payload.content.strip()
    user_message = await message_service.add_message(
        session,
        project_id=project_id,
        content=content,
        sender_type="user",
        sender_id=user.id,
        meta={"kind": "chat"},
    )
    agent_message = await chat_agent.respond(
        session,
        project_id=project_id,
        user_id=user.id,
        user_name=user.name,
        message=content,
    )
    return [user_message, agent_message]
