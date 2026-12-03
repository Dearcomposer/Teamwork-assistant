from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.models import FileAsset, Membership, Project, Reminder, Task, TaskDependency, User
from app.schemas import FileOut, MemberOut, ProjectStats, ReminderOut, TaskOut


class ServiceError(Exception):
    """业务异常基类，由 API 层转换为 HTTP 响应。"""


class NotFoundError(ServiceError):
    pass


class ValidationError(ServiceError):
    pass


class ForbiddenError(ServiceError):
    """无权限执行该操作，API 层转换为 403。"""


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def ensure_utc(value: datetime | None) -> datetime | None:
    """SQLite 读出的 datetime 默认是 naive，统一按 UTC 处理。"""
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def iso(value: datetime | None) -> str | None:
    value = ensure_utc(value)
    return value.isoformat() if value else None


def jsonable(value: Any) -> Any:
    """把 datetime 等对象转换为可写入 JSON 列的结构。"""
    if isinstance(value, datetime):
        return iso(value)
    if isinstance(value, dict):
        return {str(k): jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [jsonable(v) for v in value]
    return value


def member_out(membership: Membership) -> MemberOut:
    user: User = membership.user
    return MemberOut(
        user_id=user.id,
        uid=user.uid,
        name=user.name,
        role=membership.role,
        avatar_color=user.avatar_color,
    )


def status_from_progress(progress: int) -> str:
    """状态由进度推导：0 未开始、1-99 进行中、100 已完成。"""
    if progress >= 100:
        return "done"
    if progress > 0:
        return "in_progress"
    return "todo"


def task_out(
    task: Task,
    deps: list[int] | None = None,
    owner_name: str | None = None,
    blocked_by_name: str | None = None,
) -> TaskOut:
    return TaskOut(
        id=task.id,
        project_id=task.project_id,
        title=task.title,
        description=task.description or "",
        owner_id=task.owner_id,
        owner_name=owner_name,
        status=status_from_progress(task.progress),
        is_blocked=task.is_blocked,
        blocked_reason=task.blocked_reason or "",
        blocked_at=task.blocked_at,
        blocked_by=task.blocked_by,
        blocked_by_name=blocked_by_name,
        priority=task.priority,
        progress=task.progress,
        start_date=task.start_date,
        due_date=task.due_date,
        estimated_hours=task.estimated_hours,
        deliverable=task.deliverable or "",
        rubric_refs=task.rubric_refs or [],
        order_index=task.order_index,
        depends_on=deps or [],
        updated_at=task.updated_at,
    )


def file_out(file: FileAsset, uploader_name: str | None = None) -> FileOut:
    return FileOut(
        id=file.id,
        project_id=file.project_id,
        uploader_id=file.uploader_id,
        uploader_name=uploader_name,
        task_id=file.task_id,
        kind=file.kind,
        filename=file.filename,
        content_type=file.content_type,
        size_bytes=file.size_bytes,
        created_at=file.created_at,
        download_url=f"/api/files/{file.id}/download",
    )


def reminder_out(reminder: Reminder, read_at: datetime | None = None) -> ReminderOut:
    """把提醒转换为带“当前查看者是否已读”的输出。"""
    out = ReminderOut.model_validate(reminder)
    out.read = read_at is not None
    out.read_at = read_at
    return out


def compute_stats(project: Project, tasks: list[Task], file_count: int) -> ProjectStats:
    now = utcnow()
    total = len(tasks)
    done = sum(1 for t in tasks if t.progress >= 100)
    overdue = sum(
        1
        for t in tasks
        if t.progress < 100 and ensure_utc(t.due_date) and ensure_utc(t.due_date) < now
    )
    blocked = sum(1 for t in tasks if t.is_blocked)
    progress = round(sum(t.progress for t in tasks) / total) if total else 0
    days_left = None
    deadline = ensure_utc(project.deadline)
    if deadline:
        days_left = max((deadline - now).days, 0)
    return ProjectStats(
        total_tasks=total,
        done_tasks=done,
        overdue_tasks=overdue,
        blocked_tasks=blocked,
        progress_percent=progress,
        days_left=days_left,
        file_count=file_count,
    )


def parse_json_object(raw: str | None) -> dict[str, Any] | None:
    """从 LLM 返回文本中稳健地提取 JSON 对象。"""
    if not raw:
        return None
    import json
    import re

    text = raw.strip().lstrip("\ufeff")
    text = re.sub(r"```(?:json|JSON)?", "", text).strip()
    candidates = [text]
    match = re.search(r"\{.*\}", text, re.S)
    if match and match.group(0) != text:
        candidates.append(match.group(0))

    for candidate in candidates:
        variants = (candidate, re.sub(r",(\s*[}\]])", r"\1", candidate))
        for variant in variants:
            try:
                data = json.loads(variant, strict=False)
                if isinstance(data, dict):
                    return data
                if isinstance(data, list) and data and isinstance(data[0], dict):
                    return {"items": data}
            except json.JSONDecodeError:
                continue
    return None
