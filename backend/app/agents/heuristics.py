"""确定性规则引擎。

作用：
1. 未配置 LLM 时提供完整可运行的拆解 / 排期 / 巡检 / 评审能力；
2. LLM 输出缺字段或格式异常时做校验与兜底。
业务规则集中在此文件，提示词在 prompts/，API 层不包含规则。
"""

from __future__ import annotations

import math
import re
from datetime import date, datetime, timedelta
from typing import Any

from app.services.common import ensure_utc, iso, status_from_progress, utcnow

DEFAULT_RUBRIC = [
    {"name": "内容完整性与准确性", "weight": 30, "criteria": "覆盖作业要求的全部核心内容，事实与数据准确"},
    {"name": "结构与逻辑", "weight": 25, "criteria": "层次清晰、论证连贯、前后呼应"},
    {"name": "分析与深度", "weight": 20, "criteria": "有独立分析、案例或数据支撑，不停留在复述"},
    {"name": "格式与规范", "weight": 15, "criteria": "排版、引用、字数、命名符合要求"},
    {"name": "团队协作与分工", "weight": 10, "criteria": "分工合理，成员贡献可追溯"},
]

DEFAULT_BLUEPRINT = [
    ("资料调研与提纲", "收集资料，确定报告结构与分工边界", "调研笔记 + 提纲"),
    ("核心内容撰写", "完成主体章节内容，覆盖核心要求", "主体章节初稿"),
    ("案例与数据分析", "补充案例、数据或实证分析，增强论证", "案例/数据材料"),
    ("展示材料制作", "制作 PPT 或演示材料，提炼核心观点", "PPT/演示稿"),
]

SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2}


# ---------------------------------------------------------------- 文本解析
def _clean(text: str) -> str:
    return re.sub(r"^[\s\-*•·\d]+[.、)）]?\s*", "", text.strip())


def parse_rubric(text: str) -> list[dict[str, Any]]:
    if not text or not text.strip():
        return [dict(item) for item in DEFAULT_RUBRIC]

    items: list[dict[str, Any]] = []
    for raw_line in re.split(r"[\r\n]+", text):
        line = raw_line.strip()
        if len(line) < 3:
            continue
        match = re.search(r"(\d{1,3}(?:\.\d+)?)\s*(?:分|%)", line)
        if not match:
            continue
        weight = float(match.group(1))
        name = _clean(line[: match.start()]).strip(" ：:（(【[-")
        name = re.sub(r"[)）】\]】]$", "", name).strip()
        criteria = line[match.end() :].strip(" ：:，,、-")
        if not name:
            name = f"评分维度{len(items) + 1}"
        items.append(
            {
                "name": name[:40],
                "weight": weight,
                "criteria": criteria or name,
            }
        )

    if not items:
        # 没有显式权重时，把评分标准里的条目视为等权维度
        for raw_line in re.split(r"[\r\n]+", text):
            line = _clean(raw_line)
            if 4 <= len(line) <= 60:
                items.append({"name": line[:40], "weight": 20, "criteria": line})
        items = items[:6]

    if not items:
        return [dict(item) for item in DEFAULT_RUBRIC]

    total = sum(i["weight"] for i in items) or 1
    for item in items:
        item["weight"] = round(item["weight"] / total * 100)
    return items


def extract_deliverables(text: str) -> list[str]:
    if not text:
        return ["最终报告", "展示材料"]
    keywords = ("提交", "交付", "输出", "报告", "文档", "PPT", "演示", "论文", "代码", "视频", "海报", "附件")
    found: list[str] = []
    for raw_line in re.split(r"[\r\n。；;]+", text):
        line = _clean(raw_line)
        if 4 <= len(line) <= 100 and any(k in line for k in keywords):
            if line not in found:
                found.append(line)
    return found[:6] or ["最终报告", "展示材料"]


def extract_requirements(text: str) -> list[str]:
    if not text:
        return []
    lines: list[str] = []
    for raw_line in re.split(r"[\r\n]+", text):
        line = _clean(raw_line)
        if 4 <= len(line) <= 100:
            lines.append(line)
    if len(lines) < 3:
        parts = re.split(r"[。；;]", text)
        lines = [_clean(p) for p in parts if 6 <= len(p) <= 100]
    deduped: list[str] = []
    for line in lines:
        if line not in deduped:
            deduped.append(line)
    return deduped[:12]


