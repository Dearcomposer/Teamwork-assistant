from __future__ import annotations

from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import current_user
from app.core.database import get_session
from app.models import Task, User
from app.schemas import FileOut
from app.services import files as file_service
from app.services import projects as project_service
from app.services.access import ensure_member, is_lead
from app.services.common import ForbiddenError, ValidationError

router = APIRouter(tags=["files"])

MAX_UPLOAD_BYTES = 25 * 1024 * 1024


@router.post("/projects/{project_id}/files", response_model=FileOut, status_code=201)
async def upload_file(
    project_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
    file: Annotated[UploadFile, File(...)],
    kind: Annotated[str, Form()] = "material",
    task_id: Annotated[int | None, Form()] = None,
):
    project = await project_service.get_project(session, project_id)
    ensure_member(project, user.id, "上传材料")

    lead = is_lead(project, user.id)
    task: Task | None = None
    if task_id is not None:
        task = await session.get(Task, task_id)
        if not task or task.archived or task.project_id != project_id:
            raise ValidationError(f"任务 {task_id} 不属于该项目")
    if not lead:
        if kind not in {"material", "attachment"}:
            raise ForbiddenError("普通成员只能上传阶段材料或附件，作业要求与最终提交由队长上传")
        if task is None:
            raise ForbiddenError("普通成员上传材料时必须关联自己负责的任务")
        if task.owner_id != user.id:
            raise ForbiddenError("只能上传与自己负责的任务相关的材料")

    data = await file.read()
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="文件超过 25MB 限制")
    return await file_service.save_file(
        session,
        project_id=project_id,
        data=data,
        filename=file.filename or "upload.bin",
        content_type=file.content_type or "application/octet-stream",
        kind=kind,
        uploader_id=user.id,
        task_id=task_id,
    )


@router.get("/projects/{project_id}/files", response_model=list[FileOut])
async def list_files(
    project_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
    kind: str | None = None,
):
    project = await project_service.get_project(session, project_id)
    ensure_member(project, user.id, "查看材料")
    return await file_service.list_files(session, project_id, kind)


@router.get("/projects/{project_id}/submission/export")
async def export_submission(
    project_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
):
    project = await project_service.get_project(session, project_id)
    ensure_member(project, user.id, "导出本次提交")
    content, filename = await file_service.submission_package(session, project)
    return Response(
        content=content,
        media_type="application/zip",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}",
        },
    )


@router.get("/files/{file_id}/download")
async def download_file(
    file_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
):
    asset = await file_service.get_file(session, file_id)
    project = await project_service.get_project(session, asset.project_id)
    ensure_member(project, user.id, "下载材料")
    return FileResponse(asset.stored_path, filename=asset.filename, media_type=asset.content_type)


@router.delete("/files/{file_id}", status_code=204)
async def delete_file(
    file_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
):
    asset = await file_service.get_file(session, file_id)
    project = await project_service.get_project(session, asset.project_id)
    ensure_member(project, user.id, "删除材料")
    if asset.uploader_id != user.id and not is_lead(project, user.id):
        raise ForbiddenError("只有上传者本人或项目队长可以删除该文件")
    await file_service.delete_file(session, file_id)
    # 删除文件后同步移出「本次提交」，避免留下失效的文件 ID。
    if asset.id in (project.submission_file_ids or []):
        project.submission_file_ids = [item for item in project.submission_file_ids if item != asset.id]
        await session.commit()
    return None
