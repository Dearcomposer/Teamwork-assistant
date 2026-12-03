# 小组作业助手 GroupWork Assistant

一个基于 **LangGraph** 的小组作业协作 Agent 系统，解决三件事：

1. **分工不清**：从作业要求和评分标准自动拆解任务、分配负责人、倒排期；
2. **进度拖延**：看板持续更新进度，定时巡检逾期、依赖阻塞和材料缺失；
3. **最后才发现拼不起来**：交付前按评分标准逐项检查，给出缺失项和补强建议。

所有关键节点都保留**人工确认关卡**：Agent 只出方案，确认后才写入看板或调整计划。

---

## 1. 业务流程与实现映射

| 步骤 | 业务动作 | 实现位置 |
| --- | --- | --- |
| 1 | 上传作业要求、评分标准、截止时间 | 项目创建表单 / `POST /projects/{id}/files`（kind=`requirement`） |
| 2 | 提取要求 → 拆分任务 → 分工与排期建议 | LangGraph `planning` 图的 `extract_requirements`、`generate_plan` 节点 |
| 3 | 组员确认或修改（人工关卡） | `await_confirmation` 节点调用 `interrupt()`；`POST /agent/runs/{id}/resume` 恢复 |
| 4 | 写入任务看板 | `persist_plan` 节点写 `tasks` / `task_dependencies` |
| 5 | 成员更新进度 / 上传文件 / 定时检查 | 看板任务抽屉、材料页、APScheduler 定时任务 |
| 6 | 检查延期、依赖阻塞、材料缺失 | `monitoring` 图 `collect_health` 节点（规则引擎 / LLM） |
| 7 | 提出调整建议 → 确认后更新计划 | `propose_adjustments` → `interrupt` → `apply_adjustments` |
| 8 | 按评分标准检查最终交付材料 | `review` 图 `rubric_review` 节点，结果写入消息卡片与变更记录 |

---

## 2. 架构

```
React + TypeScript (Vite)
  ├── 登录 / 注册（JWT）
  ├── 项目看板 / 分工确认 / 聊天 / 材料 / 巡检与评审
  │
  ▼  /api  (Authorization: Bearer <JWT>)
FastAPI
  ├── api/routes       auth、用户、项目、任务、文件、消息、Agent、系统/调度
  ├── services         业务逻辑（项目、任务、文件、消息、DTO）
  ├── agents
  │   ├── graphs.py    三张状态图：planning / monitoring / review
  │   ├── nodes/       节点实现（只负责编排，规则在 heuristics.py）
  │   ├── prompts/     提示词（与业务逻辑、API 层分离）
  │   ├── orchestrator 创建运行、interrupt 恢复、运行记录落库
  │   ├── checkpointer PostgreSQL 检查点（不再回退 SQLite）
  │   ├── llm.py       OpenAI 兼容客户端，未配置时自动降级
  │   └── heuristics.py 确定性规则引擎（拆解/排期/巡检/评审兜底）
  ├── scheduler        APScheduler 定时巡检 + 提醒
  └── models           SQLAlchemy 2.0 异步 ORM
  │
  ▼
PostgreSQL（唯一数据库）
```

### LangGraph 状态图

**规划图**

```
START → extract_requirements → generate_plan → await_confirmation ─┬─ approve → persist_plan → END
                    ▲                                              ├─ revise  → generate_plan
                    └──────────────────────────────────────────────┴─ reject  → finalize_rejected → END
```

- `await_confirmation` 内调用 `interrupt(payload)`，图挂起并把检查点写入 PostgreSQL；
- 前端拿到 `status = waiting_confirmation` 和 `interrupt.plan`；
- 用户确认/修改后调用 `Command(resume=payload)` 恢复，节点继续执行；
- `payload.plan` 可携带人工修改后的负责人、截止日期、标题等字段。

**巡检图**：`collect_health → propose_adjustments → await_confirmation → apply_adjustments`

**评审图**：`collect_submission → rubric_review → persist_review`

三张图共享同一套运行记录（`agent_runs`），均可通过 API 查询历史。

---

## 3. 目录结构

