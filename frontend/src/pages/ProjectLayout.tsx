import { useCallback, useEffect, useState } from "react";
import { Link, NavLink, Outlet, useOutletContext, useParams } from "react-router-dom";

import { api, ProjectDetail } from "../api";
import MemberManager from "../components/MemberManager";
import { TopBar } from "../components/TopBar";
import { useApp } from "../context";
import { PROJECT_STATUS_LABELS, daysLeft, formatDate, initials } from "../utils";

export interface ProjectContextValue {
  project: ProjectDetail;
  refresh: () => Promise<void>;
  isLead: boolean;
}

export function useProject(): ProjectContextValue {
  return useOutletContext<ProjectContextValue>();
}

export default function ProjectLayout() {
  const { projectId } = useParams();
  const { currentUser } = useApp();
  const [project, setProject] = useState<ProjectDetail | null>(null);
  const [error, setError] = useState("");
  const [transferOpen, setTransferOpen] = useState(false);
  const [membersOpen, setMembersOpen] = useState(false);
  const [targetId, setTargetId] = useState<string>("");
  const [transferBusy, setTransferBusy] = useState(false);
  const [transferError, setTransferError] = useState("");
  const id = Number(projectId);

  const load = useCallback(async () => {
    try {
      const detail = await api.getProject(id);
      setProject(detail);
      setError("");
    } catch (err) {
      setError((err as Error).message);
    }
  }, [id]);

  useEffect(() => {
    // 登录态确定后再请求项目详情；token 失效时由请求层统一回到登录页
    if (currentUser) void load();
  }, [load, currentUser]);

  if (error) {
    return (
      <>
        <TopBar />
        <main className="page">
          <div className="alert error">{error}</div>
          <Link className="btn ghost" to="/">
            返回项目列表
          </Link>
        </main>
      </>
    );
  }

  if (!project) {
    return (
      <>
        <TopBar />
        <main className="page">
          <div className="empty-card">正在加载项目…</div>
        </main>
      </>
    );
  }

  const left = daysLeft(project.deadline);
  // 待确认事项独立查询：不会因为之后又跑了一次评审而丢掉仍在等待确认的分工/巡检。
  const pendingRuns =
    project.pending_runs ??
    (project.latest_run?.status === "waiting_confirmation" ? [project.latest_run] : []);
  const isLead = currentUser != null && project.owner_id === currentUser.id;
  const leadMember =
    project.members.find((member) => member.user_id === project.owner_id) ??
    project.members.find((member) => member.role === "lead");

  const transfer = async () => {
    if (!targetId) return;
    setTransferBusy(true);
    setTransferError("");
    try {
      await api.transferLead(project.id, Number(targetId));
      setTransferOpen(false);
      setTargetId("");
      await load();
    } catch (err) {
      setTransferError((err as Error).message);
    } finally {
      setTransferBusy(false);
    }
  };

  return (
    <>
      <TopBar />
      <main className="page project-page">
        <div className="project-head">
          <div className="project-head-main">
            <Link to="/" className="back-link">
              返回项目列表
            </Link>
            <div className="title-row">
              <h1>{project.title}</h1>
              <span className={`pill status-${project.status}`}>
                {PROJECT_STATUS_LABELS[project.status] ?? project.status}
              </span>
            </div>
            <p className="muted">
              {project.course || "未填写课程"} · 截止 {formatDate(project.deadline)}
              {left !== null ? ` · 剩余 ${left} 天` : ""}
            </p>
          </div>
          <div className="project-head-stats">
            <div>
              <strong>{project.stats.progress_percent}%</strong>
              <span>整体进度</span>
            </div>
            <div>
              <strong>
                {project.stats.done_tasks}/{project.stats.total_tasks}
              </strong>
              <span>任务完成</span>
            </div>
            <div className={project.stats.overdue_tasks ? "danger-text" : ""}>
              <strong>{project.stats.overdue_tasks}</strong>
              <span>逾期</span>
            </div>
            <div>
              <strong>{project.stats.file_count}</strong>
              <span>材料</span>
            </div>
          </div>
        </div>

        <div className="project-subbar">
          <div className="avatar-stack">
            {project.members.map((member) => (
              <span
                key={member.user_id}
                className="avatar"
                style={{ background: member.avatar_color }}
                title={`${member.name}${member.user_id === project.owner_id ? "（队长）" : ""}`}
              >
                {initials(member.name)}
              </span>
            ))}
          </div>
          <span className="muted small">队长：{leadMember?.name ?? "未设置"}</span>
          {isLead && (
            <button className="btn ghost small-btn" onClick={() => setMembersOpen(true)}>
              成员管理
            </button>
          )}
          {isLead && project.members.length > 1 && (
            <button className="btn ghost small-btn" onClick={() => setTransferOpen((open) => !open)}>
              转让队长
            </button>
          )}
          {pendingRuns.map((run) => {
            const isPlanning = run.graph === "planning";
            const label = isPlanning ? "分工方案" : "巡检调整";
            return (
              <Link
                key={run.id}
                to={isPlanning ? "plan" : "insights"}
                className="waiting-banner"
              >
                {isLead
                  ? `「${label}」等待你确认，点击处理`
                  : `「${label}」等待队长确认，点击查看`}
              </Link>
            );
          })}
        </div>

        {transferOpen && (
          <div className="panel">
            <div className="panel-head">
              <h3>转让队长</h3>
              <button className="btn ghost small-btn" onClick={() => setTransferOpen(false)}>
                关闭
              </button>
            </div>
            <p className="muted small">
              转让后你会变成普通成员，只能填写自己任务的进度；新队长可以编排分工、改期改派和确认 Agent 方案。
            </p>
            <div className="inline-actions">
              <select value={targetId} onChange={(event) => setTargetId(event.target.value)}>
                <option value="">选择新队长</option>
                {project.members
                  .filter((member) => member.user_id !== project.owner_id)
                  .map((member) => (
                    <option key={member.user_id} value={member.user_id}>
                      {member.name}
                    </option>
                  ))}
              </select>
              <button className="btn primary" disabled={transferBusy || !targetId} onClick={transfer}>
                {transferBusy ? "转让中…" : "确认转让"}
              </button>
            </div>
            {transferError && <div className="alert error">{transferError}</div>}
          </div>
        )}

        <nav className="tabs">
          <NavLink end to=".">
            项目看板
          </NavLink>
          <NavLink to="plan">分工确认</NavLink>
          <NavLink to="chat">聊天</NavLink>
          <NavLink to="files">
            材料
            {project.files.length > 0 && <span className="tab-count">{project.files.length}</span>}
          </NavLink>
          <NavLink to="insights">
            巡检与评审
            {project.reminders.length > 0 && <span className="tab-count warn">{project.reminders.length}</span>}
          </NavLink>
        </nav>

        <Outlet context={{ project, refresh: load, isLead } satisfies ProjectContextValue} />
      </main>

      {membersOpen && isLead && currentUser && (
        <MemberManager
          project={project}
          currentUser={currentUser}
          onClose={() => setMembersOpen(false)}
          onChanged={load}
        />
      )}
    </>
  );
}