def extract_constraints(text: str) -> list[str]:
    if not text:
        return []
    keywords = ("字数", "格式", "引用", "参考文献", "截止", "提交", "不得", "必须", "页", "分钟", "查重", "命名", "版本")
    out: list[str] = []
    for raw_line in re.split(r"[\r\n。；;]+", text):
        line = _clean(raw_line)
        if 4 <= len(line) <= 120 and any(k in line for k in keywords):
            if line not in out:
                out.append(line)
    return out[:8]


# ---------------------------------------------------------------- 规划
def _task_date(base: date, offset_days: float) -> str:
    return (base + timedelta(days=max(0, round(offset_days)))).isoformat()


def _member_list(members: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [m for m in members if m.get("user_id")]


def _pick_owner(load: dict[int, float], members: list[dict[str, Any]]) -> dict[str, Any] | None:
    valid = _member_list(members)
    if not valid:
        return None
    return min(valid, key=lambda m: (load.get(m["user_id"], 0), m["user_id"]))


def build_plan(
    spec: dict[str, Any],
    members: list[dict[str, Any]],
    deadline: datetime | None,
    now: datetime | None = None,
    feedback: str = "",
    revision: int = 1,
) -> dict[str, Any]:
    now = ensure_utc(now or utcnow())
    today = now.date()
    deadline_date = ensure_utc(deadline).date() if deadline else (today + timedelta(days=10))
    total_days = max((deadline_date - today).days, 4)
    submit_limit = deadline_date - timedelta(days=1) if total_days > 4 else deadline_date
    window = max((submit_limit - today).days, 3)

    rubric_items = spec.get("rubric_items") or []
    if not rubric_items:
        rubric_items = [dict(item) for item in DEFAULT_RUBRIC]
    key_requirements = spec.get("key_requirements") or []
    requirements = spec.get("constraints") or []

    drafts: list[dict[str, Any]] = []

    # 1) 调研任务
    drafts.append(
        {
            "title": "资料调研与提纲确认",
            "description": "收集权威资料，确认交付物结构，与组员对齐范围与分工边界。"
            + (f" 重点覆盖：{key_requirements[0]}" if key_requirements else ""),
            "deliverable": "调研笔记 + 提纲",
            "estimated_hours": 3,
            "priority": "high",
            "rubric_refs": [rubric_items[0]["name"]] if rubric_items else [],
        }
    )

    # 2) 按评分维度生成内容任务（最多 4 个）
    for item in rubric_items[:4]:
        drafts.append(
            {
                "title": f"完成「{item['name']}」部分",
                "description": f"按照评分标准完成该维度内容。要求：{item.get('criteria') or item['name']}",
                "deliverable": f"{item['name']}内容稿",
                "estimated_hours": 5 if float(item.get("weight", 20)) >= 25 else 4,
                "priority": "high" if float(item.get("weight", 20)) >= 25 else "medium",
                "rubric_refs": [item["name"]],
            }
        )

    if len(drafts) == 1:
        for title, desc, deliverable in DEFAULT_BLUEPRINT[1:]:
            drafts.append(
                {
                    "title": title,
                    "description": desc,
                    "deliverable": deliverable,
                    "estimated_hours": 4,
                    "priority": "medium",
                    "rubric_refs": [],
                }
            )

    # 3) 整合、校对、提交
    drafts.append(
        {
            "title": "整合排版与交叉校对",
            "description": "合并各部分内容，统一格式、术语与引用；交叉检查事实与数据。"
            + (f" 必须满足：{'；'.join(requirements[:3])}" if requirements else ""),
            "deliverable": "整合版最终文档",
            "estimated_hours": 4,
            "priority": "high",
            "rubric_refs": [i["name"] for i in rubric_items if "格式" in i["name"] or "结构" in i["name"]][:2],
        }
    )
    drafts.append(
        {
            "title": "对照评分标准终检并提交",
            "description": "逐条对照评分标准自评，补齐缺项，确认命名与提交方式后提交。",
            "deliverable": "最终提交包 + 自查清单",
            "estimated_hours": 2,
            "priority": "high",
            "rubric_refs": [i["name"] for i in rubric_items],
        }
    )

    # 4) 分配负责人（负载均衡；整合与终检优先给组长）
    load: dict[int, float] = {m["user_id"]: 0.0 for m in _member_list(members)}
    lead = next((m for m in _member_list(members) if m.get("role") == "lead"), None)
    if lead is None:
        lead = _member_list(members)[0] if _member_list(members) else None

    if feedback:
        # 有修改反馈时轮换起点，避免总是同一人承担同类任务
        valid = _member_list(members)
        if valid:
            shift = revision % len(valid)
            valid = valid[shift:] + valid[:shift]
        else:
            valid = []

    for index, draft in enumerate(drafts):
        if index == len(drafts) - 2 and lead:
            owner = lead
        elif index == len(drafts) - 1 and lead:
            others = [m for m in _member_list(members) if m["user_id"] != lead["user_id"]]
            owner = min(others, key=lambda m: (load.get(m["user_id"], 0), m["user_id"])) if others else lead
        else:
            pool = valid if (feedback and valid) else _member_list(members)
            owner = min(pool, key=lambda m: (load.get(m["user_id"], 0), m["user_id"])) if pool else None
        draft["owner"] = owner
        if owner:
            load[owner["user_id"]] = load.get(owner["user_id"], 0) + float(draft["estimated_hours"])

    # 5) 倒排期：内容任务铺在前 60%，整合 85%，终检落在提交日前
    content_count = max(len(drafts) - 2, 1)
    content_due_max = max(3, round(window * 0.6))
    content_offsets: list[tuple[int, int]] = []
    for index in range(content_count):
        start_offset = math.floor(index * content_due_max / content_count)
        due_offset = max(start_offset + 1, round((index + 1) * content_due_max / content_count))
        if feedback and any(k in feedback for k in ("提前", "时间紧", "来不及")):
            due_offset = max(start_offset + 1, due_offset - 1)
        content_offsets.append((start_offset, min(due_offset, content_due_max)))

    integration_start = max(1, content_due_max - 1)
    integration_due = min(max(integration_start + 1, round(window * 0.85)), window)
    final_start = integration_due
    final_due = window

    for index, draft in enumerate(drafts):
        key = f"t{index + 1}"
        draft["key"] = key
        if index < content_count:
            start_offset, due_offset = content_offsets[index]
            draft["start_date"] = _task_date(today, start_offset)
            draft["due_date"] = _task_date(today, due_offset)
        elif index == content_count:
            draft["start_date"] = _task_date(today, integration_start)
            draft["due_date"] = _task_date(today, integration_due)
        else:
            draft["start_date"] = _task_date(today, final_start)
            draft["due_date"] = _task_date(today, final_due)

    content_keys = [d["key"] for d in drafts[:content_count]]
    integration_key = drafts[content_count]["key"]
    for index, draft in enumerate(drafts):
        if index == content_count:
            draft["depends_on_keys"] = content_keys
        elif index > content_count:
            draft["depends_on_keys"] = [integration_key]
        else:
            draft["depends_on_keys"] = []

    tasks = []
    for draft in drafts:
        owner = draft.pop("owner", None)
        draft["owner_id"] = owner["user_id"] if owner else None
        draft["owner_name"] = owner["name"] if owner else "待认领"
        tasks.append(draft)

    checkpoints = [
        {"date": tasks[content_count - 1]["due_date"], "goal": "各部分内容初稿完成"},
        {"date": tasks[content_count]["due_date"], "goal": "整合版完成，进入终检"},
        {"date": tasks[-1]["due_date"], "goal": "提交最终材料"},
    ]
    risks = []
    if total_days <= 4:
        risks.append("距离截止时间不足 5 天，建议压缩调研与初稿时间，优先保证可提交版本")
    if len(_member_list(members)) <= 1:
        risks.append("组员不足 2 人，所有任务集中在少数成员，建议尽快补充分工")
    if revision > 1:
        risks.append("本方案已根据确认意见完成第 %d 次修订" % revision)

    summary = (
        f"共拆解 {len(tasks)} 个任务，基于评分维度分配责任人，"
        f"并以 {deadline_date.isoformat()} 为截止时间倒排，预留 1 天整合缓冲。"
    )
    return {
        "summary": summary,
        "tasks": tasks,
        "checkpoints": checkpoints,
        "risks": risks,
        "generated_by": "rules",
        "revision": revision,
    }


def normalize_llm_plan(
    raw: dict[str, Any],
    members: list[dict[str, Any]],
    deadline: datetime | None,
    spec: dict[str, Any],
    now: datetime | None = None,
    feedback: str = "",
    revision: int = 1,
) -> dict[str, Any]:
    """校验并归一化 LLM 输出的方案；结构不完整时回退到规则方案。

    真实模型常见波动都在这里吸收：字段别名、字符串数字、中文优先级、
    owner 用姓名而非 id、日期用 / 分隔、依赖写成字符串、外层多包一层 plan 等。
    """
    from app.agents.nodes.common import (
        as_list,
        normalize_date_text,
        normalize_priority,
        to_float,
        to_int,
    )

    if not isinstance(raw, dict):
        return build_plan(spec, members, deadline, now, feedback, revision)
    if isinstance(raw.get("plan"), dict) and not raw.get("tasks"):
        raw = raw["plan"]

    raw_tasks = raw.get("tasks") or raw.get("task_list") or raw.get("items")
    if isinstance(raw_tasks, dict):
        raw_tasks = raw_tasks.get("tasks") or raw_tasks.get("items")
    if not isinstance(raw_tasks, list) or len(raw_tasks) < 3:
        return build_plan(spec, members, deadline, now, feedback, revision)

    valid_members = _member_list(members)
    valid_ids = {m["user_id"] for m in valid_members}
    deadline_date = ensure_utc(deadline).date() if deadline else (ensure_utc(now or utcnow()).date() + timedelta(days=10))
    fallback = build_plan(spec, members, deadline, now, feedback, revision)
    fallback_dates = [t["due_date"] for t in fallback["tasks"]]

    tasks: list[dict[str, Any]] = []
    seen_keys: set[str] = set()
    for index, item in enumerate(raw_tasks[:10]):
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or item.get("name") or "").strip()
        if not title:
            continue
        key = str(item.get("key") or item.get("id") or f"t{index + 1}")
        if key in seen_keys:
            key = f"t{index + 1}"
        seen_keys.add(key)

        owner_id = to_int(item.get("owner_id") or item.get("assignee_id"), None)
        if owner_id not in valid_ids:
            candidate_name = item.get("owner_name") or item.get("assignee") or item.get("owner")
            matched = None
            if isinstance(candidate_name, str):
                matched = next(
                    (
                        member
                        for member in valid_members
                        if member["name"] == candidate_name
                        or member["name"] in candidate_name
                        or candidate_name in member["name"]
                    ),
                    None,
                )
            if matched:
                owner_id = matched["user_id"]
            else:
                owner = valid_members[index % len(valid_members)] if valid_members else None
                owner_id = owner["user_id"] if owner else None
        owner_name = next((m["name"] for m in members if m["user_id"] == owner_id), "待认领")

        due = normalize_date_text(
            item.get("due_date") or item.get("deadline") or item.get("end_date"),
            fallback_dates[min(index, len(fallback_dates) - 1)],
        )
        start = normalize_date_text(item.get("start_date") or item.get("start"), due)
        if date.fromisoformat(due) > deadline_date:
            due = deadline_date.isoformat()

        raw_task_id = item.get("task_id")
        if isinstance(raw_task_id, bool) or raw_task_id is None:
            task_id_value = None
        elif isinstance(raw_task_id, int):
            task_id_value = raw_task_id
        elif isinstance(raw_task_id, str) and raw_task_id.strip().isdigit():
            task_id_value = int(raw_task_id.strip())
        else:
            task_id_value = None

        tasks.append(
            {
                "key": key,
                "task_id": task_id_value,
                "title": title[:60],
                "description": str(item.get("description") or item.get("desc") or "")[:500],
                "owner_id": owner_id,
                "owner_name": owner_name,
                "priority": normalize_priority(item.get("priority")),
                "estimated_hours": to_float(item.get("estimated_hours") or item.get("hours"), 3),
                "start_date": start,
                "due_date": due,
                "deliverable": str(item.get("deliverable") or item.get("output") or "")[:120],
                "rubric_refs": [str(x) for x in as_list(item.get("rubric_refs") or item.get("rubric"))][:5],
                "depends_on_keys": [str(x) for x in as_list(item.get("depends_on_keys") or item.get("depends_on"))][:6],
            }
        )

    if len(tasks) < 3:
        return build_plan(spec, members, deadline, now, feedback, revision)

    keys = [t["key"] for t in tasks]
    key_index = {k: i for i, k in enumerate(keys)}
    for task in tasks:
        task["depends_on_keys"] = [
            dep
            for dep in task["depends_on_keys"]
            if dep in key_index and key_index[dep] < key_index[task["key"]]
        ]

    checkpoints: list[dict[str, str]] = []
    for checkpoint in as_list(raw.get("checkpoints"))[:6]:
        if isinstance(checkpoint, dict):
            goal = str(checkpoint.get("goal") or checkpoint.get("milestone") or "").strip()
            date_value = normalize_date_text(checkpoint.get("date"), "") if goal else ""
            if goal:
                checkpoints.append({"date": date_value, "goal": goal[:120]})
        elif isinstance(checkpoint, str) and checkpoint.strip():
            checkpoints.append({"date": "", "goal": checkpoint.strip()[:120]})

    return {
        "summary": str(raw.get("summary") or raw.get("plan_summary") or fallback["summary"])[:400],
        "tasks": tasks,
        "checkpoints": checkpoints or fallback["checkpoints"],
        "risks": [str(x)[:200] for x in as_list(raw.get("risks"))][:6] or fallback["risks"],
        "generated_by": "llm",
        "revision": revision,
    }


