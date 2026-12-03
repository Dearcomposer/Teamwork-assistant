"""项目成员与角色判定。

规则：
- 项目队长以 Project.owner_id 为准（创建者默认队长，转让时同步 Membership.role）；
- 除队长外的项目成员只能查看他人任务，不能改动他人任务的状态与进度；
- 所有校验都在服务端执行，前端置灰只是提示。
"""

from __future__ import annotations

from app.models import Project
from app.services.common import ForbiddenError


def lead_id(project: Project) -> int | None:
    if project.owner_id:
        return project.owner_id
    lead = next((m for m in project.members if m.role == "lead"), None)
    if lead:
        return lead.user_id
    return project.members[0].user_id if project.members else None


def member_ids(project: Project) -> set[int]:
    return {m.user_id for m in project.members}


def is_member(project: Project, user_id: int | None) -> bool:
    return user_id is not None and user_id in member_ids(project)


def is_lead(project: Project, user_id: int | None) -> bool:
    return user_id is not None and lead_id(project) == user_id


def ensure_member(project: Project, user_id: int, action: str = "访问该项目") -> None:
    if not is_member(project, user_id):
        raise ForbiddenError(
            f"当前登录账号不是该项目成员（可能已被移出项目或切换了账号），无法{action}；请重新登录后再试"
        )


def ensure_lead(project: Project, user_id: int, action: str = "执行该操作") -> None:
    ensure_member(project, user_id, action)
    if not is_lead(project, user_id):
        raise ForbiddenError(f"只有项目队长可以{action}")
