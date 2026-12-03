from __future__ import annotations

import uuid
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models import FileAsset, User
from app.schemas import FileOut
from app.services.common import NotFoundError, ValidationError, file_out


def extract_text(path: Path) -> str:
    suffix = path.suffix.lower()
    try:
        if suffix in {".txt", ".md", ".markdown", ".csv", ".json", ".py", ".html", ".htm"}:
            return path.read_text(encoding="utf-8", errors="ignore")[:200_000]
        if suffix == ".pdf":
            from pypdf import PdfReader

            reader = PdfReader(str(path))
            texts = [page.extract_text() or "" for page in reader.pages[:50]]
            return "\n".join(texts)[:200_000]
        if suffix == ".docx":
            try:
                import docx

                document = docx.Document(str(path))
                return "\n".join(p.text for p in document.paragraphs)[:200_000]
            except Exception:
                return ""
    except Exception:
        return ""
    return ""


async def save_file(
    session: AsyncSession,
    *,
    project_id: int,
    data: bytes,
    filename: str,
    content_type: str,
    kind: str,
    uploader_id: int | None,
    task_id: int | None = None,
) -> FileOut:
    safe_name = Path(filename or "upload.bin").name
    if not safe_name:
        raise ValidationError("文件名不合法")
    if kind not in {"requirement", "material", "submission", "attachment"}:
        raise ValidationError("文件类型不合法")

    project_dir = settings.upload_path / str(project_id)
    project_dir.mkdir(parents=True, exist_ok=True)
    stored_name = f"{uuid.uuid4().hex[:10]}_{safe_name}"
    stored_path = project_dir / stored_name
    stored_path.write_bytes(data)

    extracted = extract_text(stored_path) if kind in {"requirement", "material", "submission"} else ""
    asset = FileAsset(
        project_id=project_id,
        uploader_id=uploader_id,
        task_id=task_id,
        kind=kind,
        filename=safe_name,
        content_type=content_type or "application/octet-stream",
        size_bytes=len(data),
        stored_path=str(stored_path),
        extracted_text=extracted,
    )
    session.add(asset)
    await session.commit()
    await session.refresh(asset)
    uploader = await session.get(User, uploader_id) if uploader_id else None
    return file_out(asset, uploader.name if uploader else None)


async def list_files(session: AsyncSession, project_id: int, kind: str | None = None) -> list[FileOut]:
    stmt = select(FileAsset).where(FileAsset.project_id == project_id)
    if kind:
        stmt = stmt.where(FileAsset.kind == kind)
    files = (await session.execute(stmt.order_by(FileAsset.created_at.desc()))).scalars().all()
    users = {u.id: u for u in (await session.execute(select(User))).scalars().all()}
    return [file_out(f, users[f.uploader_id].name if f.uploader_id in users else None) for f in files]


async def get_file(session: AsyncSession, file_id: int) -> FileAsset:
    asset = await session.get(FileAsset, file_id)
    if not asset:
        raise NotFoundError(f"文件 {file_id} 不存在")
    if not Path(asset.stored_path).exists():
        raise NotFoundError("文件已丢失，请重新上传")
    return asset


async def delete_file(session: AsyncSession, file_id: int) -> None:
    asset = await get_file(session, file_id)
    Path(asset.stored_path).unlink(missing_ok=True)
    await session.delete(asset)
    await session.commit()


async def requirement_corpus(session: AsyncSession, project_id: int) -> str:
    rows = (
        await session.execute(
            select(FileAsset).where(
                FileAsset.project_id == project_id,
                FileAsset.kind == "requirement",
                FileAsset.extracted_text != "",
            )
        )
    ).scalars().all()
    return "\n\n".join(f"[{r.filename}]\n{r.extracted_text}" for r in rows)


def select_submission_files(
    files: list[FileAsset],
    submission_file_ids: list[int] | None,
    selection_configured: bool = False,
) -> list[FileAsset]:
    """确定评审使用的提交文件集合。

    - selection_configured=True：队长设置过清单，完全以清单位准；清空后就是空集合。
    - selection_configured=False：从未设置过，才兼容旧的 kind=submission 文件。
    """
    ids = [int(item) for item in (submission_file_ids or [])]
    if selection_configured or ids:
        wanted = set(ids)
        return [file for file in files if file.id in wanted]
    return [file for file in files if file.kind == "submission"]


def readable_submission_files(files: list[FileAsset]) -> list[FileAsset]:
    return [file for file in files if (file.extracted_text or "").strip()]


def _allocate_budget(lengths: list[int], total_chars: int) -> list[int]:
    """在总预算内为每份文件公平分配正文字数。

    先按文件数均分额度，再用水位法把剩余预算分给仍需更多内容的文件，
    避免先拼接的长文件把后面的文件整体挤掉。
    """
    allocations = [0] * len(lengths)
    remaining = max(0, total_chars)
    active = [index for index, length in enumerate(lengths) if length > 0]
    while remaining > 0 and active:
        share = max(1, remaining // len(active))
        progressed = False
        for index in list(active):
            need = lengths[index] - allocations[index]
            add = min(need, share, remaining)
            if add > 0:
                allocations[index] += add
                remaining -= add
                progressed = True
            if allocations[index] >= lengths[index]:
                active.remove(index)
            if remaining <= 0:
                break
        if not progressed:
            break
    return allocations


def submission_digest(
    files: list[FileAsset],
    per_file_chars: int = 12_000,
    total_chars: int = 30_000,
) -> tuple[str, list[dict]]:
    """拼接本次提交正文，并返回每份文件的读取情况。

    读取状态：full=已完整读取，partial=部分读取，unreadable=无法读取。
    """
    texts = [((file.extracted_text or "").strip()) for file in files]
    caps = [min(len(text), max(0, per_file_chars)) for text in texts]
    allocations = _allocate_budget(caps, total_chars)
    parts: list[str] = []
    entries: list[dict] = []
    for file, text, allocation in zip(files, texts, allocations):
        if not text:
            entries.append(
                {
                    "id": file.id,
                    "filename": file.filename,
                    "read_status": "unreadable",
                    "included_chars": 0,
                    "total_chars": 0,
                }
            )
            continue
        included = text[:allocation]
        status = "full" if allocation >= len(text) else "partial"
        entries.append(
            {
                "id": file.id,
                "filename": file.filename,
                "read_status": status,
                "included_chars": len(included),
                "total_chars": len(text),
            }
        )
        if not included:
            continue
        note = "\n（内容较长，仅读取前 %d 字）" % len(included) if status == "partial" else ""
        parts.append(f"[文件：{file.filename}]\n{included}{note}")
    return "\n\n".join(parts), entries