# ---------------------------------------------------------------- 巡检
def _task_public(task: Any) -> dict[str, Any]:
    return {
        "id": task.id,
        "title": task.title,
        "status": status_from_progress(task.progress),
        "is_blocked": task.is_blocked,
        "blocked_reason": task.blocked_reason or "",
        "progress": task.progress,
        "owner_id": task.owner_id,
        "owner_name": getattr(task, "owner_name", None),
        "due_date": task.due_date.isoformat() if task.due_date else None,
        "start_date": task.start_date.isoformat() if task.start_date else None,
        "deliverable": task.deliverable,
        "priority": task.priority,
    }


def inspect_health(
    project: Any,
    tasks: list[Any],
    deps_map: dict[int, list[int]],
    files: list[Any],
    members: list[dict[str, Any]],
    now: datetime | None = None,
    reminder_hours: int = 48,
) -> list[dict[str, Any]]:
    now = ensure_utc(now or utcnow())
    reminder_window = timedelta(hours=max(1, reminder_hours))
    findings: list[dict[str, Any]] = []
    task_map = {t.id: t for t in tasks}
    owner_names = {m["user_id"]: m["name"] for m in members}
    material_files = [f for f in files if f.kind in {"material", "submission"}]
    file_task_ids = {f.task_id for f in material_files if f.task_id}
    deadline = ensure_utc(project.deadline)

    if not tasks:
        return [
            {
                "type": "no_plan",
                "severity": "high",
                "message": "项目还没有任务计划，请先生成分工方案。",
                "task_id": None,
            }
        ]

    for task in tasks:
        if task.archived:
            continue
        due = ensure_utc(task.due_date)
        start = ensure_utc(task.start_date)
        owner = owner_names.get(task.owner_id) if task.owner_id else None
        base = {
            "task_id": task.id,
            "task_title": task.title,
            "owner_id": task.owner_id,
            "owner_name": owner,
            "status": status_from_progress(task.progress),
            "is_blocked": task.is_blocked,
            "blocked_reason": task.blocked_reason or "",
            "progress": task.progress,
            "due_date": iso(due),
        }
        done = task.progress >= 100

        if not done and due and due < now:
            findings.append(
                {
                    **base,
                    "type": "overdue",
                    "severity": "high",
                    "message": f"「{task.title}」已逾期 {(now - due).days} 天，当前进度 {task.progress}%。",
                }
            )
        elif not done and due and (due - now) <= reminder_window and task.progress < 70:
            findings.append(
                {
                    **base,
                    "type": "due_soon",
                    "severity": "high" if (due - now) <= timedelta(hours=24) else "medium",
                    "message": f"「{task.title}」将在 {max((due - now).days, 0)} 天内到期，进度仅 {task.progress}%。",
                }
            )

        if task.is_blocked:
            findings.append(
                {
                    **base,
                    "type": "blocked",
                    "severity": "high",
                    "message": (
                        f"「{task.title}」被标记为受阻（进度 {task.progress}%）："
                        f"{task.blocked_reason or '未填写原因'}，需要立即协调。"
                    ),
                }
            )

        unfinished_deps = [
            task_map[dep].title
            for dep in deps_map.get(task.id, [])
            if dep in task_map and task_map[dep].progress < 100
        ]
        if unfinished_deps and not done:
            findings.append(
                {
                    **base,
                    "type": "dependency_blocked",
                    "severity": "high" if due and due < now + reminder_window else "medium",
                    "message": f"「{task.title}」依赖的前置任务未完成：{'、'.join(unfinished_deps[:3])}。",
                }
            )

        if not task.owner_id:
            findings.append(
                {**base, "type": "unassigned", "severity": "medium", "message": f"「{task.title}」还没有负责人。"}
            )

        if not done and start and due and due > start:
            total = (due - start).total_seconds()
            elapsed = (now - start).total_seconds()
            expected = max(0, min(100, round(elapsed / total * 100))) if total > 0 else 0
            if expected - task.progress >= 25:
                findings.append(
                    {
                        **base,
                        "type": "low_progress",
                        "severity": "medium",
                        "expected_progress": expected,
                        "message": f"「{task.title}」按时间应完成约 {expected}%，当前 {task.progress}%。",
                    }
                )

        needs_file = task.deliverable and (
            done or (due and due <= now + reminder_window)
        )
        if needs_file and task.id not in file_task_ids:
            findings.append(
                {
                    **base,
                    "type": "missing_material",
                    "severity": "high" if done else "medium",
                    "message": f"「{task.title}」应交付「{task.deliverable}」，但尚未上传对应材料。",
                }
            )

    if not material_files:
        severity = "high" if deadline and (deadline - now) <= timedelta(days=3) else "medium"
        findings.append(
            {
                "type": "no_materials",
                "severity": severity,
                "task_id": None,
                "message": "项目还没有上传任何交付材料，无法进行最终评审。",
            }
        )

    if deadline and tasks:
        total = len(tasks)
        done = sum(1 for t in tasks if t.progress >= 100)
        remaining_days = (deadline - now).total_seconds() / 86400
        remaining_tasks = total - done
        if remaining_days <= 0 and remaining_tasks:
            findings.append(
                {
                    "type": "deadline_passed",
                    "severity": "high",
                    "task_id": None,
                    "message": f"截止时间已过，仍有 {remaining_tasks} 个任务未完成。",
                }
            )
        elif remaining_days < 3 and remaining_tasks / total > remaining_days / 7:
            findings.append(
                {
                    "type": "deadline_risk",
                    "severity": "high",
                    "task_id": None,
                    "message": f"剩余 {remaining_days:.1f} 天，仍有 {remaining_tasks} 个任务未完成，按期交付风险高。",
                }
            )

    findings.sort(key=lambda f: SEVERITY_ORDER.get(f.get("severity", "low"), 3))
    return findings[:20]


