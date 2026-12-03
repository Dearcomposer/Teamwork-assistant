from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------- users / auth ----------
class UserOut(ORMModel):
    id: int
    uid: str
    name: str
    email: str
    role: str
    avatar_color: str
    school: str = ""
    college: str = ""
    class_name: str = ""
    student_id: str = ""
    bio: str = ""


class UserUpdate(BaseModel):
    """本人可修改的资料字段（全部可选，未提供则不变）。"""

    name: str | None = Field(default=None, min_length=1, max_length=80)
    avatar_color: str | None = Field(default=None, min_length=4, max_length=20)
    school: str | None = Field(default=None, max_length=120)
    college: str | None = Field(default=None, max_length=120)
    class_name: str | None = Field(default=None, max_length=60)
    student_id: str | None = Field(default=None, max_length=40)
    bio: str | None = Field(default=None, max_length=500)


class PublicUserOut(BaseModel):
    """精确 UID 查询返回的最小资料，不包含邮箱、ID 等隐私字段。"""

    uid: str
    name: str
    avatar_color: str


class CollaboratorOut(PublicUserOut):
    shared_projects: int = 0


class RegisterRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    email: str = Field(min_length=3, max_length=160)
    password: str = Field(min_length=6, max_length=128)


class LoginRequest(BaseModel):
    email: str
    password: str


class AuthOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


class MemberOut(BaseModel):
    user_id: int
    uid: str
    name: str
    role: str
    avatar_color: str


class AddMemberRequest(BaseModel):
    # 支持 8 位 UID 或邀请链接（/invite/<uid>、?uid=<uid>）
    uid: str = Field(min_length=1, max_length=500)


# ---------- projects ----------
class ProjectCreate(BaseModel):
    title: str
    course: str = ""
    description: str = ""
    deadline: datetime | None = None
    requirement_text: str = ""
    rubric_text: str = ""


class ProjectUpdate(BaseModel):
    title: str | None = None
    course: str | None = None
    description: str | None = None
    status: str | None = None
    deadline: datetime | None = None
    requirement_text: str | None = None
    rubric_text: str | None = None


class TransferLeadRequest(BaseModel):
    user_id: int


class ProjectStats(BaseModel):
    total_tasks: int = 0
    done_tasks: int = 0
    overdue_tasks: int = 0
    blocked_tasks: int = 0
    progress_percent: int = 0
    days_left: int | None = None
    file_count: int = 0


class ProjectOut(ORMModel):
    id: int
    title: str
    course: str
    description: str
    status: str
    deadline: datetime | None
    requirement_text: str
    rubric_text: str
    # 队长选定的「本次提交」文件集合
    submission_file_ids: list[int] = Field(default_factory=list)
    # 是否已设置过提交清单（True 时以 submission_file_ids 为准，允许为空）
    submission_selection_set: bool = False
    owner_id: int | None
    created_at: datetime
    members: list[MemberOut] = Field(default_factory=list)
    stats: ProjectStats = Field(default_factory=ProjectStats)


class SubmissionSelection(BaseModel):
    file_ids: list[int] = Field(default_factory=list)


# ---------- tasks ----------
class TaskOut(BaseModel):
    id: int
    project_id: int
    title: str
    description: str
    owner_id: int | None
    owner_name: str | None = None
    # 由 progress 推导，不落库，仅用于展示
    status: str
    is_blocked: bool = False
    blocked_reason: str = ""
    blocked_at: datetime | None = None
    blocked_by: int | None = None
    blocked_by_name: str | None = None
    priority: str
    progress: int
    start_date: datetime | None
    due_date: datetime | None
    estimated_hours: float
    deliverable: str
    rubric_refs: list[str] = Field(default_factory=list)
    order_index: int
    depends_on: list[int] = Field(default_factory=list)
    updated_at: datetime | None = None


class TaskBatchItem(BaseModel):
    client_key: str
    id: int | None = None
    title: str
    # 手动编辑器未包含的字段用 None 表示“保留原值”，避免覆盖 Agent 生成的内容
    description: str | None = None
    owner_id: int | None = None
    priority: Literal["high", "medium", "low"] = "medium"
    start_date: datetime | None = None
    due_date: datetime | None = None
    estimated_hours: float | None = None
    deliverable: str = ""
    rubric_refs: list[str] | None = None
    depends_on_keys: list[str] = Field(default_factory=list)


class TaskBatchSave(BaseModel):
    # 客户端生成的批次标识：同一批次重试直接返回上次结果，不会重复创建
    batch_id: str
    tasks: list[TaskBatchItem] = Field(default_factory=list)
    deleted_task_ids: list[int] = Field(default_factory=list)


class TaskBatchResult(BaseModel):
    batch_id: str
    replayed: bool = False
    tasks: list[TaskOut] = Field(default_factory=list)


