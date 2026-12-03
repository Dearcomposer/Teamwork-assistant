from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timezone
from typing import Any

from app.core.config import settings
from app.services.common import parse_json_object

logger = logging.getLogger(__name__)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class LLMClient:
    """OpenAI 兼容接口的薄封装。

    - 兼容 DeepSeek / OpenAI / 自建网关；
    - JSON 调用失败或格式异常时自动重试一次（第二次关闭 response_format 并强化指令）；
    - 最终失败会记录 last_error，供 /api/system/info 与 /api/system/llm-check 诊断，
      业务节点再回退规则引擎，保证流程不中断。
    """

    def __init__(self) -> None:
        self._client = None
        self.last_error: str | None = None
        self.last_success_at: str | None = None
        self.last_latency_ms: int | None = None
        if settings.llm_api_key:
            try:
                from openai import AsyncOpenAI

                self._client = AsyncOpenAI(
                    api_key=settings.llm_api_key,
                    base_url=settings.llm_base_url or None,
                    timeout=settings.llm_timeout_seconds,
                    max_retries=0,
                )
                logger.info(
                    "LLM 已启用: model=%s base_url=%s",
                    settings.llm_model,
                    settings.llm_base_url or "default",
                )
            except Exception as exc:  # pragma: no cover - 依赖缺失时降级
                logger.warning("LLM 客户端初始化失败，将使用规则引擎: %s", exc)
                self.last_error = f"客户端初始化失败: {exc}"
                self._client = None
        else:
            logger.info("未配置 LLM key，使用规则引擎")

    @property
    def available(self) -> bool:
        return self._client is not None

    def _record_success(self, started: float, usage: Any = None) -> None:
        self.last_error = None
        self.last_success_at = _now()
        self.last_latency_ms = round((time.monotonic() - started) * 1000)
        logger.info(
            "LLM 调用成功 model=%s latency=%sms tokens=%s",
            settings.llm_model,
            self.last_latency_ms,
            getattr(usage, "total_tokens", None),
        )

    def _record_failure(self, exc: Exception | str) -> None:
        self.last_error = str(exc)[:800]
        logger.warning("LLM 调用失败: %s", self.last_error)

    def _extra_body(self) -> dict[str, Any] | None:
        """Qwen3 默认开启 thinking，会显著增加延迟；对 Qwen/阿里云端点显式关闭。"""
        base = (settings.llm_base_url or "").lower()
        is_qwen = (
            "qwen" in settings.llm_model.lower()
            or any(token in base for token in ("aliyuncs.com", "dashscope", "qwen"))
        )
        if is_qwen and not settings.llm_enable_thinking:
            return {"enable_thinking": False}
        return None

    async def complete_text(self, system: str, user: str) -> str | None:
        if not self._client:
            return None
        started = time.monotonic()
        try:
            extra_body = self._extra_body()
            response = await self._client.chat.completions.create(
                model=settings.llm_model,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                temperature=0.3,
                **({"extra_body": extra_body} if extra_body else {}),
            )
            content = (response.choices[0].message.content or "").strip()
            if not content:
                self._record_failure("模型返回空内容")
                return None
            self._record_success(started, getattr(response, "usage", None))
            return content
        except Exception as exc:  # noqa: BLE001
            self._record_failure(exc)
            return None

    async def complete_json(self, system: str, user: str) -> dict[str, Any] | None:
        if not self._client:
            return None

        prompt = user
        for attempt in (1, 2):
            started = time.monotonic()
            try:
                kwargs: dict[str, Any] = {
                    "model": settings.llm_model,
                    "messages": [
                        {"role": "system", "content": system},
                        {"role": "user", "content": prompt},
                    ],
                    "temperature": 0.1 if attempt == 1 else 0,
                }
                if attempt == 1:
                    kwargs["response_format"] = {"type": "json_object"}
                extra_body = self._extra_body()
                if extra_body:
                    kwargs["extra_body"] = extra_body
                response = await self._client.chat.completions.create(**kwargs)
                text = (response.choices[0].message.content or "").strip()
                data = parse_json_object(text)
                if data is not None:
                    self._record_success(started, getattr(response, "usage", None))
                    return data
                self._record_failure(f"第 {attempt} 次返回无法解析为 JSON: {text[:300]}")
            except Exception as exc:  # noqa: BLE001
                self._record_failure(exc)
                message = str(exc).lower()
                if any(token in message for token in ("401", "403", "invalid api key", "authentication", "insufficient")):
                    return None
                if "timed out" in message or "timeout" in message:
                    # 超时重试只会让请求耗时翻倍，直接交给节点回退
                    return None

            if attempt == 1:
                prompt = (
                    prompt
                    + "\n\n再次强调：只输出一个合法 JSON 对象。不要 markdown 代码块，不要解释文字，"
                    "所有字符串使用双引号，不要出现尾随逗号。"
                )
        return None


llm = LLMClient()