def suggest_adjustments(
    findings: list[dict[str, Any]],
    tasks: list[Any],
    members: list[dict[str, Any]],
    deadline: datetime | None,
    now: datetime | None = None,
) -> dict[str, Any]:
    now = ensure_utc(now or utcnow())
    deadline_date = ensure_utc(deadline).date() if deadline else (now.date() + timedelta(days=7))
    task_map = {t.id: t for t in tasks}
    load = {m["user_id"]: 0.0 for m in _member_list(members)}
    for task in tasks:
        if task.progress < 100 and task.owner_id in load:
            load[task.owner_id] += float(task.estimated_hours or 2)

    adjustments: list[dict[str, Any]] = []
    seen: set[tuple] = set()

    def add(task_id: int | None, action: str, reason: str, message: str, **extra: Any) -> None:
        signature = (task_id, action)
        if signature in seen:
            return
        seen.add(signature)
        adjustments.append(
            {
                "task_id": task_id,
                "action": action,
                "reason": reason,
                "message": message,
                "new_due_date": extra.get("new_due_date"),
                "new_owner_id": extra.get("new_owner_id"),
                "new_priority": extra.get("new_priority"),
            }
        )

    for finding in findings:
        task = task_map.get(finding.get("task_id")) if finding.get("task_id") else None
        ftype = finding.get("type")
        if ftype in {"overdue", "low_progress"} and task:
            target = min(now.date() + timedelta(days=2), deadline_date - timedelta(days=1))
            if target <= now.date():
                target = deadline_date
            add(
                task.id,
                "reschedule",
                finding["message"],
                f"「{task.title}」截止时间调整为 {target.isoformat()}，请优先推进并同步进度。",
                new_due_date=target.isoformat(),
                new_priority="high",
            )
        elif ftype == "due_soon" and task:
            add(
                task.id,
                "remind",
                finding["message"],
                f"提醒：请在 {iso(task.due_date)} 前完成「{task.title}」并更新进度。",
            )
        elif ftype in {"blocked", "dependency_blocked"} and task:
            add(
                task.id,
                "unblock",
                finding["message"],
                f"「{task.title}」存在依赖阻塞，请负责人说明卡点，组长协调资源。",
                new_priority="high",
            )
        elif ftype == "missing_material" and task:
            add(
                task.id,
                "request_upload",
                finding["message"],
                f"请补充上传「{task.deliverable or task.title}」，并关联到任务「{task.title}」。",
            )
        elif ftype == "unassigned" and task:
            owner = _pick_owner(load, members)
            if owner:
                add(
                    task.id,
                    "reassign",
                    finding["message"],
                    f"「{task.title}」改由 {owner['name']} 负责，请确认。",
                    new_owner_id=owner["user_id"],
                )
                load[owner["user_id"]] += float(task.estimated_hours or 2)
        elif ftype == "no_materials":
            add(None, "request_upload", finding["message"], "请各组员尽快上传阶段性材料，便于整合与评审。")
        elif ftype in {"deadline_risk", "deadline_passed"}:
            add(
                None,
                "escalate",
                finding["message"],
                "建议立即召开小组同步会，明确最低可交付版本并砍掉低优先级内容。",
            )

    return {
        "summary": (
            f"共发现 {len(findings)} 个问题，生成 {len(adjustments)} 条调整建议。"
            if findings
            else "看板状态健康，暂无需要调整的事项。"
        ),
        "adjustments": adjustments[:10],
        "escalation": next(
            (f["message"] for f in findings if f.get("type") in {"deadline_passed", "deadline_risk"}), ""
        ),
        "generated_by": "rules",
    }


