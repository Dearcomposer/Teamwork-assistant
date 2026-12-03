from __future__ import annotations

import json
import re
from datetime import date, datetime, time, timezone
from typing import Any

from app.models import Project
from app.services.common import ensure_utc, iso


def due_datetime(value: Any) -> datetime | None:
    """日期字符串统一存为当天 12:00 UTC，避免前端显示时跨日。"""
    if not value:
        return None
    if isinstance(value, datetime):
        return ensure_utc(value)
    try:
        parsed = date.fromisoformat(str(value)[:10])
    except ValueError:
        return None
    return datetime.combine(parsed, time(hour=12), tzinfo=timezone.utc)


def date_text(value: datetime | None) -> str:
    value = ensure_utc(value)
    return value.date().isoformat() if value else "未设置"


def to_float(value: Any, default: float = 0.0) -> float:
    """容忍 "4h"、"30%"、"4.5 小时" 等模型输出。"""
    if isinstance(value, bool):
        return default
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        match = re.search(r"[-+]?\d+(?:\.\d+)?", value.replace(",", ""))
        if match:
            return float(match.group(0))
    return default


def to_int(value: Any, default: int | None = None) -> int | None:
    number = to_float(value, float("nan"))
    if number != number:  # NaN
        return default
    return int(number)


def as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, str):
        return [item.strip() for item in re.split(r"[,，、;；\n]", value) if item.strip()]
    return [value]


def normalize_date_text(value: Any, fallback: str) -> str:
    if not value:
        return fallback
    try:
        return date.fromisoformat(str(value)[:10].replace("/", "-")).isoformat()
    except ValueError:
        return fallback


def normalize_priority(value: Any, default: str = "medium") -> str:
    mapping = {
        "high": "high",
        "medium": "medium",
        "low": "low",
        "高": "high",
        "中": "medium",
        "低": "low",
        "紧急": "high",
    }
    return mapping.get(str(value).strip().lower(), default)


def normalize_action(value: Any) -> str | None:
    mapping = {
        "reschedule": "reschedule",
        "reassign": "reassign",
        "remind": "remind",
        "request_upload": "request_upload",
        "unblock": "unblock",
        "escalate": "escalate",
        "重排": "reschedule",
        "延期": "reschedule",
        "改派": "reassign",
        "提醒": "remind",
        "催交": "request_upload",
        "补交": "request_upload",
        "解除阻塞": "unblock",
        "升级": "escalate",
    }
    return mapping.get(str(value).strip().lower() or str(value).strip())


def members_payload(project: Project) -> list[dict[str, Any]]:
    return [
        {
            "user_id": m.user_id,
            "name": m.user.name,
            "email": m.user.email,
            "role": m.role,
        }
        for m in project.members
    ]


def members_prompt(members: list[dict[str, Any]]) -> str:
    if not members:
        return "（暂无组员）"
    return "\n".join(
        f"- id={m['user_id']} 姓名={m['name']} 角色={m['role']}" for m in members
    )


def spec_prompt(spec: dict[str, Any]) -> str:
    compact = {
        "summary": spec.get("summary"),
        "deliverables": spec.get("deliverables"),
        "rubric_items": spec.get("rubric_items"),
        "constraints": spec.get("constraints"),
        "key_requirements": spec.get("key_requirements"),
        "risks": spec.get("risks"),
    }
    return json.dumps(compact, ensure_ascii=False, indent=2)[:8000]


def normalize_rubric(raw: Any) -> list[dict[str, Any]] | None:
    if isinstance(raw, dict):
        raw = raw.get("rubric_items") or raw.get("items")
    if not isinstance(raw, list):
        return None
    items: list[dict[str, Any]] = []
    for entry in raw[:8]:
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("name") or entry.get("criterion") or "").strip()
        if not name:
            continue
        weight = to_float(entry.get("weight") or entry.get("percentage"), 0)
        items.append(
            {
                "name": name[:40],
                "weight": weight if weight > 0 else 20,
                "criteria": str(entry.get("criteria") or entry.get("description") or name)[:300],
            }
        )
    if not items:
        return None
    total = sum(i["weight"] for i in items) or 1
    for item in items:
        item["weight"] = round(item["weight"] / total * 100)
    return items


