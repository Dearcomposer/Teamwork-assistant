from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Task, TaskDependency
from app.services.common import ValidationError


async def validate_project_dependencies(session: AsyncSession, project_id: int) -> None:
    """项目级依赖校验：检查当前活跃任务之间是否存在自依赖或循环。

    手动批量保存、单任务 PATCH、Agent 发布方案都调用这一函数，
    报错会给出完整循环链路，例如「报告定稿 → 幻灯片完成 → 报告定稿」。
    """
    tasks = list(
        (
            await session.execute(
                select(Task).where(Task.project_id == project_id, Task.archived.is_(False))
            )
        ).scalars().all()
    )
    if not tasks:
        return
    titles = {task.id: task.title for task in tasks}
    active_ids = set(titles)
    rows = (
        await session.execute(
            select(TaskDependency).where(TaskDependency.task_id.in_(list(active_ids)))
        )
    ).scalars().all()

    graph: dict[int, list[int]] = {task_id: [] for task_id in active_ids}
    for dep in rows:
        if dep.depends_on_id in active_ids:
            graph[dep.task_id].append(dep.depends_on_id)

    for task_id, deps in graph.items():
        if task_id in deps:
            raise ValidationError(f"任务不能依赖自己：「{titles[task_id]}」")

    color = {task_id: 0 for task_id in graph}  # 0 未访问 / 1 路径中 / 2 已完成
    for start in graph:
        if color[start]:
            continue
        color[start] = 1
        path = [start]
        stack = [(start, iter(graph[start]))]
        while stack:
            node, children = stack[-1]
            advanced = False
            for child in children:
                if color[child] == 0:
                    color[child] = 1
                    path.append(child)
                    stack.append((child, iter(graph[child])))
                    advanced = True
                    break
                if color[child] == 1:
                    cycle = path[path.index(child):] + [child]
                    chain = " → ".join(titles.get(item, f"任务 {item}") for item in cycle)
                    raise ValidationError(f"任务依赖形成循环：{chain}")
            if not advanced:
                color[node] = 2
                stack.pop()
                path.pop()
