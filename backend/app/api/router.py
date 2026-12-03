from fastapi import APIRouter

from app.api.routes import agent, auth, files, messages, projects, system, tasks, users

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(system.router)
api_router.include_router(users.router)
api_router.include_router(projects.router)
api_router.include_router(tasks.router)
api_router.include_router(files.router)
api_router.include_router(messages.router)
api_router.include_router(agent.router)
