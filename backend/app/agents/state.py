from __future__ import annotations

from typing import Any, TypedDict


class PlanTaskDraft(TypedDict, total=False):
    key: str
    # 看板已有任务的 ID；用于重新发布时延续任务、保留进度与附件
    task_id: int | None
    title: str
    description: str
    owner_id: int | None
    owner_name: str
    priority: str
    estimated_hours: float
    start_date: str
    due_date: str
    deliverable: str
    rubric_refs: list[str]
    depends_on_keys: list[str]


class PlanningState(TypedDict, total=False):
    project_id: int
    run_id: int
    thread_id: str
    requested_by: int | None
    spec: dict[str, Any]
    members: list[dict[str, Any]]
    plan: dict[str, Any]
    confirmation: dict[str, Any]
    feedback: str
    revision: int
    result: dict[str, Any]


class MonitoringState(TypedDict, total=False):
    project_id: int
    run_id: int
    thread_id: str
    requested_by: int | None
    snapshot: dict[str, Any]
    findings: list[dict[str, Any]]
    adjustments: dict[str, Any]
    confirmation: dict[str, Any]
    feedback: str
    revision: int
    result: dict[str, Any]


class ReviewState(TypedDict, total=False):
    project_id: int
    run_id: int
    thread_id: str
    requested_by: int | None
    snapshot: dict[str, Any]
    review: dict[str, Any]
    result: dict[str, Any]
