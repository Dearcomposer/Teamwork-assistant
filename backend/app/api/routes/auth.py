from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import current_user
from app.core.database import get_session
from app.core.security import create_access_token, hash_password, verify_password
from app.core.uid import generate_uid
from app.models import User
from app.schemas import AuthOut, LoginRequest, RegisterRequest, UserOut, UserUpdate
from app.services.common import ValidationError

router = APIRouter(prefix="/auth", tags=["auth"])

AVATAR_COLORS = ["#4f46e5", "#0ea5e9", "#10b981", "#f59e0b", "#ef4444", "#8b5cf6"]


def _normalize_email(email: str) -> str:
    normalized = email.strip().lower()
    if "@" not in normalized or normalized.startswith("@") or normalized.endswith("@"):
        raise ValidationError("邮箱格式不正确")
    return normalized


async def _unique_uid(session: AsyncSession) -> str:
    for _ in range(20):
        uid = generate_uid()
        exists = (await session.execute(select(User.id).where(User.uid == uid))).scalar_one_or_none()
        if exists is None:
            return uid
    raise ValidationError("UID 生成失败，请重试")


@router.post("/register", response_model=AuthOut, status_code=201)
async def register(
    payload: RegisterRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
):
    email = _normalize_email(payload.email)
    existing = (await session.execute(select(User).where(User.email == email))).scalars().first()
    if existing:
        raise ValidationError("该邮箱已注册，请直接登录")

    user = User(
        name=payload.name.strip(),
        uid=await _unique_uid(session),
        email=email,
        password_hash=hash_password(payload.password),
        role="student",
        avatar_color=AVATAR_COLORS[hash(email) % len(AVATAR_COLORS)],
    )
    session.add(user)
    await session.commit()
    await session.refresh(user)
    return AuthOut(access_token=create_access_token(user.id), user=UserOut.model_validate(user))


@router.post("/login", response_model=AuthOut)
async def login(
    payload: LoginRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
):
    email = payload.email.strip().lower()
    user = (await session.execute(select(User).where(User.email == email))).scalars().first()
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=401,
            detail="邮箱或密码错误",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return AuthOut(access_token=create_access_token(user.id), user=UserOut.model_validate(user))


@router.post("/logout", status_code=204)
async def logout(user: Annotated[User, Depends(current_user)]):
    """JWT 无状态：服务端不保存会话，客户端丢弃 token 即登出。"""
    return None


@router.get("/me", response_model=UserOut)
async def me(user: Annotated[User, Depends(current_user)]):
    return UserOut.model_validate(user)


@router.patch("/me", response_model=UserOut)
async def update_me(
    payload: UserUpdate,
    user: Annotated[User, Depends(current_user)],
    session: Annotated[AsyncSession, Depends(get_session)],
):
    """本人修改个人资料（姓名、头像色、学校、学院、班级、学号、简介）。

    所有字段均可选，未提供或为 null 的字段保持不变。邮箱 / UID / 角色不允许在这里修改。
    """
    data = payload.model_dump(exclude_unset=True)
    if "avatar_color" in data:
        color = data["avatar_color"].strip()
        if not color.startswith("#") or len(color) not in (4, 7):
            raise ValidationError("头像颜色必须是 #RGB 或 #RRGGBB 格式")
        data["avatar_color"] = color.upper()
    if "name" in data:
        data["name"] = data["name"].strip()
    if "school" in data and data["school"] is not None:
        data["school"] = data["school"].strip()
    if "college" in data and data["college"] is not None:
        data["college"] = data["college"].strip()
    if "class_name" in data and data["class_name"] is not None:
        data["class_name"] = data["class_name"].strip()
    if "student_id" in data and data["student_id"] is not None:
        data["student_id"] = data["student_id"].strip()
    if "bio" in data and data["bio"] is not None:
        data["bio"] = data["bio"].strip()
    for key, value in data.items():
        setattr(user, key, value if value is not None else "")
    session.add(user)
    await session.commit()
    await session.refresh(user)
    return UserOut.model_validate(user)