# ---------------------------------------------------------------- 评审
def _split_paragraphs(text: str) -> list[str]:
    """按空行/小节切分提交稿，便于为评分项定位证据段落。"""
    blocks = [block.strip() for block in re.split(r"\n\s*\n+", text or "") if block.strip()]
    paragraphs: list[str] = []
    for block in blocks:
        if len(block) <= 600:
            paragraphs.append(block)
            continue
        current = ""
        for line in block.split("\n"):
            if current and len(current) + len(line) > 400:
                paragraphs.append(current.strip())
                current = ""
            current += line + "\n"
        if current.strip():
            paragraphs.append(current.strip())
    return paragraphs


def _rubric_tokens(rubric: dict[str, Any]) -> list[str]:
    raw = f"{rubric.get('name', '')} {rubric.get('criteria', '')}"
    tokens = [tok for tok in re.split(r"[\s，。、；:：/（）()【】\[\]]+", raw) if len(tok) >= 2]
    return list(dict.fromkeys(tokens))[:10]


def _best_evidence(
    tokens: list[str],
    paragraphs_by_file: list[tuple[str, list[str]]],
) -> tuple[str, str, int]:
    """返回命中词最多的（文件名, 证据段落, 命中数）。"""
    best_file = ""
    best_paragraph = ""
    best_hits = 0
    for filename, paragraphs in paragraphs_by_file:
        for paragraph in paragraphs:
            hits = sum(1 for token in tokens if token in paragraph)
            if hits > best_hits:
                best_file, best_paragraph, best_hits = filename, paragraph, hits
    return best_file, best_paragraph, best_hits