```
groupwork-assistant/
├── backend/
│   ├── app/
│   │   ├── main.py                 FastAPI 入口、异常映射、生命周期
│   │   ├── core/                   config.py / database.py / security.py（JWT/bcrypt）
│   │   ├── models/entities.py      全部数据库模型
│   │   ├── schemas/__init__.py     Pydantic 请求/响应模型
│   │   ├── api/                    deps.py、router.py、routes/*（含 auth.py）
│   │   ├── services/               projects / tasks / files / messages / common
│   │   ├── agents/
│   │   │   ├── graphs.py           状态图编译
│   │   │   ├── state.py            TypedDict 状态定义
│   │   │   ├── orchestrator.py     运行、恢复、落库
│   │   │   ├── checkpointer.py     LangGraph 检查点管理
│   │   │   ├── nodes/              planning / monitoring / review / common
│   │   │   ├── prompts/            planning / monitoring / review / chat
│   │   │   ├── heuristics.py       规则引擎
│   │   │   ├── llm.py              LLM 客户端（可选）
│   │   │   └── chat.py             项目聊天回复
│   │   ├── scheduler/              jobs.py / worker.py
│   │   └── seed.py                 演示用户与项目
│   ├── requirements.txt
│   ├── scripts/                    local_pg.py / migrate.py / check_permissions.py / e2e_llm.py
│   └── .env.example
├── frontend/
│   ├── src/
│   │   ├── pages/                  Login / Projects / ProjectLayout / Board / Plan / Chat / Materials / Insights
│   │   ├── components/TopBar.tsx
│   │   ├── auth.tsx                登录态、路由守卫数据
│   │   ├── api.ts                  类型定义、请求封装、token 注入
│   │   ├── context.ts / utils.ts
│   │   └── styles.css
│   ├── vite.config.ts              /api 代理到 127.0.0.1:8000
│   └── package.json
├── scripts/                        start-dev.ps1 / stop-dev.ps1 / run-pg.ps1 / run-backend.ps1 / run-frontend.ps1
├── start.bat / stop.bat            一键启动 / 一键停止
├── docker-compose.yml              PostgreSQL 16
└── README.md
```

---

## 4. 快速开始

### 前置条件

- Python **3.11+**（已验证 3.12）
- Node.js **18+**（已验证 24）
- PostgreSQL **14+**，或 Docker（推荐），或使用仓库内置的 `pgserver` 在本机拉起真实 PostgreSQL
- 本项目已不再支持 SQLite；没有可用 PostgreSQL 时会直接报错，不会静默降级

### 4.0 一键启动（Windows，推荐）

双击 `groupwork-assistant\start.bat` 即可同时启动 PostgreSQL、后端和前端：

- 若已设置 `DATABASE_URL`，直接使用外部 PostgreSQL；否则复用 `backend\data\pg.uri` 指向的本地实例；都没有时自动打开 PostgreSQL 窗口（`scripts\local_pg.py`），首次运行会初始化 `backend\data\pgdata`；
- 本地 PostgreSQL 使用固定端口 **55432**（可用环境变量 `GWA_PG_PORT` 覆盖），启动后会实时刷新 `backend\data\pg.uri`，不会再出现随机端口导致连接串对不上的问题；
- 启动脚本会处理上次异常退出遗留的 `postmaster.pid`，崩溃恢复最多等待 90 秒，并自动重试 3 次；
- 自动检查 Node/npm 与 `backend\.venv`；缺少虚拟环境时自动创建并安装 `requirements.txt`，缺少 `frontend\node_modules` 时自动执行 `npm install`；
- 检查 8000 / 5173 端口：服务已在运行则直接复用；被其他进程占用时提示是否结束该进程（`start.bat -Force` 可跳过确认直接结束）；
- 打开三个 PowerShell 窗口分别运行 PostgreSQL、后端（`127.0.0.1:8000`）和前端（`127.0.0.1:5173`），日志分别写入 `logs\postgres-server.log`（PostgreSQL 服务端）、`logs\postgres-console.log`（启动脚本）、`logs\backend.log`、`logs\frontend.log`；
- 启动完成后打印访问地址。推荐直接双击 `stop.bat` 一次性停止；关闭后端/前端窗口也会停止对应进程，PostgreSQL 窗口关闭后数据库可能继续运行，下次启动会自动复用。

访问 http://127.0.0.1:5173/ ，使用演示账号登录（见 4.3）；接口文档 http://127.0.0.1:8000/docs 。

