from __future__ import annotations

from typing import Annotated

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.core.security import decode_access_token
from app.models import User

bearer_scheme = HTTPBearer(auto_error=False)

_UNAUTHORIZED_HEADERS = {"WWW-Authenticate": "Bearer"}


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(status_code=401, detail=detail, headers=_UNAUTHORIZED_HEADERS)


async def current_user_optional(
    session: Annotated[AsyncSession, Depends(get_session)],
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)] = None,
) -> User | None:
    """从 Bearer token 解析当前用户；未带 token 时返回 None。"""
    if credentials is None or not credentials.credentials:
        return None
    try:
        user_id = decode_access_token(credentials.credentials)
    except jwt.ExpiredSignatureError as exc:
        raise _unauthorized("登录已过期，请重新登录") from exc
    except (jwt.InvalidTokenError, ValueError) as exc:
        raise _unauthorized("登录凭证无效，请重新登录") from exc

    user = await session.get(User, user_id)
    if not user:
        raise _unauthorized("用户不存在，请重新登录")
    return user


async def current_user(
    user: Annotated[User | None, Depends(current_user_optional)],
) -> User:
    """需要明确身份的接口：未登录或 token 失效时返回 401。"""
    if user is None:
        raise _unauthorized("请先登录")
    return user