class TaskCreate(BaseModel):
    title: str
    description: str = ""
    owner_id: int | None = None
    priority: Literal["high", "medium", "low"] = "medium"
    due_date: datetime | None = None
    estimated_hours: float = 4
    deliverable: str = ""
    rubric_refs: list[str] = Field(default_factory=list)
    depends_on: list[int] = Field(default_factory=list)


class TaskUpdate(BaseModel):
    title: str | None = None
    description: str | None = None
    owner_id: int | None = None
    priority: Literal["high", "medium", "low"] | None = None
    progress: int | None = Field(default=None, ge=0, le=100)
    # 队长退回进度时必须填写说明
    progress_note: str | None = None
    due_date: datetime | None = None
    deliverable: str | None = None
    estimated_hours: float | None = None
    rubric_refs: list[str] | None = None
    depends_on: list[int] | None = None
    # 任务交接：负责人完成时选定交付文件并留一句说明
    handoff_note: str | None = None
    handoff_file_ids: list[int] | None = None


class HandoffFileOut(BaseModel):
    id: int
    filename: str
    kind: str
    created_at: datetime
    download_url: str = ""


class UpstreamHandoffOut(BaseModel):
    upstream_task_id: int
    upstream_task_title: str
    owner_name: str | None = None
    note: str = ""
    handed_off_at: datetime | None = None
    files: list[HandoffFileOut] = Field(default_factory=list)
    # waiting=上游尚未交付 / delivered=待接收 / accepted=已接收 / needs_more=需要补充
    status: str = "waiting"
    ack_note: str = ""
    ack_at: datetime | None = None


class WaitingTaskOut(BaseModel):
    task_id: int
    task_title: str
    owner_name: str | None = None
    ack_status: str | None = None


class TaskHandoffOut(BaseModel):
    task_id: int
    handoff_note: str = ""
    handoff_file_ids: list[int] = Field(default_factory=list)
    handed_off_at: datetime | None = None
    upstream: list[UpstreamHandoffOut] = Field(default_factory=list)
    waiting: list[WaitingTaskOut] = Field(default_factory=list)


class HandoffAckRequest(BaseModel):
    upstream_task_id: int
    status: Literal["accepted", "needs_more"]
    note: str = ""


class NextStepItem(BaseModel):
    kind: Literal["due_soon", "ready_to_start", "needs_more"]
    project_id: int
    project_title: str
    task_id: int
    task_title: str
    due_date: datetime | None = None
    message: str = ""
    upstream_task_id: int | None = None
    upstream_task_title: str | None = None


class MyNextStepsOut(BaseModel):
    due_soon: list[NextStepItem] = Field(default_factory=list)
    ready_to_start: list[NextStepItem] = Field(default_factory=list)
    needs_more: list[NextStepItem] = Field(default_factory=list)


class BlockRequest(BaseModel):
    reason: str


class ProgressCreate(BaseModel):
    progress: int = Field(ge=0, le=100)
    note: str = ""
    user_id: int | None = None


class ProgressOut(ORMModel):
    id: int
    task_id: int
    user_id: int | None
    progress: int
    note: str
    created_at: datetime


# ---------- files / messages / reminders ----------
class FileOut(ORMModel):
    id: int
    project_id: int
    uploader_id: int | None
    uploader_name: str | None = None
    task_id: int | None = None
    kind: str
    filename: str
    content_type: str
    size_bytes: int
    created_at: datetime
    download_url: str = ""


class MessageCreate(BaseModel):
    content: str


class MessageOut(ORMModel):
    id: int
    project_id: int
    sender_type: str
    sender_id: int | None
    sender_name: str | None = None
    content: str
    meta: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class ReminderOut(ORMModel):
    id: int
    project_id: int
    task_id: int | None
    user_id: int | None
    kind: str
    code: str = ""
    severity: str = "medium"
    message: str
    due_at: datetime | None
    status: str
    created_at: datetime
    # 当前查看者是否已读；与 status（风险是否解决）分开
    read: bool = False
    read_at: datetime | None = None


# ---------- agent ----------
class ResumeRequest(BaseModel):
    decision: Literal["approve", "revise", "reject"]
    feedback: str = ""
    plan: list[dict[str, Any]] | None = None
    adjustments: list[dict[str, Any]] | None = None


class RunOut(ORMModel):
    id: int
    project_id: int
    thread_id: str
    graph: str
    status: str
    interrupt: dict[str, Any] | None = None
    result: dict[str, Any] | None = None
    error: str | None = None
    created_at: datetime
    updated_at: datetime


class ReviewOut(BaseModel):
    run: RunOut
    review: dict[str, Any]


class ProjectDetailOut(ProjectOut):
    tasks: list[TaskOut] = Field(default_factory=list)
    files: list[FileOut] = Field(default_factory=list)
    reminders: list[ReminderOut] = Field(default_factory=list)
    latest_run: RunOut | None = None
    # 所有仍在等待确认的运行（分工 / 巡检），不受最近一次运行影响
    pending_runs: list[RunOut] = Field(default_factory=list)