**局域网访问（其他设备协作）**：运行 `start.bat -Lan`（或 `scripts\start-dev.ps1 -Lan`），后端与前端改为监听 `0.0.0.0`，启动完成后会打印 `http://<本机内网IP>:5173/`，同一 WiFi/内网的成员用这个地址访问即可。仅在可信内网使用。

`-Lan` 启动时会自动处理 Windows 防火墙（普通启动不做任何修改）：

- 先检查是否已存在 **TCP 5173 的入站放行规则**（含专用网络配置）；已存在则直接跳过；
- 缺失时弹出 UAC 提权窗口，授权后自动创建规则（仅「专用网络」生效）；拒绝授权会给出提示并继续启动，其他设备访问需手动执行：

```powershell
New-NetFirewallRule -DisplayName "GroupWork Assistant 5173" -Direction Inbound -Protocol TCP -LocalPort 5173 -Action Allow -Profile Private
```

- 若当前网络被 Windows 识别为「公用」（Public），专用网络规则不会生效，脚本会提示。此时需到「设置 → 网络和 Internet → 属性」把该网络改为「专用」，其他设备才能访问。

脚本位置：`start.bat`、`scripts\start-dev.ps1`、`scripts\run-pg.ps1`、`scripts\run-backend.ps1`、`scripts\run-frontend.ps1`。`start.bat` 已使用 `-ExecutionPolicy Bypass` 调用 PowerShell，避免执行策略拦截。

### 4.0.1 一键停止（Windows）

双击 `groupwork-assistant\stop.bat` 可干净停止前端、后端和本地 PostgreSQL：

- 停止前先列出 8000 / 5173 端口占用与本地 PostgreSQL 实例（PID、端口、进程命令行）；
- 先停止后端、前端进程树，再调用 `local_pg.py --stop` 停止 pgserver 启动的本地实例；
- 已停止的服务自动跳过，不会报错；
- 停止后再次展示端口状态，并逐项确认 8000、5173、数据库端口均已释放；仍有残留时以非零退出码结束并给出提示；
- 只停止本项目的本地 `pgdata` 实例，不会停止 Docker 或外部 PostgreSQL（避免误停其他服务）。

脚本位置：`stop.bat`、`scripts\stop-dev.ps1`。停止日志与启动共用 `logs\` 目录。

### 4.0.2 跨平台说明（Linux / macOS）

`start.bat` / `stop.bat` 与 `scripts\*.ps1` **仅支持 Windows**；Linux / macOS 没有一键脚本，请手动启动：

```bash
# 1) 启动 PostgreSQL（或使用已有的 PostgreSQL 实例）
cd groupwork-assistant
docker compose up -d
export DATABASE_URL=postgresql+psycopg://groupwork:groupwork@127.0.0.1:5432/groupwork

# 2) 启动后端（新终端）
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # 按需修改 JWT_SECRET / DATABASE_URL
python -m app.run             # macOS / Linux 无需 SelectorEventLoop 兼容开关

# 3) 启动前端（另一个终端）
cd frontend
npm install
npm run dev
```

> 本地 `pgserver` 方案以 Windows 实测为主；其他平台建议使用 Docker 或系统安装的 PostgreSQL。

### 4.1 启动 PostgreSQL

方式 A：Docker（推荐用于标准部署）

```powershell
cd groupwork-assistant
docker compose up -d

# backend/.env
DATABASE_URL=postgresql+psycopg://groupwork:groupwork@127.0.0.1:5432/groupwork
```

方式 B：本机没有 Docker / 系统 PostgreSQL 时，使用 pgserver 自带二进制启动真实 PostgreSQL：

```powershell
cd groupwork-assistant\backend
.\.venv\Scripts\python.exe scripts\local_pg.py
# 固定端口 55432；前台保持运行；连接串写入 backend\data\pg.uri，后端会自动读取