def review_submission(
    project: Any,
    rubric_items: list[dict[str, Any]],
    tasks: list[Any],
    files: list[Any],
    material_text: str,
    submission_files: list[Any] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    now = ensure_utc(now or utcnow())
    total = len(tasks)
    done = sum(1 for t in tasks if t.progress >= 100)
    completion = done / total if total else 0
    selected = (
        list(submission_files)
        if submission_files is not None
        else [f for f in files if f.kind == "submission"]
    )
    # 只使用本次提交文件的文本作为证据，历史草稿不参与评分。
    text = material_text or "\n\n".join((f.extracted_text or "") for f in selected)
    paragraphs_by_file = [
        (f.filename, _split_paragraphs(f.extracted_text or "")) for f in selected if (f.extracted_text or "").strip()
    ]
    if not paragraphs_by_file and text.strip():
        paragraphs_by_file = [("提交稿", _split_paragraphs(text))]
    evidence_text = text[:30000]

    items: list[dict[str, Any]] = []
    for rubric in rubric_items:
        tokens = _rubric_tokens(rubric)
        hits = sum(1 for token in tokens if token in evidence_text)
        filename, paragraph, paragraph_hits = _best_evidence(tokens, paragraphs_by_file)
        coverage = min(30, hits * 5)
        score = 28 + round(completion * 22) + coverage
        if paragraph:
            score += 8
        if not selected:
            score = min(score, 30)
        if completion < 0.4:
            score = min(score, 65)
        score = max(20, min(95, score))
        items.append(
            {
                "criterion": rubric["name"],
                "weight": rubric["weight"],
                "score": score,
                "file": filename,
                "comment": (
                    f"在「{filename}」中找到 {paragraph_hits} 处相关证据，覆盖较充分。"
                    if paragraph and paragraph_hits >= 2
                    else "提交稿中该维度的可见证据不足，建议补充具体段落。"
                ),
                "evidence": (
                    f"「{filename}」{paragraph[:160]}"
                    if paragraph
                    else "未在本次提交文件中找到对应证据"
                ),
            }
        )

    weight_sum = sum(i["weight"] for i in items) or 1
    total_score = round(sum(i["score"] * i["weight"] for i in items) / weight_sum)

    missing: list[str] = []
    for task in tasks:
        if task.progress < 100:
            missing.append(f"任务未完成：{task.title}（进度 {task.progress}%）")
    if not selected:
        missing.append("尚未选定「本次提交」文件，请在材料页勾选最终提交稿")
    missing.extend(
        f"评分项「{item['criterion']}」在提交稿中缺少证据，请补充对应段落"
        for item in items
        if item["evidence"].startswith("未在")
    )
    if not text.strip():
        missing.append("提交稿无法提取文本内容，建议上传可解析格式或补充说明")

    risks: list[str] = []
    deadline = ensure_utc(project.deadline)
    if deadline and deadline < now:
        risks.append("已超过截止时间，需确认是否还能提交")
    if not selected:
        risks.append("没有可读取的最终提交稿，当前评分不具参考性")
    overdue = [t for t in tasks if t.progress < 100 and ensure_utc(t.due_date) and ensure_utc(t.due_date) < now]
    if overdue:
        risks.append(f"仍有 {len(overdue)} 个任务逾期未完成")

    suggestions = [
        f"优先完成未完成任务：{'、'.join(t.title for t in tasks if t.progress < 100)[:120]}"
        if done < total
        else "全部任务已完成，进入最后的格式与引用检查",
        "按评分项逐个定位到具体文件与段落，补齐缺失证据",
        "确认文件命名、格式、字数与提交方式符合要求",
    ]
    if not selected:
        suggestions.insert(0, "在材料页勾选最终提交稿为「本次提交」")

    verdict = (
        "优秀"
        if total_score >= 88
        else "良好"
        if total_score >= 78
        else "合格"
        if total_score >= 62
        else "需要改进"
    )
    return {
        "status": "scored",
        "total_score": total_score,
        "verdict": verdict,
        "items": items,
        "missing": missing[:10],
        "risks": risks,
        "suggestions": suggestions,
        "stats": {
            "completion_percent": round(completion * 100),
            "done_tasks": done,
            "total_tasks": total,
            "submission_files": len(selected),
        },
        "generated_by": "rules",
        "reviewed_at": iso(now),
    }


# ---------------------------------------------------------------- 聊天兜底
def chat_reply(
    project: Any,
    tasks: list[Any],
    findings: list[dict[str, Any]],
    user_name: str,
    message: str,
) -> str:
    now = utcnow()
    deadline = ensure_utc(project.deadline)
    days_left = max((deadline - now).days, 0) if deadline else None
    done = sum(1 for t in tasks if t.progress >= 100)
    if not tasks:
        return "项目还没有分工计划。先补齐作业要求和组员，然后点击「生成分工方案」，确认后会自动写入看板。"
    if "分工" in message or "计划" in message:
        return (
            f"当前方案共 {len(tasks)} 个任务，已完成 {done} 个。"
            "如需重新拆分或调整负责人，可在「分工确认」页重新生成方案，确认后覆盖旧看板。"
        )
    if "截止" in message or "时间" in message or "进度" in message:
        high = [f for f in findings if f.get("severity") == "high"]
        tip = f"已识别 {len(high)} 个高风险问题：" + "；".join(f["message"] for f in high[:2]) if high else "目前没有高风险问题。"
        return f"距离截止还有 {days_left} 天，任务完成 {done}/{len(tasks)}。{tip} 建议先处理逾期和依赖阻塞的任务。"
    if "评审" in message or "评分" in message or "材料" in message:
        return "材料页可以上传阶段性成果并关联任务；准备提交时到看板点击「按评分标准评审」，系统会给出分项得分和缺项清单。"
    if findings:
        return f"{user_name}，当前最需要关注：{findings[0]['message']} 需要我给出具体调整建议吗？可在看板点击「运行巡检」。"
    return f"{user_name}，看板目前状态正常。可以继续更新进度或上传材料；临近截止时系统会自动巡检并提醒。"
