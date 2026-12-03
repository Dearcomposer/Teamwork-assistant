from __future__ import annotations

import logging
import uuid

from langgraph.types import Command
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.checkpointer import checkpointer_manager
from app.agents.graphs import GRAPH_BUILDERS
from app.agents.nodes.common import extract_interrupt, sanitize_state
from app.models import AgentRun, Project
from app.services.common import NotFoundError, ServiceError, ValidationError
from app.services.projects import get_project

logger = logging.getLogger(__name__)


class GraphExecutionError(ServiceError):
    pass


class AgentOrchestrator:
    def __init__(self) -> None:
        self._graphs: dict[str, object] = {}

    def graph(self, name: str):
        if not checkpointer_manager.saver:
            raise ServiceError("检查点存储尚未初始化")
        if name not in GRAPH_BUILDERS:
            raise ValidationError(f"未知的 Agent 图: {name}")
        if name not in self._graphs:
            self._graphs[name] = GRAPH_BUILDERS[name](checkpointer_manager.saver)
        return self._graphs[name]

    async def start(
        self,
        session: AsyncSession,
        *,
        project_id: int,
        graph_name: str,
        user_id: int | None = None,
    ) -> AgentRun:
        project = await get_project(session, project_id)
        has_requirement_file = False
        if graph_name == "planning":
            from sqlalchemy import func

            from app.models import FileAsset

            has_requirement_file = bool(
                (
                    await session.execute(
                        select(func.count(FileAsset.id)).where(
                            FileAsset.project_id == project.id, FileAsset.kind == "requirement"
                        )
                    )
                ).scalar_one()
            )
        self._validate(project, graph_name, has_requirement_file)

        thread_id = uuid.uuid4().hex
        run = AgentRun(
            project_id=project.id,
            thread_id=thread_id,
            graph=graph_name,
            status="running",
            state={},
            requested_by=user_id,
        )
        session.add(run)
        await session.commit()
        await session.refresh(run)

        initial_state = {
            "project_id": project.id,
            "run_id": run.id,
            "thread_id": thread_id,
            "requested_by": user_id,
            "revision": 0,
        }
        config = {"configurable": {"thread_id": thread_id}}
        graph = self.graph(graph_name)

        try:
            result = await graph.ainvoke(initial_state, config)
            snapshot = await graph.aget_state(config)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Agent 运行失败: %s", exc)
            run.status = "failed"
            run.error = str(exc)[:2000]
            await session.commit()
            raise GraphExecutionError(f"Agent 运行失败：{exc}") from exc

        await self._sync_run(session, run, result, snapshot)
        return run

    async def resume(
        self,
        session: AsyncSession,
        *,
        run_id: int,
        payload: dict,
    ) -> AgentRun:
        run = await session.get(AgentRun, run_id)
        if not run:
            raise NotFoundError(f"运行记录 {run_id} 不存在")
        if run.status != "waiting_confirmation":
            raise ValidationError("该运行当前不在等待人工确认状态，无法恢复")

        graph = self.graph(run.graph)
        config = {"configurable": {"thread_id": run.thread_id}}
        run.status = "running"
        await session.commit()

        try:
            result = await graph.ainvoke(Command(resume=payload), config)
            snapshot = await graph.aget_state(config)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Agent 恢复失败: %s", exc)
            run.status = "failed"
            run.error = str(exc)[:2000]
            await session.commit()
            raise GraphExecutionError(f"Agent 恢复失败：{exc}") from exc

        await self._sync_run(session, run, result, snapshot)
        return run

    async def _sync_run(self, session: AsyncSession, run: AgentRun, result, snapshot) -> None:
        interrupt = extract_interrupt(result, snapshot)
        run.state = sanitize_state(result if isinstance(result, dict) else {})
        if interrupt:
            run.status = "waiting_confirmation"
            run.interrupt = interrupt
            run.result = None
        else:
            run.status = "completed"
            run.interrupt = None
            run.result = (result or {}).get("result") if isinstance(result, dict) else None
        await session.commit()
        await session.refresh(run)

    async def get_run(self, session: AsyncSession, run_id: int) -> AgentRun:
        run = await session.get(AgentRun, run_id)
        if not run:
            raise NotFoundError(f"运行记录 {run_id} 不存在")
        return run

    async def latest_run(self, session: AsyncSession, project_id: int, graph: str | None = None) -> AgentRun | None:
        stmt = select(AgentRun).where(AgentRun.project_id == project_id)
        if graph:
            stmt = stmt.where(AgentRun.graph == graph)
        return (
            await session.execute(stmt.order_by(AgentRun.created_at.desc()).limit(1))
        ).scalars().first()

    async def list_runs(self, session: AsyncSession, project_id: int, limit: int = 20) -> list[AgentRun]:
        rows = (
            await session.execute(
                select(AgentRun)
                .where(AgentRun.project_id == project_id)
                .order_by(AgentRun.created_at.desc())
                .limit(limit)
            )
        ).scalars().all()
        return list(rows)

    def _validate(self, project: Project, graph_name: str, has_requirement_file: bool = False) -> None:
        if graph_name == "planning":
            if not project.members:
                raise ValidationError("请先为项目添加组员，再进行分工")
            if not (project.requirement_text.strip() or project.rubric_text.strip() or has_requirement_file):
                raise ValidationError("请先填写作业要求或评分标准（也可上传要求文件）")
        elif graph_name == "monitoring":
            if not project.members:
                raise ValidationError("项目还没有组员")
        elif graph_name != "review":
            raise ValidationError(f"未知的 Agent 图: {graph_name}")


orchestrator = AgentOrchestrator()