# 停止本地实例（stop.bat 会自动调用）
.\.venv\Scripts\python.exe scripts\local_pg.py --stop
```

该脚本专门处理 Windows 上的常见启动问题：

- 服务端日志固定写到 `backend\logs\postgres-server.log`，**不再放在 PGDATA 内**，避免崩溃恢复时 `could not open file "./log": sharing violation`；
- 使用 `pg_ctl -w -t 90`，异常退出后的自动恢复不会再被 10 秒超时误判为失败；
- 启动前清理失效的 `postmaster.pid`；若已有实例在运行则直接复用并刷新 `pg.uri`；
- 遇到共享内存 `error code 487` 等瞬时错误会等待并重试 3 次；仍失败则明确报错，不会退回 SQLite。

**本地 PostgreSQL 故障排查**

- 服务端日志：`backend\logs\postgres-server.log`；启动器日志：`backend\logs\postgres-console.log`；
- 若出现 `error code 487` 或 `sharing violation`：把 `backend\data`、`backend\logs`、`backend\.venv` 加入杀毒/备份软件排除项后重试；
- 若固定端口被占用：`netstat -ano | findstr :55432` 找到进程，或设置 `GWA_PG_PORT=55433`；
- 若本地环境持续不稳定：改用 Docker（`docker compose up -d`）或安装正式 PostgreSQL，并在 `backend\.env` 设置 `DATABASE_URL`。本项目只支持 PostgreSQL，任何情况下都不会静默降级到 SQLite。

两种方式二选一。后端首次启动会自动建表；也可以手动执行迁移（幂等，可重复运行）：

```powershell
cd groupwork-assistant\backend
.\.venv\Scripts\python.exe scripts\migrate.py
```

### 4.2 启动后端

```powershell
cd groupwork-assistant\backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt

# 可选：复制环境变量模板
Copy-Item .env.example .env

.\.venv\Scripts\python.exe -m app.run
```

> 克隆后没有 `.env` 属正常：数据库连接串可由 `backend/data/pg.uri` 提供；`JWT_SECRET` 未设置时会在启动日志告警并生成临时随机密钥（进程重启后登录态失效）。公开部署前请务必显式配置。

> Windows 下请使用 `python -m app.run` 启动：该入口会把事件循环切换为 SelectorEventLoop，
> 否则 psycopg 异步连接会报 `ProactorEventLoop` 不兼容。

- API 文档：http://127.0.0.1:8000/docs
- 健康检查：http://127.0.0.1:8000/api/health
- 首次启动会自动建表，并写入 4 个演示用户和 1 个演示项目（`SEED_DEMO=true`）；启动日志会输出每个账号的 UID。
- 业务数据与 LangGraph 检查点都存储在 PostgreSQL；`DATABASE_URL` 留空时读取 `backend/data/pg.uri`，二者都没有时启动直接失败并提示，不会回退 SQLite。

### 4.3 启动前端

```powershell
cd groupwork-assistant\frontend
npm install
npm run dev
```

打开 http://127.0.0.1:5173 ，未登录会自动跳转登录页。演示账号统一初始密码 **`groupwork123`**：

| 姓名 | 邮箱 |
| --- | --- |
| 张三（演示项目队长） | `zhangsan@example.com` |
| 李四 | `lisi@example.com` |
| 王五 | `wangwu@example.com` |
| 赵六 | `zhaoliu@example.com` |

注册入口保持开放，注册成功后自动登录。每个账号在首次创建/启动迁移时会分配 8 位随机 UID（顶栏可见，可复制），项目成员由队长在项目内按 UID/邀请链接添加。
前端请求统一携带 `Authorization: Bearer <JWT>`，token 过期或接口返回 401 时自动清除登录态并回到登录页。

### 4.4 生产构建

```powershell
cd groupwork-assistant\frontend
npm run build      # 产物在 dist/
```

### 4.5 生产部署检查清单

公开部署或交给真实用户前，至少逐项确认：

- [ ] `SEED_DEMO=false`，并清理数据库中已有的演示账号与演示项目；
- [ ] `DEMO_PASSWORD` 改为强密码，或删除演示用户；
- [ ] `JWT_SECRET` 使用随机长字符串（`python -c "import secrets; print(secrets.token_hex(32))"`），不要沿用 `.env.example` 占位值；
- [ ] `CORS_ORIGINS` 收敛为实际前端域名（如 `https://your-domain`），不要使用 `*`；
- [ ] `SCHEDULER_ENABLED=false` 除非确认是单实例部署；多实例请改用独立 worker；
- [ ] `LLM_API_KEY` 只通过环境变量 / 密钥管理服务注入，不写入仓库、镜像或日志；
- [ ] 前端与后端均通过 HTTPS 暴露，并视情况缩短 `JWT_EXPIRE_MINUTES`（如 60 分钟）。

