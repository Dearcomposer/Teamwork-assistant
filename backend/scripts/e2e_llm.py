import json
import os
import sys
from datetime import datetime, timedelta, timezone

import httpx

BASE = os.getenv("GWA_BASE", "http://127.0.0.1:8000/api")
DEMO_PASSWORD = os.getenv("GWA_DEMO_PASSWORD", "groupwork123")
c = httpx.Client(timeout=300)
_tokens: dict[int, str] = {}
_users: list[dict] = []


def login(email: str, password: str = DEMO_PASSWORD) -> dict:
    response = c.post(f"{BASE}/auth/login", json={"email": email, "password": password})
    response.raise_for_status()
    data = response.json()
    _tokens[data["user"]["id"]] = data["access_token"]
    return data["user"]


def token_for(user_id: int) -> str:
    if user_id not in _tokens:
        user = next((item for item in _users if item["id"] == user_id), None)
        if user is None:
            raise SystemExit(f"找不到用户 {user_id}，无法获取登录 token")
        login(user["email"])
    return _tokens[user_id]

REQUIREMENT_TEXT = """# 小组作业：远程协作工具对团队效率的影响

以 4 人小组为单位完成一份调研报告，要求如下：

1. 报告 3000-4000 字，必须包含：摘要、研究问题与背景、调研方法、数据分析、案例讨论、结论与建议、参考文献。
2. 设计问卷并回收至少 30 份有效样本，报告中需包含至少 2 张数据图表和样本构成说明。
3. 访谈 3 位有远程协作经验的同学，至少呈现 2 个真实案例，不能只做文献综述。
4. 最终提交 PDF 报告与 10 分钟汇报 PPT，命名「第3组_报告.pdf」「第3组_汇报.pptx」。
5. 截止时间为 12 天后 23:59，提交到教学平台，逾期每天扣 5 分。
6. 附一页小组分工说明，写清每个人的具体贡献。"""

REQUIREMENT_RUBRIC = """研究问题与背景 20%：问题明确，背景与研究缺口交代清楚。
调研方法与数据 25%：问卷和访谈设计合理，样本、数据图表真实可核查。
分析与洞察 25%：分析有深度，能解释数据背后的原因，不止罗列现象。
结构与表达 15%：章节完整，逻辑连贯，摘要与结论呼应。
格式与引用 10%：排版、图表编号、参考文献格式规范。
团队协作 5%：分工合理，贡献可追溯。"""


def check(condition, message, extra=None):
    if not condition:
        print("FAIL:", message)
        if extra is not None:
            print(json.dumps(extra, ensure_ascii=False)[:2000])
        sys.exit(1)
    print("OK:", message)


def create_project(title, with_requirement_text=True):
    deadline = (datetime.now(timezone.utc) + timedelta(days=12)).replace(hour=15, minute=59, second=0)
    payload = {
        "title": title,
        "course": "人机交互",
        "description": "真实模型端到端验收",
        "deadline": deadline.isoformat(),
        "requirement_text": REQUIREMENT_TEXT if with_requirement_text else "",
        "rubric_text": REQUIREMENT_RUBRIC,
    }
    project = c.post(f"{BASE}/projects", json=payload).json()
    check(bool(project.get("members")), f"创建项目 {title}", project)
    # 新项目只含创建者；其余成员按 UID 逐个添加
    for member in _users[1:4]:
        response = c.post(f"{BASE}/projects/{project['id']}/members", json={"uid": member["uid"]})
        check(response.status_code == 201, f"按 UID 添加成员 {member['name']}", response.text[:500])
    project = c.get(f"{BASE}/projects/{project['id']}").json()
    check(len(project.get("members") or []) == 4, "项目最终有 4 名成员", project.get("members"))
    return project


def start_and_check_plan(project_id, expect_file_based=False):
    run = c.post(f"{BASE}/projects/{project_id}/agent/plan").json()
    check(run["status"] == "waiting_confirmation", "规划图进入等待确认", run)
    plan = run["interrupt"]["plan"]
    check(plan.get("generated_by") == "llm", "规划由真实模型生成", plan)
    if expect_file_based:
        check(plan.get("extraction_by") == "llm", "要求提取由真实模型完成", plan.get("extraction_by"))
    tasks = plan.get("tasks") or []
    check(5 <= len(tasks) <= 10, f"规划任务数量合理（{len(tasks)}）", [t.get("title") for t in tasks])
    check(all(t.get("owner_id") for t in tasks), "所有任务都有负责人", tasks)
    check(all(t.get("due_date") for t in tasks), "所有任务都有截止日期", tasks)
    print("  summary:", plan.get("summary"))
    for task in tasks:
        print("  -", task["key"], task["title"], task.get("owner_name"), task.get("due_date"), task.get("depends_on_keys"))
    return run, plan


