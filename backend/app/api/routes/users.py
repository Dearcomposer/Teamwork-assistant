from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import current_user
from app.core.database import get_session
from app.core.uid import extract_uid, is_valid_uid
from app.models import User
from app.schemas import PublicUserOut
from app.services.common import NotFoundError, ValidationError

router = APIRouter(prefix="/users", tags=["users"])


@router.get("/lookup", response_model=PublicUserOut)
async def lookup_user(
    uid: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
):
    """按 UID 精确查询，用于邀请前确认昵称/头像。

    不提供列表、分页或模糊搜索；只返回 uid / name / avatar_color，不含邮箱等隐私字段。
    """
    normalized = extract_uid(uid)
    if not is_valid_uid(normalized):
        raise ValidationError("请输入 8 位 UID 或有效的邀请链接")
    target = (await session.execute(select(User).where(User.uid == normalized))).scalars().first()
    if target is None:
        raise NotFoundError("未找到该 UID 对应的用户，请核对后重试")
    return PublicUserOut(uid=target.uid, name=target.name, avatar_color=target.avatar_color)
