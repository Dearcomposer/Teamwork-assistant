"""权限越权验证脚本（真实登录版）。

前置：后端已启动（默认 http://127.0.0.1:8000），PostgreSQL 已就绪，演示账号已写入。
运行：backend 目录下执行 python scripts/check_permissions.py（使用项目 venv）
"""

import os
import sys
from datetime import datetime, timedelta, timezone

import httpx

BASE = os.getenv("GWA_BASE", "http://127.0.0.1:8000/api")
DEMO_PASSWORD = os.getenv("GWA_DEMO_PASSWORD", "groupwork123")
c = httpx.Client(timeout=60)
failures: list[str] = []
tokens: dict[int, str] = {}


def login(email: str, password: str = DEMO_PASSWORD) -> dict:
    response = c.post(f"{BASE}/auth/login", json={"email": email, "password": password})
    if response.status_code != 200:
        raise SystemExit(f"登录失败 {email}: {response.status_code} {response.text}")
    data = response.json()
    tokens[data["user"]["id"]] = data["access_token"]
    return data["user"]


def headers_for(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {tokens[user_id]}"}


def call(method: str, path: str, user_id: int, expect: int, **kwargs):
    headers = {**headers_for(user_id), **kwargs.pop("headers", {})}
    response = c.request(method, f"{BASE}{path}", headers=headers, **kwargs)
    ok = response.status_code == expect
    mark = "OK  " if ok else "FAIL"
    detail = ""
    if not ok:
        detail = f" | 期望 {expect}，实际 {response.status_code}: {response.text[:200]}"
        failures.append(f"{method} {path} as user {user_id}{detail}")
    print(f"{mark} {method:6} {path:45} user={user_id} -> {response.status_code}{detail}")
    return response


def main() -> None:
    zhangsan = login("zhangsan@example.com")
    lisi = login("lisi@example.com")
    wangwu = login("wangwu@example.com")
    zhaoliu = login("zhaoliu@example.com")
    u1, u2, u3, u4 = zhangsan["id"], lisi["id"], wangwu["id"], zhaoliu["id"]
    uid1, uid2, uid3, uid4 = zhangsan["uid"], lisi["uid"], wangwu["uid"], zhaoliu["uid"]

    # 未登录 / 错误 token 必须 401
    anonymous = c.get(f"{BASE}/projects")
    ok = anonymous.status_code == 401
    print(f"{'OK  ' if ok else 'FAIL'} GET    /projects (未登录) -> {anonymous.status_code}")
    if not ok:
        failures.append("未登录访问 /projects 未返回 401")
    bad_token = c.get(f"{BASE}/projects", headers={"Authorization": "Bearer invalid-token"})
    ok = bad_token.status_code == 401
    print(f"{'OK  ' if ok else 'FAIL'} GET    /projects (无效 token) -> {bad_token.status_code}")
    if not ok:
        failures.append("无效 token 访问 /projects 未返回 401")

    # 注册一个非成员用户（登录体系开放注册）
    outsider_email = f"outsider-{int(datetime.now().timestamp())}@example.com"
    outsider_response = c.post(
        f"{BASE}/auth/register",
        json={"name": "权限测试外部用户", "email": outsider_email, "password": DEMO_PASSWORD},
    )
    if outsider_response.status_code != 201:
        raise SystemExit(f"注册外部用户失败：{outsider_response.status_code} {outsider_response.text}")
    outsider = outsider_response.json()["user"]
    tokens[outsider["id"]] = outsider_response.json()["access_token"]
    uo = outsider["id"]

    # UID 机制：无全站列表，只能按 UID 精确查询；返回资料不含邮箱/id。
    call("GET", "/users", u1, 404)
    call("GET", "/users?q=张", u1, 404)
    lookup = call("GET", f"/users/lookup?uid={uid2}", u1, 200).json()
    assert set(lookup.keys()) == {"uid", "name", "avatar_color"}, lookup
    assert "email" not in lookup and "id" not in lookup
    call("GET", "/users/lookup?uid=ABC", u1, 400)
    call("GET", "/users/lookup?uid=ZZZZZZZZ", u1, 404)
    print("OK   UID 精确查询可用，且不存在全站列表/模糊搜索接口")

    deadline = (datetime.now(timezone.utc) + timedelta(days=10)).isoformat()
    project = call(
        "POST",
        "/projects",
        u1,
        201,
        json={
            "title": f"权限验证项目 {datetime.now().strftime('%H%M%S')}",
            "course": "权限测试",
            "deadline": deadline,
            "requirement_text": "完成一份小组报告并提交 PDF。",
            "rubric_text": "内容 60%：完整；格式 40%：规范。",
        },
    ).json()
    pid = project["id"]
    print("项目:", pid, "队长(owner_id):", project["owner_id"])
    assert project["owner_id"] == u1, "建项目的人应默认为队长"
    assert {m["user_id"] for m in project["members"]} == {u1}, "新项目只应有创建者（队长）"

    # 合作过的成员：来自历史共同项目，当前项目未加入的人才会出现
    candidates = call("GET", f"/projects/{pid}/collaborator-candidates", u1, 200).json()
    candidate_uids = {item["uid"] for item in candidates}
    assert {uid2, uid3, uid4}.issubset(candidate_uids), candidates
    assert all("email" not in item for item in candidates)
    print("OK   合作过的成员按历史共同项目返回，且不含邮箱")

    # 队长按 UID 添加成员；错误 UID 明确 404，重复添加明确 400
    call("POST", f"/projects/{pid}/members", u1, 201, json={"uid": uid2})
    call("POST", f"/projects/{pid}/members", u1, 201, json={"uid": uid3})
    call("POST", f"/projects/{pid}/members", u1, 404, json={"uid": "ZZZZZZZZ"})
    call("POST", f"/projects/{pid}/members", u1, 400, json={"uid": uid2})
    # 邀请链接形式等价于 UID
    call(
        "POST",
        f"/projects/{pid}/members",
        u1,
        201,
        json={"uid": f"http://127.0.0.1:5173/invite/{uid4}"},
    )
    # 普通成员不能加人
    call("POST", f"/projects/{pid}/members", u2, 403, json={"uid": uid3})

    def create_task(title: str, owner_id: int) -> dict:
        return call(
            "POST",
            f"/projects/{pid}/tasks",
            u1,
            201,
            json={"title": title, "owner_id": owner_id, "due_date": deadline},
        ).json()

    task_lead = create_task("队长自己的任务", u1)
    task_member = create_task("成员的问卷任务", u2)
    task_other = create_task("另一成员的任务", u3)

    # 手动编排：新增任务时可带依赖，队长可再次调整依赖
    dependent = call(
        "POST",
        f"/projects/{pid}/tasks",
        u1,
        201,
        json={"title": "依赖上面的任务", "owner_id": u1, "depends_on": [task_lead["id"]]},
    ).json()
    assert dependent["depends_on"] == [task_lead["id"]], dependent["depends_on"]
    call("PATCH", f"/tasks/{dependent['id']}", u2, 403, json={"depends_on": []})
    call("PATCH", f"/tasks/{dependent['id']}", u1, 200, json={"depends_on": []})

    # 循环依赖：项目级校验应拒绝并给出完整链路
    cycle_a = create_task("报告定稿", u1)
    cycle_b = create_task("幻灯片完成", u1)
    call("PATCH", f"/tasks/{cycle_a['id']}", u1, 200, json={"depends_on": [cycle_b["id"]]})
    cycle = call("PATCH", f"/tasks/{cycle_b['id']}", u1, 400, json={"depends_on": [cycle_a["id"]]})
    assert (
        "循环" in cycle.text and "报告定稿" in cycle.text and "幻灯片完成" in cycle.text and "→" in cycle.text
    ), cycle.text
    print("OK   循环依赖被拒绝，报错包含完整链路")

    # 批量保存：中途失败整体回滚，同批次重试不重复创建
    def active_task_count() -> int:
        return len(c.get(f"{BASE}/projects/{pid}/tasks", headers=headers_for(u1)).json())

    batch_id = f"perm-batch-{int(datetime.now().timestamp())}"
    before_count = active_task_count()
    # 两个新任务互相依赖：任务已写入后依赖校验失败，整批必须回滚
    bad_batch = {
        "batch_id": batch_id,
        "tasks": [
            {"client_key": "n1", "title": "批量新增 A", "owner_id": u2, "depends_on_keys": ["n2"]},
            {"client_key": "n2", "title": "批量新增 B", "owner_id": u2, "depends_on_keys": ["n1"]},
        ],
        "deleted_task_ids": [],
    }
    failed_batch = call("PUT", f"/projects/{pid}/tasks/batch", u1, 400, json=bad_batch)
    assert "批量新增 A" in failed_batch.text and "批量新增 B" in failed_batch.text, failed_batch.text
    assert active_task_count() == before_count, "失败的批次不应写入任何任务"
    bad_batch["tasks"][1]["depends_on_keys"] = []
    first_batch = call("PUT", f"/projects/{pid}/tasks/batch", u1, 200, json=bad_batch).json()
    assert first_batch["replayed"] is False and active_task_count() == before_count + 2, first_batch
    retry_batch = call("PUT", f"/projects/{pid}/tasks/batch", u1, 200, json=bad_batch).json()
    assert retry_batch["replayed"] is True, retry_batch
    assert active_task_count() == before_count + 2, "同批次重试不应重复创建任务"
    call("PUT", f"/projects/{pid}/tasks/batch", u2, 403, json=bad_batch)
    print("OK   批量保存失败整体回滚、同批次重试幂等且不重复创建")

    # 1. 成员改自己的任务进度：允许
    call("PATCH", f"/tasks/{task_member['id']}", u2, 200, json={"progress": 30})
    call("POST", f"/tasks/{task_member['id']}/progress", u2, 201, json={"progress": 40, "note": "完成问卷设计"})
    # 2. 成员改他人任务进度：拒绝
    call("PATCH", f"/tasks/{task_lead['id']}", u2, 403, json={"progress": 50})
    call("POST", f"/tasks/{task_lead['id']}/progress", u2, 403, json={"progress": 50, "note": "越权"})
    # 3. 成员改自己的截止日期/负责人：拒绝（队长专属）
    call("PATCH", f"/tasks/{task_member['id']}", u2, 403, json={"due_date": deadline})
    call("PATCH", f"/tasks/{task_member['id']}", u2, 403, json={"owner_id": u3})
    # 4. 队长代填进度：拒绝
    call("PATCH", f"/tasks/{task_member['id']}", u1, 403, json={"progress": 80})
    call("POST", f"/tasks/{task_member['id']}/progress", u1, 403, json={"progress": 80, "note": "队长代填"})
    # 4b. 队长退回进度：必须降低且填写说明
    call("PATCH", f"/tasks/{task_member['id']}", u1, 400, json={"progress": 10})
    call("PATCH", f"/tasks/{task_member['id']}", u1, 200, json={"progress": 10, "progress_note": "案例章节未达完成标准"})
    # 4c. 受阻标记：负责人可标自己任务，队长可标任意任务并解除
    call("POST", f"/tasks/{task_lead['id']}/block", u2, 403, json={"reason": "越权标记"})
    call("POST", f"/tasks/{task_member['id']}/block", u2, 200, json={"reason": "等待外部访谈回复"})
    call("POST", f"/tasks/{task_lead['id']}/block", u1, 200, json={"reason": "队长发现的对外依赖"})
    call("POST", f"/tasks/{task_lead['id']}/unblock", u1, 200)
    call("POST", f"/tasks/{task_member['id']}/unblock", u2, 200)
    # 5. 队长改派/改期：允许
    call("PATCH", f"/tasks/{task_other['id']}", u1, 200, json={"owner_id": u2, "priority": "high"})
    call("PATCH", f"/tasks/{task_other['id']}", u1, 200, json={"due_date": deadline})
    # 6. 成员增删任务：拒绝
    call("POST", f"/projects/{pid}/tasks", u2, 403, json={"title": "越权新增"})
    call("DELETE", f"/tasks/{task_other['id']}", u2, 403)
    # 7. 队长删除任务：允许
    extra = create_task("待删除任务", u1)
    call("DELETE", f"/tasks/{extra['id']}", u1, 204)
    # 8. 负责人必须是项目成员
    call("PATCH", f"/tasks/{task_lead['id']}", u1, 400, json={"owner_id": uo})

    # 9. 材料权限
    lead_file = call(
        "POST",
        f"/projects/{pid}/files",
        u1,
        201,
        files={"file": ("requirement.md", b"# requirement", "text/markdown")},
        data={"kind": "requirement"},
    ).json()
    call(
        "POST",
        f"/projects/{pid}/files",
        u2,
        403,
        files={"file": ("fake-requirement.md", b"# fake", "text/markdown")},
        data={"kind": "requirement"},
    )
    call(
        "POST",
        f"/projects/{pid}/files",
        u2,
        403,
        files={"file": ("others.md", b"# others", "text/markdown")},
        data={"kind": "material", "task_id": str(task_lead["id"])},
    )
    call(
        "POST",
        f"/projects/{pid}/files",
        u2,
        403,
        files={"file": ("no-task.md", b"# no task", "text/markdown")},
        data={"kind": "material"},
    )
    member_file = call(
        "POST",
        f"/projects/{pid}/files",
        u2,
        201,
        files={"file": ("own-ok.md", b"# own ok", "text/markdown")},
        data={"kind": "material", "task_id": str(task_member["id"])},
    ).json()
    call("DELETE", f"/files/{lead_file['id']}", u2, 403)
    call("DELETE", f"/files/{member_file['id']}", u1, 204)

    # 10. Agent 与项目级操作
    call("POST", f"/projects/{pid}/agent/plan", u2, 403)
    call("POST", f"/projects/{pid}/agent/monitor", u3, 403)
    call("POST", f"/projects/{pid}/agent/review", u2, 403)
    call("PATCH", f"/projects/{pid}", u2, 403, json={"title": "越权改名"})
    call("POST", f"/projects/{pid}/members", u2, 403, json={"uid": uid4})

    # 11. 非成员访问
    call("GET", f"/projects/{pid}", uo, 403)
    call("GET", f"/projects/{pid}/tasks", uo, 403)
    call("GET", f"/projects/{pid}/messages", uo, 403)
    my_projects = c.get(f"{BASE}/projects", headers=headers_for(uo)).json()
    assert all(item["id"] != pid for item in my_projects), "非成员不应在项目列表看到该项目"
    print("OK   非成员项目列表不含该项目")

    # 12. 移除成员：队长不能移除自己，普通成员/非成员无权移除
    task_removed = create_task("被移除成员的任务", u4)
    call("PATCH", f"/tasks/{task_removed['id']}", u4, 200, json={"progress": 35})
    removed_file = call(
        "POST",
        f"/projects/{pid}/files",
        u4,
        201,
        files={"file": ("removed-material.md", b"# removed member material", "text/markdown")},
        data={"kind": "material", "task_id": str(task_removed["id"])},
    ).json()
    call("DELETE", f"/projects/{pid}/members/{uo}", u1, 404)
    call("DELETE", f"/projects/{pid}/members/{u4}", u2, 403)
    call("DELETE", f"/projects/{pid}/members/{u1}", u1, 403)
    remaining = call("DELETE", f"/projects/{pid}/members/{u4}", u1, 200).json()
    assert u4 not in {m["user_id"] for m in remaining}, remaining
    print("OK   移除成员权限与队长自移除保护")

    detail = c.get(f"{BASE}/projects/{pid}", headers=headers_for(u1)).json()
    removed_task = next(item for item in detail["tasks"] if item["id"] == task_removed["id"])
    assert removed_task["owner_id"] is None, removed_task
    assert removed_task["owner_name"] is None, removed_task
    assert removed_task["progress"] == 35, removed_task
    removed_keep = next(item for item in detail["files"] if item["id"] == removed_file["id"])
    assert removed_keep["uploader_id"] == u4, removed_keep
    print("OK   被移除成员任务保留进度与材料，负责人清空为待认领")

    reminder = next((item for item in detail["reminders"] if item["kind"] == "member_removed"), None)
    assert reminder is not None, "移除成员后应生成提醒"
    assert task_removed["title"] in reminder["message"], reminder
    logs = c.get(f"{BASE}/projects/{pid}/changelog", headers=headers_for(u1)).json()
    removal_log = next((item for item in logs if item["action"] == "member_removed"), None)
    assert removal_log is not None, "移除成员应写入变更记录"
    assert removal_log["actor_id"] == u1, removal_log
    assert removal_log["payload"]["removed_user_id"] == u4, removal_log
    assert task_removed["id"] in removal_log["payload"]["task_ids"], removal_log
    print("OK   移除成员生成待认领提醒，变更记录含操作者/被移除成员/受影响任务")

    call("GET", f"/projects/{pid}", u4, 403)
    call("DELETE", f"/tasks/{task_removed['id']}", u4, 403)
    call("POST", f"/projects/{pid}/members", u4, 403, json={"uid": uid2})
    zhaoliu_projects = c.get(f"{BASE}/projects", headers=headers_for(u4)).json()
    assert all(item["id"] != pid for item in zhaoliu_projects), "被移除成员的项目列表不应再出现该项目"
    print("OK   被移除成员立即失去访问权，且不能以已移除身份加人")

    # 回归：队长移除成员后可按 UID 再次邀请（此前误报“你不是该项目成员”）
    readded = call("POST", f"/projects/{pid}/members", u1, 201, json={"uid": uid4}).json()
    assert u4 in {m["user_id"] for m in readded}, readded
    call("GET", f"/projects/{pid}", u4, 200)
    call("POST", f"/projects/{pid}/members", u1, 400, json={"uid": uid4})
    detail = c.get(f"{BASE}/projects/{pid}", headers=headers_for(u1)).json()
    still_unassigned = next(item for item in detail["tasks"] if item["id"] == task_removed["id"])
    assert still_unassigned["owner_id"] is None, "重新邀请不应自动恢复任务负责人"
    # 普通成员、非成员邀请仍被拒绝
    call("POST", f"/projects/{pid}/members", u2, 403, json={"uid": uid4})
    call("POST", f"/projects/{pid}/members", uo, 403, json={"uid": uid4})
    print("OK   移除后队长可再次邀请，任务保持待认领，普通成员/非成员仍 403")

    call("PATCH", f"/tasks/{task_removed['id']}", u1, 200, json={"owner_id": u2})
    print("OK   队长可把待认领任务改派给其他成员")

    # 13. 转让队长
    call("POST", f"/projects/{pid}/transfer-lead", u2, 403, json={"user_id": u2})
    call("POST", f"/projects/{pid}/transfer-lead", u1, 200, json={"user_id": u2})
    # 原队长降为普通成员：不能再改期、不能再发起 Agent
    call("PATCH", f"/tasks/{task_lead['id']}", u1, 403, json={"due_date": deadline})
    call("POST", f"/projects/{pid}/agent/review", u1, 403)
    # 新队长可以改期
    call("PATCH", f"/tasks/{task_lead['id']}", u2, 200, json={"due_date": deadline})
    detail = c.get(f"{BASE}/projects/{pid}", headers=headers_for(u2)).json()
    roles = {m["user_id"]: m["role"] for m in detail["members"]}
    assert detail["owner_id"] == u2 and roles.get(u2) == "lead" and roles.get(u1) == "member", roles
    print("OK   转让后 owner_id 与成员角色已同步")

    if failures:
        print(f"\n共 {len(failures)} 项未通过：")
        for item in failures:
            print(" -", item)
        sys.exit(1)
    print("\n权限验证全部通过")


if __name__ == "__main__":
    main()
