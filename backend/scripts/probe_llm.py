import asyncio
import time

from openai import AsyncOpenAI

from app.core.config import settings

PROMPT = """请输出一个 JSON 对象，包含 7 个任务，字段：
tasks: [{key,title,description,owner_id,owner_name,priority,estimated_hours,start_date,due_date,deliverable,rubric_refs,depends_on_keys}]
要求覆盖：资料调研、研究问题、调研方法与数据、分析与洞察、结构与表达、整合排版、最终提交；负责人 id 为 1-4，日期在 2026-11-23 到 2026-12-05 之间。
只输出 JSON。"""


async def probe(extra_body, label):
    client = AsyncOpenAI(
        api_key=settings.llm_api_key,
        base_url=settings.llm_base_url or None,
        timeout=240,
        max_retries=0,
    )
    started = time.monotonic()
    try:
        response = await client.chat.completions.create(
            model=settings.llm_model,
            messages=[
                {"role": "system", "content": "你是项目经理，只输出 JSON。"},
                {"role": "user", "content": PROMPT},
            ],
            temperature=0.2,
            response_format={"type": "json_object"},
            **({"extra_body": extra_body} if extra_body else {}),
        )
        content = response.choices[0].message.content or ""
        print(
            label,
            "OK",
            f"{round(time.monotonic() - started, 1)}s",
            "len=",
            len(content),
            "usage=",
            response.usage,
            "finish=",
            response.choices[0].finish_reason,
            "reasoning=",
            bool(getattr(response.choices[0].message, "reasoning_content", None)),
        )
        print("head:", content[:200].replace("\n", " "))
    except Exception as exc:
        print(label, "FAIL", f"{round(time.monotonic() - started, 1)}s", type(exc).__name__, str(exc)[:500])


async def main():
    print("model:", settings.llm_model, "base:", settings.llm_base_url, "timeout:", settings.llm_timeout_seconds)
    await probe(None, "plain")
    await probe({"enable_thinking": False}, "no-thinking")


asyncio.run(main())