def approve_plan(run_id, plan):
    resumed = c.post(
        f"{BASE}/agent/runs/{run_id}/resume",
        json={"decision": "approve", "plan": plan["tasks"]},
    ).json()
    check(resumed["status"] == "completed", "确认方案后写入看板", resumed)
    check((resumed.get("result") or {}).get("published") is True, "方案已发布", resumed.get("result"))
    return resumed


def main():
    global _users
    zhangsan = login("zhangsan@example.com")
    lisi = login("lisi@example.com")
    wangwu = login("wangwu@example.com")
    zhaoliu = login("zhaoliu@example.com")
    _users = [zhangsan, lisi, wangwu, zhaoliu]
    c.headers["Authorization"] = f"Bearer {_tokens[zhangsan['id']]}"

    info = c.get(f"{BASE}/system/info").json()
    check(info["llm_enabled"] is True, "后端已加载 LLM key", info)
    check(info["llm_last_error"] is None, "当前无 LLM 错误", info)
    print("model:", info["llm_model"], "base:", info["llm_base_url"])

    # ---------- 项目 A：要求文件 + 真实模型全链路 ----------
    project = create_project("真实模型验收 A：远程协作工具调研", with_requirement_text=False)
    pid = project["id"]

    upload = c.post(
        f"{BASE}/projects/{pid}/files",
        files={"file": ("assignment.md", REQUIREMENT_TEXT.encode("utf-8"), "text/markdown")},
        data={"kind": "requirement"},
    ).json()
    check(upload["kind"] == "requirement", "上传作业要求文件", upload)

    run, plan = start_and_check_plan(pid, expect_file_based=True)

    revise = c.post(
        f"{BASE}/agent/runs/{run['id']}/resume",
        json={
            "decision": "revise",
            "feedback": "请增加一次中期检查任务，并确保最终提交任务至少提前 1 天；整合任务交给张三。",
        },
    ).json()
    check(revise["status"] == "waiting_confirmation", "修改意见回到规划节点重新生成", revise)
    plan2 = revise["interrupt"]["plan"]
    check(plan2.get("generated_by") == "llm", "第二版方案仍由真实模型生成", plan2)
    check(int(plan2.get("revision") or 0) >= 2, "方案版本号递增", plan2.get("revision"))
    print("  revised summary:", plan2.get("summary"))
    for task in plan2["tasks"]:
        print("  -", task["key"], task["title"], task.get("owner_name"), task.get("due_date"))

    approve_plan(revise["id"], plan2)
    detail = c.get(f"{BASE}/projects/{pid}").json()
    tasks = detail["tasks"]
    check(len(tasks) == len(plan2["tasks"]), "看板任务数与确认方案一致", len(tasks))
    check(all(t["owner_id"] for t in tasks), "看板任务负责人已落库", [(t["id"], t["owner_id"]) for t in tasks])

    target = tasks[0]
    # 权限规则：状态与进度只能由任务负责人填写；截止日期只有队长能改
    owner_headers = {"Authorization": f"Bearer {token_for(target['owner_id'])}"}
    c.patch(
        f"{BASE}/tasks/{target['id']}",
        headers=owner_headers,
        json={"progress": 20},
    )
    c.patch(
        f"{BASE}/tasks/{target['id']}",
        json={"due_date": "2020-01-01T12:00:00Z"},
    )
    monitor = c.post(f"{BASE}/projects/{pid}/agent/monitor").json()
    check(monitor["status"] == "waiting_confirmation", "巡检图进入等待确认", monitor)
    adjustments = monitor["interrupt"]["adjustments"]
    check(adjustments.get("generated_by") == "llm", "巡检建议由真实模型生成", adjustments)
    items = adjustments.get("adjustments") or []
    check(len(items) > 0, "真实模型给出了调整建议", adjustments)
    print("  findings:", [f["type"] for f in monitor["interrupt"].get("findings") or []])
    for item in items:
        print("  *", item.get("action"), item.get("task_id"), item.get("new_due_date"), (item.get("message") or "")[:50])
    applied = c.post(
        f"{BASE}/agent/runs/{monitor['id']}/resume",
        json={"decision": "approve", "adjustments": items},
    ).json()
    check(applied["status"] == "completed", "调整建议确认后应用", applied)
    check((applied.get("result") or {}).get("applied", 0) > 0, "调整确实写回任务/提醒", applied.get("result"))

    material_text = """# 远程协作工具调研报告（初稿）

## 摘要
本文以 42 份问卷与 3 位同学的深度访谈为基础，分析远程协作工具对团队效率的影响。

## 调研方法与数据
问卷回收 46 份，有效 42 份；其中 32 人每周远程协作超过 3 次。图 1 展示使用频率，图 2 展示效率自评。

## 数据分析
高频使用者中 68% 认为异步沟通减少了会议时间，但有 41% 反映信息碎片化导致返工。

## 案例讨论
案例一：某课程小组使用飞书文档协作，任务看板使分工透明度提升。
案例二：某社团因通知分散在三个群，出现重复劳动。

## 结论与建议
建议固定每日异步站会、统一文档入口，并设置明确的响应时限。

## 参考文献
[1] 张三. 远程协作研究. 2025.
"""
    stage = c.post(
        f"{BASE}/projects/{pid}/files",
        files={"file": ("report_draft.md", material_text.encode("utf-8"), "text/markdown")},
        data={"kind": "material", "task_id": str(target["id"])},
    ).json()
    check(stage["kind"] == "material", "上传阶段材料", stage)
    final = c.post(
        f"{BASE}/projects/{pid}/files",
        files={"file": ("第3组_报告.md", material_text.encode("utf-8"), "text/markdown")},
        data={"kind": "submission"},
    ).json()
    check(final["kind"] == "submission", "上传最终提交材料", final)

    review_run = c.post(f"{BASE}/projects/{pid}/agent/review").json()
    check(review_run["status"] == "completed", "评审图执行完成", review_run)
    review = (review_run.get("result") or {}).get("review") or {}
    check(review.get("generated_by") == "llm", "评分由真实模型生成", review)
    check(len(review.get("items") or []) >= 3, "评分项结构完整", review.get("items"))
    check(isinstance(review.get("total_score"), int), "总分已解析", review.get("total_score"))
    print("  review:", review.get("total_score"), review.get("verdict"))
    for item in review.get("items") or []:
        print("   -", item["criterion"], item["weight"], item["score"])

    review_run2 = c.post(f"{BASE}/projects/{pid}/agent/review").json()
    review2 = (review_run2.get("result") or {}).get("review") or {}
    check(review_run2["status"] == "completed" and review2.get("generated_by") == "llm", "第二次评审仍由真实模型完成", review2)

    chat = c.post(f"{BASE}/projects/{pid}/messages", json={"content": "目前最大的风险是什么？下一步先做什么？"}).json()
    agent_msg = chat[1]
    check(agent_msg["meta"].get("generated_by") == "llm", "聊天回复由真实模型生成", agent_msg)
    print("  chat:", agent_msg["content"][:160])

    check_result = c.post(f"{BASE}/projects/{pid}/scheduler/check").json()
    print("  scheduler:", check_result["summary"])

    # ---------- 项目 B：稳定性复测 ----------
    project_b = create_project("真实模型稳定性复测 B", with_requirement_text=True)
    run_b, plan_b = start_and_check_plan(project_b["id"])
    approve_plan(run_b["id"], plan_b)

    # 新规则：没有可读取的提交稿时只提示待补材料，不产出分数。
    pending_b = c.post(f"{BASE}/projects/{project_b['id']}/agent/review").json()
    pending_review = (pending_b.get("result") or {}).get("review") or {}
    check(
        pending_b["status"] == "completed"
        and pending_review.get("status") == "pending_materials"
        and pending_review.get("total_score") is None,
        "无提交稿时只提示待补材料，不给出分数",
        pending_review,
    )

    # 补齐提交稿后，真实模型评审仍应正常完成。
    c.post(
        f"{BASE}/projects/{project_b['id']}/files",
        files={"file": ("第3组_复测报告.md", material_text.encode("utf-8"), "text/markdown")},
        data={"kind": "submission"},
    )
    review_b = c.post(f"{BASE}/projects/{project_b['id']}/agent/review").json()
    review_b_data = (review_b.get("result") or {}).get("review") or {}
    check(
        review_b["status"] == "completed" and review_b_data.get("generated_by") == "llm",
        "复测评审仍由真实模型完成",
        review_b_data,
    )
    print("  review B:", review_b_data.get("total_score"), review_b_data.get("verdict"))

    final_info = c.get(f"{BASE}/system/info").json()
    check(final_info["llm_last_error"] is None, "全流程结束后 LLM 无未处理错误", final_info)
    print("LLM_E2E_OK projects=", pid, project_b["id"])


if __name__ == "__main__":
    main()
