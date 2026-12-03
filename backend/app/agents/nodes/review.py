from __future__ import annotations

import json
import logging
from typing import Any

from sqlalchemy import select

from app.agents import heuristics
from app.agents.llm import llm
from app.agents.nodes.common import as_list, date_text, to_float
from app.agents.nodes.monitoring import _load_board
from app.agents.prompts.review import REVIEW_SYSTEM, REVIEW_USER_TEMPLATE
from app.agents.state import ReviewState
from app.core.database import SessionLocal
from app.models import ChangeLog
from app.services import files as file_service
from app.services import messages as message_service
from app.services import projects as project_service
from app.services.common import ensure_utc, status_from_progress, utcnow

logger = logging.getLogger(__name__)


def normalize_review(raw: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    if isinstance(raw.get("review"), dict) and not raw.get("items"):
        raw = raw["review"]
    items: list[dict[str, Any]] = []
    for entry in as_list(raw.get("items"))[:10]:
        if not isinstance(entry, dict):
            continue
        criterion = str(entry.get("criterion") or entry.get("name") or entry.get("dimension") or "").strip()
        if not criterion:
            continue
        weight = max(0.0, to_float(entry.get("weight") or entry.get("percentage"), 0))
        score = max(0, min(100, round(to_float(entry.get("score") or entry.get("points"), 0))))
        items.append(
            {
                "criterion": criterion[:60],
                "weight": weight or 20,
                "score": score,
                "comment": str(entry.get("comment") or entry.get("reason") or "")[:400],
                "file": str(entry.get("file") or entry.get("filename") or entry.get("source") or "")[:200],
                "evidence": str(entry.get("evidence") or entry.get("quote") or "")[:300],
            }
        )
    if not items:
        return None
    weight_sum = sum(i["weight"] for i in items) or 1
    weighted = round(sum(i["score"] * i["weight"] for i in items) / weight_sum)
    total_score = max(0, min(100, round(to_float(raw.get("total_score") or raw.get("score"), weighted))))
    verdict = raw.get("verdict")
    if verdict not in {"优秀", "良好", "合格", "需要改进"}:
        verdict = (
            "优秀" if total_score >= 88 else "良好" if total_score >= 78 else "合格" if total_score >= 62 else "需要改进"
        )
    return {
        "total_score": total_score,
        "verdict": verdict,
        "items": items,
        "missing": [str(x) for x in as_list(raw.get("missing"))][:10],
        "risks": [str(x) for x in as_list(raw.get("risks"))][:8],
        "suggestions": [str(x) for x in as_list(raw.get("suggestions"))][:8],
        "generated_by": "llm",
    }


def _submission_snapshot(selected: list[Any], digest: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    readable = file_service.readable_submission_files(selected)
    digest_map = {entry["id"]: entry for entry in (digest or [])}
    return {
        "file_ids": [file.id for file in selected],
        "files": [
            {
                "id": file.id,
                "filename": file.filename,
                "kind": file.kind,
                "readable": bool((file.extracted_text or "").strip()),
                "read_status": digest_map.get(file.id, {}).get(
                    "read_status", "full" if (file.extracted_text or "").strip() else "unreadable"
                ),
                "included_chars": digest_map.get(file.id, {}).get(
                    "included_chars", len((file.extracted_text or "").strip())
                ),
                "total_chars": digest_map.get(file.id, {}).get(
                    "total_chars", len((file.extracted_text or "").strip())
                ),
            }
            for file in selected
        ],
        "readable_count": len(readable),
        "has_readable_submission": bool(readable),
    }


def _pending_materials_review(
    project: Any,
    rubric_items: list[dict[str, Any]],
    selected: list[Any],
) -> dict[str, Any]:
    """缺少可读取提交稿时只返回待补材料，不产出任何分数。"""
    missing: list[str] = []
    if not selected:
        missing.append("尚未选定「本次提交」文件：请在材料页勾选最终提交稿")
    for file in selected:
        if not (file.extracted_text or "").strip():
            missing.append(f"提交文件「{file.filename}」无法提取文本，请上传 txt / md / pdf / docx 等可解析格式")
    _, digest = file_service.submission_digest(selected)
    return {
        "status": "pending_materials",
        "total_score": None,
        "verdict": "待补材料",
        "items": [],
        "missing": missing[:10],
        "risks": ["缺少可读取的最终提交稿，暂不评分"],
        "suggestions": [
            "在材料页把最终提交稿勾选为「本次提交」",
            "确保提交稿是 txt / md / pdf / docx 等可提取文本的格式",
        ],
        "submission": _submission_snapshot(selected, digest),
        "rubric": rubric_items,
        "generated_by": "rules",
        "reviewed_at": utcnow().isoformat(),
        "deadline": ensure_utc(project.deadline).isoformat() if project.deadline else None,
    }


async def collect_submission(state: ReviewState) -> dict[str, Any]:
    async with SessionLocal() as session:
        project, tasks, _deps, _deps_map, files, members = await _load_board(session, state["project_id"])
        selected = file_service.select_submission_files(
            files, project.submission_file_ids, project.submission_selection_set
        )
        submission_text, digest = file_service.submission_digest(selected)
        rubric_items = heuristics.parse_rubric(project.rubric_text or "")
        snapshot = {
            "project": {
                "id": project.id,
                "title": project.title,
                "course": project.course,
                "deadline": date_text(project.deadline),
                "rubric_text": project.rubric_text,
            },
            "members": members,
            "rubric_items": rubric_items,
            "tasks": [
                {
                    "id": t.id,
                    "title": t.title,
                    "status": status_from_progress(t.progress),
                    "is_blocked": t.is_blocked,
                    "blocked_reason": t.blocked_reason or "",
                    "progress": t.progress,
                    "deliverable": t.deliverable,
                    "owner_id": t.owner_id,
                }
                for t in tasks
            ],
            "files": [
                {"id": f.id, "filename": f.filename, "kind": f.kind, "has_text": bool(f.extracted_text)}
                for f in files
            ],
            "submission": _submission_snapshot(selected, digest),
            "material_text": submission_text,
        }
        return {"snapshot": snapshot}


async def rubric_review(state: ReviewState) -> dict[str, Any]:
    async with SessionLocal() as session:
        project, tasks, _deps, _deps_map, files, members = await _load_board(session, state["project_id"])
        rubric_items = heuristics.parse_rubric(project.rubric_text or "")
        selected = file_service.select_submission_files(
            files, project.submission_file_ids, project.submission_selection_set
        )
        readable = file_service.readable_submission_files(selected)

        # 没有可读取的提交稿时只提示待补材料，不给出任何预估分。
        if not readable:
            return {"review": _pending_materials_review(project, rubric_items, selected)}

        submission_text, digest = file_service.submission_digest(selected)
        fallback = heuristics.review_submission(
            project, rubric_items, tasks, files, submission_text, submission_files=readable
        )

        review = None
        raw = None
        if llm.available:
            owner_names = {m["user_id"]: m["name"] for m in members}
            tasks_text = "\n".join(
                f"- {t.title} | 进度 {t.progress}%"
                + (f"（受阻：{t.blocked_reason or '未填原因'}）" if t.is_blocked else "")
                + f" | 负责人={owner_names.get(t.owner_id, '未分配')} | 交付物={t.deliverable or '无'}"
                for t in tasks
            )
            files_text = "\n".join(
                f"- {f.filename}（{f.kind}，{f.size_bytes // 1024} KB，文本可提取）" for f in readable
            )
            raw = await llm.complete_json(
                REVIEW_SYSTEM,
                REVIEW_USER_TEMPLATE.format(
                    title=project.title,
                    course=project.course or "未填写",
                    deadline=date_text(project.deadline),
                    rubric_text=project.rubric_text or "（使用默认评分模板）",
                    tasks=tasks_text,
                    files=files_text,
                    materials=submission_text[:30000] or "（提交稿无法提取文本）",
                ),
            )
            review = normalize_review(raw)
            if review is None:
                logger.warning(
                    "评审 LLM 输出未通过校验，回退规则引擎。raw=%s",
                    json.dumps(raw, ensure_ascii=False)[:1500] if raw else llm.last_error,
                )

        review = review or fallback
        review["status"] = "scored"
        review["submission"] = _submission_snapshot(selected, digest)
        review["rubric"] = rubric_items
        review["reviewed_at"] = utcnow().isoformat()
        review["deadline"] = ensure_utc(project.deadline).isoformat() if project.deadline else None
        return {"review": review}


async def persist_review(state: ReviewState) -> dict[str, Any]:
    review = state.get("review") or {}
    async with SessionLocal() as session:
        project = await project_service.get_project(session, state["project_id"])
        project.status = "review"
        session.add(
            ChangeLog(
                project_id=project.id,
                actor_type="agent",
                action="rubric_review_completed",
                payload={
                    "run_id": state.get("run_id"),
                    "total_score": review.get("total_score"),
                    "verdict": review.get("verdict"),
                },
            )
        )
        pending = review.get("status") == "pending_materials"
        if pending:
            content = "本次提交暂无可读取的提交稿，已暂停评分，请先补齐材料并在材料页选定「本次提交」文件。"
        else:
            content = (
                f"已按评分标准完成交付检查：预估 {review.get('total_score', '--')} 分，"
                f"结论「{review.get('verdict', '待评估')}」。"
                + (f" 共 {len(review.get('missing') or [])} 项缺失需要补齐。" if review.get("missing") else "")
            )
        await message_service.add_message(
            session,
            project_id=project.id,
            content=content,
            sender_type="agent",
            meta={"kind": "rubric_review", "run_id": state.get("run_id"), "review": review},
        )
        await session.commit()
    return {"result": {"review": review}}