---

## 5. 环境变量

配置位于 `backend/.env`（参考 `.env.example`）：

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `APP_NAME` | 小组作业助手 | 应用名称 |
| `DATABASE_URL` | 空 | PostgreSQL 连接串；留空时读取 `backend/data/pg.uri`。格式 `postgresql+psycopg://...`，**不支持 SQLite** |
| `UPLOAD_DIR` | `./data/uploads` | 上传文件目录 |
| `JWT_SECRET` | 未设置时随机生成并告警 | JWT 签名密钥；缺失或仍是占位值时生成临时密钥，重启后登录态失效。生产必须显式配置随机长字符串 |
| `JWT_EXPIRE_MINUTES` | `720` | 登录 token 有效期（分钟） |
| `DEMO_PASSWORD` | `groupwork123` | 张三/李四/王五/赵六的统一初始密码 |
| `GWA_PG_PORT` | `55432` | 本地 PostgreSQL 固定端口（仅供 `scripts/local_pg.py` 使用） |
| `GWA_PG_START_TIMEOUT` | `90` | 本地 PostgreSQL 启动/恢复等待秒数（仅供启动脚本使用） |
| `LLM_API_KEY` | 空 | 配置后启用 LLM；为空则使用规则引擎 |
| `LLM_BASE_URL` | 空 | OpenAI 兼容接口地址（如自建网关） |
| `LLM_MODEL` | `gpt-4o-mini` | 模型名 |
| `LLM_TIMEOUT_SECONDS` | `120` | LLM 请求超时 |
| `LLM_ENABLE_THINKING` | `false` | 是否保留 Qwen3 的 thinking；关闭可显著降低结构化任务延迟 |
| `CORS_ORIGINS` | `http://127.0.0.1:5173,http://localhost:5173` | 逗号分隔的允许来源；生产改为实际域名，不要使用 `*` |
| `SCHEDULER_ENABLED` | `true` | 是否启动进程内定时巡检 |
| `SCHEDULER_INTERVAL_MINUTES` | `60` | 巡检间隔（分钟） |
| `REMINDER_HOURS_BEFORE_DUE` | `48` | 提前提醒窗口：任务或材料交付在多少小时内视为临期 |
| `SEED_DEMO` | `true` | 首次启动是否写入演示数据 |

> 不配置 LLM 也能完整跑通全链路：拆解、排期、巡检、评审均使用 `agents/heuristics.py` 的确定性规则；
> 配置 `LLM_API_KEY` 后，同样的图节点会优先调用模型，并在输出不合法时自动回退规则引擎。

---

## 6. 数据库模型

| 表 | 作用 |
| --- | --- |
| `users` | 用户与登录信息（8 位唯一 UID、邮箱、bcrypt 密码哈希、头像色） |
| `projects` | 项目、课程、截止时间、作业要求、评分标准、状态 |
| `memberships` | 项目成员与组长角色 |
| `tasks` | 任务、负责人、优先级、进度、受阻标记与原因、起止日期、交付物、评分维度关联（无 status 字段） |
| `task_dependencies` | 任务依赖（用于阻塞检测） |
| `progress_updates` | 进度更新历史 |
| `files` | 要求/材料/最终提交文件，含抽取文本 |
| `change_logs` | 计划发布、任务修改、调整应用、评审等变更审计 |
| `agent_runs` | LangGraph 运行记录、状态快照、interrupt 载荷、结果 |
| `messages` | 项目聊天与 Agent 卡片消息 |
| `reminders` | 巡检产生的提醒（截止、阻塞、材料缺失、调整） |
| `scheduler_runs` | 每次定时/手动巡检的结果 |

---

