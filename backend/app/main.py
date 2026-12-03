from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.agents.checkpointer import checkpointer_manager
from app.agents.orchestrator import GraphExecutionError
from app.api.router import api_router
from app.core.config import settings
from app.core.database import engine, init_db
from app.scheduler.worker import shutdown_scheduler, start_scheduler
from app.seed import seed_demo_data
from app.services.common import ForbiddenError, NotFoundError, ServiceError, ValidationError

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    await seed_demo_data()
    await checkpointer_manager.start()
    if settings.scheduler_enabled:
        start_scheduler()
    yield
    shutdown_scheduler()
    await checkpointer_manager.stop()
    await engine.dispose()


app = FastAPI(title=settings.app_name, version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    # 本项目用 Authorization: Bearer 鉴权，不依赖 Cookie；
    # 通配来源时关闭凭据，避免 Starlette 把 "*" 反射成任意 Origin。
    allow_credentials="*" not in settings.cors_origin_list,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(NotFoundError)
async def not_found_handler(request: Request, exc: NotFoundError):
    return JSONResponse(status_code=404, content={"detail": str(exc)})


@app.exception_handler(ValidationError)
async def validation_handler(request: Request, exc: ValidationError):
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(ForbiddenError)
async def forbidden_handler(request: Request, exc: ForbiddenError):
    return JSONResponse(status_code=403, content={"detail": str(exc)})


@app.exception_handler(GraphExecutionError)
async def graph_error_handler(request: Request, exc: GraphExecutionError):
    return JSONResponse(status_code=500, content={"detail": str(exc)})


@app.exception_handler(ServiceError)
async def service_error_handler(request: Request, exc: ServiceError):
    return JSONResponse(status_code=400, content={"detail": str(exc)})


app.include_router(api_router, prefix=settings.api_prefix)


@app.get("/")
async def root():
    return {
        "app": settings.app_name,
        "docs": "/docs",
        "api": settings.api_prefix,
        "frontend": "请运行 frontend: npm run dev",
    }