def merge_plan_edits(plan: dict[str, Any], edited_tasks: list[dict[str, Any]] | None) -> dict[str, Any]:
    """合并前端人工修改：按 key 覆盖负责人、截止日期、标题等字段。"""
    if not edited_tasks:
        return plan
    original = plan.get("tasks") or []
    by_key = {str(t.get("key")): t for t in original}
    editable = {
        "task_id",
        "title",
        "description",
        "owner_id",
        "owner_name",
        "priority",
        "estimated_hours",
        "start_date",
        "due_date",
        "deliverable",
    }
    for index, edited in enumerate(edited_tasks):
        if not isinstance(edited, dict):
            continue
        key = str(edited.get("key") or original[index].get("key") if index < len(original) else f"t{index + 1}")
        target = by_key.get(key)
        if not target:
            continue
        for field in editable:
            if field in edited and edited[field] is not None:
                target[field] = edited[field]
    old_keys = {str(t.get("key")) for t in original}
    added = [
        t
        for t in edited_tasks
        if isinstance(t, dict) and str(t.get("key")) and str(t.get("key")) not in old_keys and t.get("title")
    ]
    if added:
        plan["tasks"] = original + added
    return plan


def normalize_adjustments(raw: Any, valid_task_ids: set[int], valid_user_ids: set[int]) -> list[dict[str, Any]]:
    if isinstance(raw, dict):
        raw = raw.get("adjustments") or raw.get("items")
    if not isinstance(raw, list):
        return []
    out: list[dict[str, Any]] = []
    for item in raw[:12]:
        if not isinstance(item, dict):
            continue
        action = normalize_action(item.get("action") or item.get("type"))
        if not action:
            continue
        task_id = to_int(item.get("task_id") or item.get("task"), None)
        if task_id is not None and task_id not in valid_task_ids:
            task_id = None
        owner = to_int(item.get("new_owner_id") or item.get("new_owner") or item.get("assignee_id"), None)
        if owner not in valid_user_ids:
            owner = None
        due = item.get("new_due_date") or item.get("due_date") or item.get("deadline")
        if due:
            due = normalize_date_text(due, "") or None
        out.append(
            {
                "task_id": task_id,
                "action": action,
                "reason": str(item.get("reason") or "")[:300],
                "message": str(item.get("message") or item.get("reminder") or item.get("reason") or "")[:400],
                "new_due_date": due,
                "new_owner_id": owner,
                "new_priority": normalize_priority(item.get("new_priority"), "") or None,
            }
        )
    return out


def sanitize_state(state: dict[str, Any]) -> dict[str, Any]:
    """写入数据库的运行快照，去掉不可序列化或过大的内容。"""
    if not isinstance(state, dict):
        return {}
    out: dict[str, Any] = {}
    for key in ("spec", "plan", "confirmation", "findings", "adjustments", "review", "result", "feedback", "revision"):
        value = state.get(key)
        if value is None:
            continue
        try:
            json.dumps(value, ensure_ascii=False)
            out[key] = value
        except (TypeError, ValueError):
            out[key] = str(value)[:2000]
    if "plan" in out and isinstance(out["plan"], dict):
        out["plan_summary"] = {
            "summary": out["plan"].get("summary"),
            "task_count": len(out["plan"].get("tasks") or []),
            "checkpoints": out["plan"].get("checkpoints"),
            "risks": out["plan"].get("risks"),
        }
    return out


def extract_interrupt(result: dict[str, Any] | None, snapshot: Any) -> dict[str, Any] | None:
    raw = (result or {}).get("__interrupt__") if isinstance(result, dict) else None
    if raw:
        first = raw[0]
        value = getattr(first, "value", first)
        return value if isinstance(value, dict) else {"value": str(value)}
    try:
        for task in getattr(snapshot, "tasks", ()) or ():
            interrupts = getattr(task, "interrupts", ()) or ()
            if interrupts:
                value = getattr(interrupts[0], "value", interrupts[0])
                return value if isinstance(value, dict) else {"value": str(value)}
    except Exception:
        pass
    interrupts = getattr(snapshot, "interrupts", ()) or ()
    if interrupts:
        value = getattr(interrupts[0], "value", interrupts[0])
        return value if isinstance(value, dict) else {"value": str(value)}
    return None


def summary_message(project: Project) -> dict[str, Any]:
    return {
        "project_id": project.id,
        "deadline": iso(project.deadline),
        "status": project.status,
    }


def strip_code_fence(text: str) -> str:
    return re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", text.strip())