## 7. 主要 API

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/auth/register` | 注册（name、email、password），返回 JWT 与用户信息 |
| POST | `/api/auth/login` | 登录，body：`email`、`password`，返回 `access_token` |
| POST | `/api/auth/logout` | 登出（JWT 无状态，客户端丢弃 token） |
| GET | `/api/auth/me` | 当前登录用户 |
| GET | `/api/health` | 健康检查（无需登录） |
| GET | `/api/system/info` | LLM/检查点/调度器状态（需登录，含 `llm_last_error`、延迟） |
| GET | `/api/system/llm-check` | 真实调用一次模型，确认 key 与端点可用（需登录，不经过规则兜底） |
| GET | `/api/users/lookup?uid=XXXXXXXX` | 按 UID 精确查询（需登录；只返回 `uid`、`name`、`avatar_color`，不含邮箱/ID） |
| GET/POST | `/api/projects` | 项目列表/创建（创建人自动成为队长；创建时不接收成员列表） |
| GET/PATCH | `/api/projects/{id}` | 项目详情（任务、文件、提醒、最近运行）/更新 |
| POST | `/api/projects/{id}/members` | 按 UID 添加成员，body：`{"uid": "XXXXXXXX"}`（仅队长） |
| DELETE | `/api/projects/{id}/members/{user_id}` | 移除成员（仅队长，不能移除自己）；任务负责人清空为待认领，进度与材料保留，并给队长生成提醒 |
| GET | `/api/projects/{id}/collaborator-candidates` | 合作过的成员（按共同项目推导，排除当前成员，仅成员可见） |
| POST | `/api/projects/{id}/transfer-lead` | 转让队长（仅队长） |
| GET | `/api/projects/{id}/tasks` | 任务列表（含依赖） |
| POST | `/api/projects/{id}/tasks` | 手动新增任务（仅队长） |
| PATCH | `/api/tasks/{id}` | 更新任务：负责人/截止/优先级/依赖仅队长；进度仅负责人，队长只能退回并需 `progress_note` |
| POST | `/api/tasks/{id}/block` | 标记受阻（body：`reason`），负责人可标自己任务，队长可标任意任务 |
| POST | `/api/tasks/{id}/unblock` | 解除受阻，负责人可解自己任务，队长可解任意任务 |
| DELETE | `/api/tasks/{id}` | 归档任务（仅队长） |
| POST | `/api/tasks/{id}/progress` | 提交进度与说明 |
| POST | `/api/projects/{id}/files` | 上传文件（multipart：file、kind、task_id） |
| GET | `/api/files/{id}/download` | 下载文件 |
| GET/POST | `/api/projects/{id}/messages` | 聊天记录 / 发送消息（返回用户消息 + Agent 回复） |
| POST | `/api/projects/{id}/agent/plan` | 启动规划图，通常返回 `waiting_confirmation` |
| POST | `/api/projects/{id}/agent/monitor` | 启动巡检图，通常返回 `waiting_confirmation` |
| POST | `/api/projects/{id}/agent/review` | 启动评审图，返回 `completed` + 评分结果 |
| GET | `/api/projects/{id}/agent/runs?graph=` | 运行历史 |
| POST | `/api/agent/runs/{id}/resume` | 恢复 interrupt，body：`decision`、`feedback`、`plan`/`adjustments` |
| POST | `/api/projects/{id}/scheduler/check` | 立即执行一次巡检并生成提醒 |
| GET | `/api/projects/{id}/reminders` | 提醒列表 |
| PATCH | `/api/reminders/{id}` | 标记已读/已解决 |

除注册、登录与健康检查外，所有接口（含 `/api/system/info`、`/api/system/llm-check`）都需要 `Authorization: Bearer <JWT>`；
后端从 token 解析当前用户，权限判定规则与之前完全一致。

### interrupt 恢复示例

```json
POST /api/agent/runs/1/resume
{
  "decision": "approve",
  "plan": [
    {
      "key": "t1",
      "title": "资料调研与提纲确认",
      "owner_id": 2,
      "due_date": "2026-12-01",
      "priority": "high"
    }
  ]
}
```

`decision` 支持：

- `approve`：确认并继续（规划图写看板；巡检图应用调整）；
- `revise`：带 `feedback` 回到生成节点，重新产出方案/建议；
- `reject`：放弃本次方案，保留看板原状。

---

## 8. 定时巡检

- 使用 APScheduler，默认随 API 进程每 60 分钟执行一次；
- 也可独立运行调度器（API 进程设置 `SCHEDULER_ENABLED=false`，避免重复巡检）：

  ```powershell
  cd groupwork-assistant\backend
  .\.venv\Scripts\python.exe -m app.scheduler.worker
  ```

- 扫描 `active` / `review` / `planning` 且有截止时间的项目；
- 检测：逾期、临期低进度、任务阻塞、前置依赖未完成、未分配负责人、应交付未上传材料、整体截止风险；
- 对高/中风险问题生成去重提醒（`reminders`），记录 `scheduler_runs` 与 `change_logs`；
- 手动入口：巡检页「立即定时检查」或 `POST /api/projects/{id}/scheduler/check`；
- 需要更高可靠性时，可把 `scheduler/worker.py` 拆成独立 worker 进程，或用 Celery/Redis 队列替换。

---

## 9. 权限与队长机制

**角色定义**：项目队长即 `projects.owner_id`。建项目的人默认为队长；可在项目头部点「转让队长」（或调用 `POST /api/projects/{id}/transfer-lead`）转让，转让时同步 `memberships.role`。

| 操作 | 队长 | 普通成员 | 非项目成员 |
| --- | --- | --- | --- |
| 查看项目、看板、材料、聊天、评审结果 | ✅ | ✅ | ❌ 403 |
| 更新任务进度、进度说明 | 仅本人负责的任务 | 仅本人负责的任务 | ❌ 403 |
| 退回进度（把 100% 改回未完成） | ✅ 任意任务，必须填写说明 | ❌ 403 | ❌ 403 |
| 标记/解除受阻 | ✅ 任意任务 | 仅本人负责的任务 | ❌ 403 |
| 改派负责人、改截止/优先级/交付物、调依赖、增删任务 | ✅ | ❌ 403 | ❌ 403 |
| 上传作业要求、最终提交 | ✅ | ❌ 403 | ❌ 403 |
| 上传阶段材料、附件 | ✅ 任意任务 | 仅关联本人负责的任务 | ❌ 403 |
| 删除文件 | ✅ 任意 | 仅自己上传的 | ❌ 403 |
| 生成/确认/搁置 Agent 方案、发起 Agent 巡检与评审 | ✅ | ❌ 403 | ❌ 403 |
| 立即定时检查、标记提醒已读、聊天发言 | ✅ | ✅ | ❌ 403 |
| 添加成员（按 UID）、移除成员、修改项目设置、转让队长 | ✅ | ❌ 403 | ❌ 403 |

**UID 邀请机制**：每个用户拥有 8 位随机 UID（字符集 `ABCDEFGHJKLMNPQRSTUVWXYZ23456789`，不可枚举、非自增，数据库唯一索引保证），存量用户在后端启动迁移时自动回填。系统不提供全站用户列表或模糊搜索，只有 `GET /api/users/lookup?uid=` 精确查询，且只返回昵称、头像色与 UID。队长在「成员管理」中输入 UID 或粘贴 `/invite/<uid>` 邀请链接，先看到对方昵称与头像确认，再添加；「合作过的成员」按历史共同项目数量推导，仅用于快捷重复组队，不是好友关系。用户在顶栏即可看到并复制自己的 UID / 邀请链接。

**看板与状态**：任务不再保存 `status`，状态由进度推导——0% 未开始、1–99% 进行中、100% 已完成。看板是单一列表（按截止时间升序、同一天内高优先级靠前），没有状态列，也没有「100% 待验收」状态。「受阻」是独立标记，可叠加在任意进度上并记录原因/时间/标记人；队长在看板顶部能看到受阻任务入口。

**移除队员**：队长可在成员管理中移除成员（不能移除自己，需先转让队长）。被移除成员名下的任务不删除、进度不重置，仅清空负责人并标记为「待认领」，材料与上传记录保留；移除后为队长生成一条提醒列出受影响任务，看板顶部出现「待认领 N 个」入口，队长可在任务抽屉中改派给其他成员。变更记录写入 `change_logs`（`action=member_removed`），包含操作者、被移除成员、时间与受影响任务；被移除成员的后续请求返回 403，项目列表也不再出现该项目。移除后队长仍可按 UID 再次邀请该成员，重新加入不会自动恢复原任务负责人。

**多标签独立登录**：登录 token 存放在 `sessionStorage`，按标签页隔离。同一浏览器可同时打开多个标签页分别登录不同账号，互不覆盖；关闭标签页后该页登录态结束，其他标签页不受影响。这样既支持双账号并行测试，也不会出现「界面显示 A 账号、请求却使用 B 账号 token」的错位。

- 校验在路由与服务层执行（`app/services/access.py` + `app/services/tasks.py` 的字段级规则），越权返回 403，前端置灰/只读只是提示。
- 进度只认任务负责人：`POST /api/tasks/{id}/progress` 仅本人可调用；`PATCH /api/tasks/{id}` 中队长可以退回进度（只能调低且必须带 `progress_note`），但不能替负责人提高进度；`due_date/owner_id/priority/depends_on/title/deliverable` 只认队长。
- 队长可以不依赖 Agent 手动编排：在「分工确认」页展开「队长手动编排看板」，增删任务、改派、改期、调优先级与依赖，点「保存并写入看板」直接落库。
- 越权回归脚本：`python scripts/check_permissions.py`（需后端运行；脚本会自动登录演示账号并注册一个外部用户，覆盖未登录 401、无效 token 401、允许/拒绝两类共 50+ 条用例，并验证 UID 精确查询、错误 UID 404、无全站用户接口、邀请链接添加、合作成员列表与移除成员后的待认领/提醒/留痕/失权行为）。

---

## 10. 演示流程

1. 打开前端，未登录时先用演示账号登录（如 `zhangsan@example.com` / `groupwork123`）；
2. 在首页新建项目（或使用演示项目），填写作业要求、评分标准与截止时间；创建后在项目头部「成员管理」里按 UID / 邀请链接添加组员；
3. 进入「分工确认」→「生成分工方案」：
   - Agent 提取评分维度、拆解 6-8 个任务、分配负责人、倒排期；
   - 页面展示可编辑的任务表；修改负责人/截止日期后点「确认并写入看板」；
4. 回到「项目看板」，点击任务卡片更新进度；在「材料」页上传阶段材料并关联任务；
5. 进入「巡检与评审」→「Agent 巡检并给建议」，确认调整后截止日期/负责人写回任务；
6. 上传最终提交件后点「按评分标准评审」，查看分项得分、缺失项与提交前建议；
7. 在「聊天」页询问进度、风险或下一步动作。

---

## 11. 真实模型端到端验收（可选）

配置好 `LLM_API_KEY` 并启动后端后，可以直接运行仓库内的验收脚本：

```powershell
cd backend
.\.venv\Scripts\python.exe scripts\e2e_llm.py
```

脚本会自动用张三（`zhangsan@example.com` / `groupwork123`）登录并获取 JWT，再新建两个项目，
依次跑规划 → 修改意见 → 确认写看板 → 巡检调整 → 上传材料 → 评分评审 → 聊天 → 定时检查，
并断言每个阶段 `generated_by == "llm"`（规划另校验 `extraction_by == "llm"`）、结束时 `llm_last_error` 为空；
任一断言失败会打印对应阶段的 JSON，便于定位模型输出格式问题。

---

## 12. 设计说明与已知限制

**分层取舍**

- API 层只做参数校验与依赖注入，业务规则在 `services`，Agent 规则在 `agents/heuristics.py`，提示词独立在 `agents/prompts/`；
- 节点内的数据库读写通过独立 session 完成，保证 LangGraph 重放节点时幂等（interrupt 节点无副作用）；
- 运行结果同时写入 `agent_runs`（可查询）和 `messages`（聊天卡片），`change_logs` 保留审计轨迹。

**当前限制**

- 登录使用 JWT（`HS256`），服务端不保存会话；登出由客户端丢弃 token 完成，token 在过期前仍有效，生产可加黑名单/短有效期与刷新机制；
- 文件存储在本地磁盘，生产建议替换为对象存储（S3/OSS）并做病毒扫描；
- PostgreSQL 建表使用 `create_all` + `scripts/migrate.py`（幂等补齐字段），复杂结构变更建议后续接入 Alembic；
- 定时巡检为单进程调度，多实例部署需加分布式锁或独立 worker；
- 聊天为请求-响应模式，未接 WebSocket 实时推送；
- LLM 未配置时评审分数基于任务完成度与材料情况的启发式估计，不等于真实教师评分。

**重置演示数据**

```powershell
# 停止后端 / PostgreSQL 后
# Docker 方式：
docker compose down -v
# 本地 pgserver 方式：删除数据目录
Remove-Item -Recurse -Force backend\data\pgdata
```

再次启动会重新建表并写入演示用户与演示项目（统一初始密码 `groupwork123`）。

---

## 13. 许可证

本项目采用 [MIT License](LICENSE) 发布，版权归 Dearcomposer 所有（2026）。

