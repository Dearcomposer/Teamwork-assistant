from __future__ import annotations

import logging

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger

from app.core.config import settings
from app.scheduler.jobs import run_all_checks

logger = logging.getLogger(__name__)
_scheduler: AsyncIOScheduler | None = None


async def _scheduled_job() -> None:
    logger.info("定时巡检开始")
    try:
        results = await run_all_checks("scheduled")
        logger.info("定时巡检完成，检查 %d 个项目", len(results))
    except Exception:  # noqa: BLE001
        logger.exception("定时巡检失败")


def start_scheduler() -> None:
    global _scheduler
    if _scheduler is not None:
        return
    _scheduler = AsyncIOScheduler(timezone="UTC")
    _scheduler.add_job(
        _scheduled_job,
        trigger=IntervalTrigger(minutes=max(settings.scheduler_interval_minutes, 1)),
        id="deadline_patrol",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=300,
    )
    _scheduler.start()
    logger.info("调度器已启动，间隔 %s 分钟", settings.scheduler_interval_minutes)


def shutdown_scheduler() -> None:
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None


def scheduler_status() -> dict:
    if _scheduler is None:
        return {"running": False, "jobs": []}
    jobs = []
    for job in _scheduler.get_jobs():
        jobs.append(
            {
                "id": job.id,
                "next_run_time": job.next_run_time.isoformat() if job.next_run_time else None,
            }
        )
    return {"running": _scheduler.running, "jobs": jobs}


if __name__ == "__main__":
    import asyncio

    from app.core.database import engine, init_db
    from app.core.eventloop import ensure_selector_event_loop_policy

    ensure_selector_event_loop_policy()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    async def _standalone() -> None:
        await init_db()
        logger.info("独立调度器启动，间隔 %s 分钟", settings.scheduler_interval_minutes)
        try:
            while True:
                try:
                    results = await run_all_checks("scheduled")
                    logger.info("巡检完成，检查 %d 个项目", len(results))
                except Exception:  # noqa: BLE001
                    logger.exception("巡检失败，等待下一轮")
                await asyncio.sleep(max(settings.scheduler_interval_minutes, 1) * 60)
        finally:
            await engine.dispose()

    try:
        asyncio.run(_standalone())
    except KeyboardInterrupt:
        pass
