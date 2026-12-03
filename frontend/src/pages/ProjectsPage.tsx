import { FormEvent, useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";

import { MyNextSteps, api, Project } from "../api";
import { TopBar } from "../components/TopBar";
import { useApp } from "../context";
import { PROJECT_STATUS_LABELS, daysLeft, formatDate, initials } from "../utils";

function defaultDeadline(): string {
  const date = new Date();
  date.setDate(date.getDate() + 14);
  date.setHours(23, 59, 0, 0);
  const pad = (value: number) => String(value).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(
    date.getMinutes()
  )}`;
}

const EMPTY_FORM = {
  title: "",
  course: "",
  description: "",
  deadline: defaultDeadline(),
  requirement_text: "",
  rubric_text: "",
};

export default function ProjectsPage() {
  const { currentUser } = useApp();
  const navigate = useNavigate();
  const [projects, setProjects] = useState<Project[]>([]);
  const [nextSteps, setNextSteps] = useState<MyNextSteps | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [showForm, setShowForm] = useState(false);
  const [form, setForm] = useState({ ...EMPTY_FORM });
  const [submitting, setSubmitting] = useState(false);

  const load = () => {
    setLoading(true);
    Promise.all([api.listProjects(), api.myNextSteps()])
      .then(([projectList, steps]) => {
        setProjects(projectList);
        setNextSteps(steps);
      })
      .catch((err: Error) => setError(err.message))
      .finally(() => setLoading(false));
  };

  useEffect(() => {
    // 登录态确定后再请求项目列表；未登录由路由守卫直接跳转登录页
    if (currentUser) load();
  }, [currentUser]);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!form.title.trim()) {
      setError("请填写项目标题");
      return;
    }
    setSubmitting(true);
    setError("");
    try {
      const project = await api.createProject({
        title: form.title,
        course: form.course,
        description: form.description,
        deadline: form.deadline ? new Date(form.deadline).toISOString() : null,
        requirement_text: form.requirement_text,
        rubric_text: form.rubric_text,
      });
      navigate(`/projects/${project.id}/plan`);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <>
      <TopBar />
      <main className="page">
        <section className="hero">
          <div>
            <p className="eyebrow">LangGraph 驱动的协作 Agent</p>
            <h1>小组作业，别再最后一天才发现拼不起来</h1>
            <p className="hero-sub">
              上传要求与评分标准，Agent 拆解任务、给出分工排期，人工确认后写入看板；
              定时巡检延期、依赖阻塞和材料缺失，按评分标准做交付前检查。
            </p>
          </div>
          <button className="btn primary large" onClick={() => setShowForm(true)}>
            新建小组项目
          </button>
        </section>

        <section className="section-head">
          <h2>我的项目</h2>
          <span className="muted">{projects.length} 个项目</span>
        </section>

        {error && <div className="alert error">{error}</div>}

        <section className="next-steps">
          <div className="section-head">
            <h2>我的下一步</h2>
            <span className="muted">今天轮到我做什么</span>
          </div>
          {!nextSteps ? (
            <div className="empty-card">正在整理你的待办…</div>
          ) : (
            (() => {
              const groups = [
                { title: "即将到期", items: nextSteps.due_soon },
                { title: "上游已交付，可以开工", items: nextSteps.ready_to_start },
                { title: "需要我补充材料", items: nextSteps.needs_more },
              ].filter((group) => group.items.length > 0);
              if (groups.length === 0) {
                return (
                  <div className="empty-card">
                    今天没有待处理事项。可以到项目里看看全组进度，或提前准备后续材料。
                  </div>
                );
              }
              return (
                <div className="next-steps-grid">
                  {groups.map((group) => (
                    <div key={group.title} className="next-step-group">
                      <div className="next-step-head">
                        <strong>{group.title}</strong>
                        <span className="pill">{group.items.length}</span>
                      </div>
                      {group.items.map((item) => (
                        <Link
                          key={`${item.kind}-${item.project_id}-${item.task_id}-${item.upstream_task_id ?? ""}`}
                          className="next-step-item"
                          to={`/projects/${item.project_id}?task=${item.task_id}`}
                        >
                          <span className="next-step-project">{item.project_title}</span>
                          <strong>{item.task_title}</strong>
                          <span className="muted small">{item.message}</span>
                        </Link>
                      ))}
                    </div>
                  ))}
                </div>
              );
            })()
          )}
        </section>

        <section className="section-head">
          <h2>我的项目</h2>
          <span className="muted">{projects.length} 个项目</span>
        </section>

        {loading ? (
          <div className="empty-card">正在加载项目…</div>
        ) : projects.length === 0 ? (
          <div className="empty-card">
            <p>还没有项目。点击「新建小组项目」，填写作业要求和评分标准开始。</p>
          </div>
        ) : (
          <div className="project-grid">
            {projects.map((project) => {
              const left = daysLeft(project.deadline);
              return (
                <Link key={project.id} to={`/projects/${project.id}`} className="project-card">
                  <div className="project-card-top">
                    <span className={`pill status-${project.status}`}>
                      {PROJECT_STATUS_LABELS[project.status] ?? project.status}
                    </span>
                    <span className={`deadline-chip ${left !== null && left <= 3 ? "urgent" : ""}`}>
                      {project.deadline ? (left === 0 ? "今天截止" : `剩 ${left} 天`) : "未设截止"}
                    </span>
                  </div>
                  <h3>{project.title}</h3>
                  <p className="muted small">
                    {project.course || "未填写课程"} · 截止 {formatDate(project.deadline)}
                  </p>
                  <div className="progress-line">
                    <div className="progress-track">
                      <div className="progress-fill" style={{ width: `${project.stats.progress_percent}%` }} />
                    </div>
                    <span>{project.stats.progress_percent}%</span>
                  </div>
                  <div className="project-meta">
                    <div className="avatar-stack">
                      {project.members.slice(0, 4).map((member) => (
                        <span
                          key={member.user_id}
                          className="avatar"
                          style={{ background: member.avatar_color }}
                          title={member.name}
                        >
                          {initials(member.name)}
                        </span>
                      ))}
                    </div>
                    <span className="muted small">
                      {project.stats.done_tasks}/{project.stats.total_tasks} 任务完成
                      {project.stats.overdue_tasks ? ` · ${project.stats.overdue_tasks} 逾期` : ""}
                    </span>
                  </div>
                </Link>
              );
            })}
          </div>
        )}
      </main>

      {showForm && (
        <div className="modal-backdrop" onClick={() => setShowForm(false)}>
          <form className="modal-card wide" onClick={(event) => event.stopPropagation()} onSubmit={submit}>
            <div className="modal-head">
              <h2>新建小组项目</h2>
              <button type="button" className="icon-btn" onClick={() => setShowForm(false)}>
                关闭
              </button>
            </div>
            <div className="form-grid">
              <label className="field">
                <span>项目标题 *</span>
                <input
                  value={form.title}
                  onChange={(event) => setForm({ ...form, title: event.target.value })}
                  placeholder="例如：生成式 AI 对大学生学习方式的影响"
                />
              </label>
              <label className="field">
                <span>课程</span>
                <input
                  value={form.course}
                  onChange={(event) => setForm({ ...form, course: event.target.value })}
                  placeholder="例如：新媒体研究"
                />
              </label>
              <label className="field">
                <span>截止时间</span>
                <input
                  type="datetime-local"
                  value={form.deadline}
                  onChange={(event) => setForm({ ...form, deadline: event.target.value })}
                />
              </label>
              <label className="field">
                <span>一句话说明</span>
                <input
                  value={form.description}
                  onChange={(event) => setForm({ ...form, description: event.target.value })}
                  placeholder="交付物、考察重点等"
                />
              </label>
              <label className="field span-2">
                <span>作业要求</span>
                <textarea
                  rows={4}
                  value={form.requirement_text}
                  onChange={(event) => setForm({ ...form, requirement_text: event.target.value })}
                  placeholder="粘贴作业要求，或稍后在材料页上传要求文件"
                />
              </label>
              <label className="field span-2">
                <span>评分标准</span>
                <textarea
                  rows={3}
                  value={form.rubric_text}
                  onChange={(event) => setForm({ ...form, rubric_text: event.target.value })}
                  placeholder={'例如：内容完整性 30%\n结构与逻辑 25%\n格式与引用 15%'}
                />
              </label>
              <div className="field span-2">
                <span>组员</span>
                <p className="muted small member-hint">
                  创建后你将成为队长；其他成员在项目页「成员管理」中按 UID 或邀请链接添加，避免看到全站用户。
                </p>
              </div>
            </div>
            {error && <div className="alert error">{error}</div>}
            <div className="modal-actions">
              <button type="button" className="btn ghost" onClick={() => setShowForm(false)}>
                取消
              </button>
              <button type="submit" className="btn primary" disabled={submitting}>
                {submitting ? "创建中…" : "创建并开始规划"}
              </button>
            </div>
          </form>
        </div>
      )}
    </>
  );
}
