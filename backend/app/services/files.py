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


def select_submission_files(files: list[FileAsset], submission_file_ids: list[int] | None) -> list[FileAsset]:
    """确定评审使用的提交文件集合。

    优先使用队长选定的文件；未选择时兼容旧的 kind=submission 文件。
    """
    ids = [int(item) for item in (submission_file_ids or [])]
    if ids:
        wanted = set(ids)
        return [file for file in files if file.id in wanted]
    return [file for file in files if file.kind == "submission"]


def readable_submission_files(files: list[FileAsset]) -> list[FileAsset]:
    return [file for file in files if (file.extracted_text or "").strip()]


def submission_corpus(
    files: list[FileAsset],
    per_file_chars: int = 12_000,
    total_chars: int = 30_000,
) -> str:
    """只拼接本次提交文件，并按文件限额，避免长草稿挤掉最终稿。"""
    parts: list[str] = []
    used = 0
    for file in files:
        text = (file.extracted_text or "").strip()
        if not text:
            continue
        part = f"[文件：{file.filename}]\n{text[:per_file_chars]}"
        if parts and used + len(part) > total_chars:
            break
        parts.append(part)
        used += len(part)
    return "\n\n".join(parts)


