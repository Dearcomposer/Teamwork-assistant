from __future__ import annotations

import logging
import os
import secrets
from functools import lru_cache
from pathlib import Path

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parents[2]
LOCAL_PG_URI_FILE = BASE_DIR / "data" / "pg.uri"

# 开发占位值：一旦出现在配置中，视为“未设置”，改为进程级临时随机密钥并告警。
_WEAK_JWT_SECRETS = {
    "",
    "change-me-to-a-random-secret",
    "groupwork-dev-secret-change-me",
    "groupwork-local-dev-secret-please-change-in-production",
}


class Settings(BaseSettings):
    """应用配置，全部从环境变量 / backend/.env 读取。"""

    app_name: str = "小组作业助手 GroupWork Assistant"
    api_prefix: str = "/api"

    # 唯一支持的数据库：PostgreSQL。
    # 未显式配置时读取 backend/data/pg.uri（由 scripts/local_pg.py 写入），
    # 两者都没有则直接报错，绝不退回 SQLite。
    database_url: str = ""
    upload_dir: str = "./data/uploads"

    # 登录与 JWT
    jwt_secret: str = ""
    jwt_expire_minutes: int = 720
    demo_password: str = "groupwork123"

    # LLM（OpenAI 兼容接口）。未配置 key 时自动降级为确定性规则引擎，保证离线可跑。
    # 兼容 LLM_API_KEY / DEEPSEEK_API_KEY / OPENAI_API_KEY。
    llm_api_key: str | None = (
        os.getenv("LLM_API_KEY") or os.getenv("DEEPSEEK_API_KEY") or os.getenv("OPENAI_API_KEY")
    )
    llm_base_url: str | None = None
    llm_model: str = os.getenv("LLM_MODEL") or "gpt-4o-mini"
    llm_timeout_seconds: float = 120.0
    # Qwen3 系列默认开启 thinking，结构化任务会慢 3-5 倍；默认关闭（仅 Qwen/阿里云端点生效）
    llm_enable_thinking: bool = False

    cors_origins: str = "http://127.0.0.1:5173,http://localhost:5173"
    scheduler_enabled: bool = True
    scheduler_interval_minutes: int = 60
    reminder_hours_before_due: int = 48
    seed_demo: bool = True

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    @model_validator(mode="after")
    def _ensure_jwt_secret(self) -> "Settings":
        """JWT 密钥缺失或仍是占位值时，生成进程级临时密钥并明确告警。"""
        secret = (self.jwt_secret or "").strip()
        if secret in _WEAK_JWT_SECRETS:
            self.jwt_secret = secrets.token_urlsafe(48)
            logger.warning(
                "JWT_SECRET 未配置或仍是占位值，已生成临时随机密钥；进程重启后所有登录态失效。"
                "公开部署前必须在 backend/.env 中设置随机长字符串"
                '（python -c "import secrets; print(secrets.token_hex(32))"）。'
            )
        return self

    @model_validator(mode="after")
    def _resolve_database_url(self) -> "Settings":
        """确定 PostgreSQL 连接串：显式配置 > 本地 pg.uri 文件 > 明确报错。"""
        url = (self.database_url or "").strip()
        if not url and LOCAL_PG_URI_FILE.exists():
            url = LOCAL_PG_URI_FILE.read_text(encoding="utf-8").strip()

        if not url:
            raise ValueError(
                "未找到 PostgreSQL 配置。请设置环境变量 DATABASE_URL（例如 "
                "postgresql+psycopg://groupwork:groupwork@127.0.0.1:5432/groupwork），"
                "或先运行 scripts/local_pg.py 启动本地 PostgreSQL 并生成 data/pg.uri。"
                "本项目已不再支持 SQLite。"
            )

        if url.startswith("sqlite"):
            raise ValueError("本项目仅支持 PostgreSQL，请把 DATABASE_URL 改为 postgresql+psycopg://...")
        if url.startswith("postgres://"):
            url = "postgresql+psycopg://" + url[len("postgres://") :]
        elif url.startswith("postgresql://"):
            url = "postgresql+psycopg://" + url[len("postgresql://") :]
        if not url.startswith("postgresql+psycopg://"):
            raise ValueError(
                "DATABASE_URL 必须使用 PostgreSQL 驱动，格式：postgresql+psycopg://user:password@host:port/db"
            )
        self.database_url = url
        return self

    @model_validator(mode="after")
    def _infer_llm_provider(self) -> "Settings":
        """仅配置了 DEEPSEEK_API_KEY 时，自动补全 DeepSeek 的 base_url 与默认模型。"""
        deepseek_key = os.getenv("DEEPSEEK_API_KEY")
        generic_key = os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY")
        if self.llm_api_key and deepseek_key and not generic_key:
            if not self.llm_base_url:
                self.llm_base_url = "https://api.deepseek.com"
            if self.llm_model in {"", "gpt-4o-mini"}:
                self.llm_model = os.getenv("LLM_MODEL") or "deepseek-chat"
        return self

    @property
    def upload_path(self) -> Path:
        return (BASE_DIR / self.upload_dir).resolve() if not Path(self.upload_dir).is_absolute() else Path(self.upload_dir)

    @property
    def sqlalchemy_url(self) -> str:
        return self.database_url

    @property
    def psycopg_dsn(self) -> str:
        """LangGraph / psycopg 直接使用的 DSN（去掉 SQLAlchemy 驱动前缀）。"""
        return self.database_url.replace("postgresql+psycopg://", "postgresql://", 1)

    @property
    def is_postgres(self) -> bool:
        return self.sqlalchemy_url.startswith("postgresql")

    @property
    def cors_origin_list(self) -> list[str]:
        if self.cors_origins.strip() == "*":
            return ["*"]
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
