import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";

import { AgentRun, Plan, PlanTask, api } from "../api";
import ManualPlanEditor from "../components/ManualPlanEditor";
import { formatDate, runErrorText, runStatusLabel } from "../utils";
import { useProject } from "./ProjectLayout";

const cloneTasks = (plan?: Plan | null): PlanTask[] =>
  (plan?.tasks ?? []).map((task) => ({ ...task, rubric_refs: [...task.rubric_refs], depends_on_keys: [...task.depends_on_keys] }));

interface PlanDiff {
  added: { title: string; owner_name: string; due_date: string }[];
  modified: {
    task_id: number;
    title: string;
    progress: number;
    changes: { field: string; from: string; to: string }[];
  }[];
  removed: { task_id: number; title: string; progress: number }[];
  kept_count: number;
}

export default function PlanPage() {
  const { project, refresh, isLead } = useProject();
  const navigate = useNavigate();
  const [runs, setRuns] = useState<AgentRun[]>([]);
  const [edited, setEdited] = useState<PlanTask[]>([]);
  const [feedback, setFeedback] = useState("");
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  const latest = runs[0];

  const loadRuns = async () => {
    setLoading(true);
    try {
      const list = await api.listRuns(project.id, "planning");
      setRuns(list);
      setEdited(cloneTasks(list[0]?.interrupt?.plan as Plan | undefined));
      setError("");
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadRuns();
  }, [project.id, project.tasks.length]);

  const plan = latest?.interrupt?.plan as Plan | undefined;
  const diff = latest?.interrupt?.diff as PlanDiff | undefined;
  const waiting = latest?.status === "waiting_confirmation";
  const generatedBy = plan?.generated_by === "llm" ? "LLM" : "规则引擎（未配置 LLM 时的兜底）";

  const updateTask = (key: string, patch: Partial<PlanTask>) => {
    setEdited((prev) => prev.map((task) => (task.key === key ? { ...task, ...patch } : task)));
  };

  const start = async (regenerate = false) => {
    setBusy("start");
    setError("");
    try {
      await api.startPlan(project.id);
      await loadRuns();
      await refresh();
      if (regenerate) setFeedback("");
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy("");
    }
  };

  const decide = async (decision: "approve" | "revise" | "reject") => {
    if (!latest) return;
    if (decision === "reject" && !window.confirm("确认搁置这一版分工方案吗？看板不会变化。")) return;
    setBusy(decision);
    setError("");
    try {
      const payload: Record<string, unknown> = { decision };
      if (feedback.trim()) payload.feedback = feedback.trim();
      if (decision === "approve") {
        payload.plan = edited.map((task) => ({
          key: task.key,
          task_id: task.task_id ?? null,
          title: task.title,
          description: task.description,
          owner_id: task.owner_id,
          owner_name: task.owner_name,
          priority: task.priority,
          estimated_hours: task.estimated_hours,
          start_date: task.start_date,
          due_date: task.due_date,
          deliverable: task.deliverable,
          rubric_refs: task.rubric_refs,
          depends_on_keys: task.depends_on_keys,
        }));
      }
      const run = await api.resumeRun(latest.id, payload);
      await loadRuns();
      await refresh();
      if (decision === "approve" && run.status === "completed") {
        navigate(".");
      }
      if (decision === "reject") {
        setFeedback("");
      }
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy("");
    }
  };

  const summary = useMemo(() => {
    if (!waiting) return null;
    return (
      <div className="plan-summary">
        <div>
          <span className="eyebrow">Agent 方案摘要</span>
          <p>{plan?.summary || edited.length + " 个任务"}</p>
        </div>
        <div className="plan-tags">
          <span className="pill">{edited.length} 个任务</span>
          <span className="pill">生成方式：{generatedBy}</span>
          {plan?.risks?.length ? <span className="pill warn">{plan.risks.length} 条风险提示</span> : null}
        </div>
      </div>
    );
  }, [waiting, plan, edited.length, generatedBy]);

  return (
    <section>
      <div className="board-toolbar">
        <div>
          <h2>分工确认</h2>
          <p className="muted small">
            {isLead
              ? "你可以让 Agent 生成方案后修改确认，也可以直接用浏览器下方的「队长手动编排看板」增删任务、改派改期，不依赖 Agent。"
              : "分工方案由队长生成和确认；你可以查看方案内容，等待队长确认后任务会写入看板。"}
          </p>
        </div>
        <button
          className="btn primary"
          onClick={() => start(true)}
          disabled={busy !== "" || !project.members.length || !isLead}
          title={!isLead ? "只有队长可以生成分工方案" : undefined}
        >
          {busy === "start" ? "生成中…" : runs.length ? "重新生成方案" : "生成分工方案"}
        </button>
      </div>

      {error && <div className="alert error">{error}</div>}
      {!isLead && (
        <div className="alert info">只有队长可以生成、修改和确认分工方案；你可以在看板更新自己任务的进度。</div>
      )}
      {isLead && (
        <ManualPlanEditor
          project={project}
          onSaved={async () => {
            await refresh();
            await loadRuns();
          }}
        />
      )}

      <details className="source-panel">
        <summary>查看 Agent 读取到的作业要求与评分标准</summary>
        <div className="source-grid">
          <div>
            <h4>作业要求</h4>
            <pre>{project.requirement_text || "未填写，可在创建项目时补充或上传要求文件"}</pre>
          </div>
          <div>
            <h4>评分标准</h4>
            <pre>{project.rubric_text || "未填写，将使用默认评分模板"}</pre>
          </div>
        </div>
      </details>

      {loading ? (
        <div className="empty-card">正在读取 Agent 运行记录…</div>
      ) : !latest ? (
        <div className="empty-card">
          <h3>还没有分工方案</h3>
          <p>Agent 会先提取要求与评分维度，再拆解任务、分配负责人并倒排期。生成后会在这里等待你确认。</p>
          <button
            className="btn primary"
            onClick={() => start()}
            disabled={busy !== "" || !isLead}
            title={!isLead ? "只有队长可以生成分工方案" : undefined}
          >
            生成分工方案
          </button>
        </div>
      ) : waiting ? (
        <>
          {summary}
          {diff && (diff.added.length > 0 || diff.modified.length > 0 || diff.removed.length > 0) && (
            <div className="panel plan-diff">
              <div className="panel-head">
                <h3>发布后的看板变化</h3>
                <span className="muted small">
                  延续任务保留原 ID、进度与附件；只有「移除」的任务会被归档
                </span>
              </div>
              <div className="plan-diff-grid">
                <div className="diff-col diff-added">
                  <strong>新增 {diff.added.length} 个</strong>
                  {diff.added.length ? (
                    <ul>
                      {diff.added.map((item, index) => (
                        <li key={`${item.title}-${index}`}>
                          {item.title}
                          <span className="muted small"> · {item.owner_name} · {item.due_date || "未定"}</span>
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <span className="muted small">无</span>
                  )}
                </div>
                <div className="diff-col diff-modified">
                  <strong>修改 {diff.modified.length} 个</strong>
                  {diff.modified.length ? (
                    <ul>
                      {diff.modified.map((item) => (
                        <li key={item.task_id}>
                          {item.title}
                          <span className="muted small">（任务 #{item.task_id}，进度 {item.progress}% 保留）</span>
                          <ul className="diff-changes">
                            {item.changes.map((change) => (
                              <li key={`${item.task_id}-${change.field}`}>
                                {change.field}：{change.from || "空"} → {change.to || "空"}
                              </li>
                            ))}
                          </ul>
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <span className="muted small">无</span>
                  )}
                </div>
                <div className="diff-col diff-removed">
                  <strong>移除 {diff.removed.length} 个</strong>
                  {diff.removed.length ? (
                    <ul>
                      {diff.removed.map((item) => (
                        <li key={item.task_id}>
                          {item.title}
                          <span className="muted small">（任务 #{item.task_id} 将被归档，历史附件保留）</span>
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <span className="muted small">无</span>
                  )}
                </div>
              </div>
            </div>
          )}
          <div className="plan-table-wrap">
            <table className="plan-table">
              <thead>
                <tr>
                  <th>任务</th>
                  <th>负责人</th>
                  <th>截止</th>
                  <th>优先级</th>
                  <th>交付物</th>
                  <th>依赖</th>
                </tr>
              </thead>
              <tbody>
                {edited.map((task) => (
                  <tr key={task.key}>
                    <td>
                      <input
                        className="cell-input title"
                        value={task.title}
                        disabled={!isLead}
                        onChange={(event) => updateTask(task.key, { title: event.target.value })}
                      />
                      <span className="cell-hint">
                        {task.task_id ? `延续任务 #${task.task_id}` : "新增任务"} · {task.estimated_hours}h ·{" "}
                        {task.rubric_refs.join("、") || "通用"}
                      </span>
                    </td>
                    <td>
                      <select
                        value={task.owner_id ?? ""}
                        disabled={!isLead}
                        onChange={(event) => {
                          const ownerId = event.target.value ? Number(event.target.value) : null;
                          const member = project.members.find((item) => item.user_id === ownerId);
                          updateTask(task.key, {
                            owner_id: ownerId,
                            owner_name: member?.name ?? "待认领",
                          });
                        }}
                      >
                        <option value="">待认领</option>
                        {project.members.map((member) => (
                          <option key={member.user_id} value={member.user_id}>
                            {member.name}
                          </option>
                        ))}
                      </select>
                    </td>
                    <td>
                      <input
                        type="date"
                        value={task.due_date?.slice(0, 10) ?? ""}
                        disabled={!isLead}
                        onChange={(event) => updateTask(task.key, { due_date: event.target.value })}
                      />
                    </td>
                    <td>
                      <select
                        value={task.priority}
                        disabled={!isLead}
                        onChange={(event) => updateTask(task.key, { priority: event.target.value as PlanTask["priority"] })}
                      >
                        <option value="high">高</option>
                        <option value="medium">中</option>
                        <option value="low">低</option>
                      </select>
                    </td>
                    <td>
                      <input
                        className="cell-input"
                        value={task.deliverable}
                        disabled={!isLead}
                        onChange={(event) => updateTask(task.key, { deliverable: event.target.value })}
                      />
                    </td>
                    <td className="muted small">{task.depends_on_keys.join("、") || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="plan-detail-grid">
            <div className="panel">
              <h3>阶段检查点</h3>
              {(plan?.checkpoints ?? []).map((checkpoint, index) => (
                <div key={`${checkpoint.date}-${index}`} className="checkpoint">
                  <span>{formatDate(checkpoint.date)}</span>
                  {checkpoint.goal}
                </div>
              ))}
              {!plan?.checkpoints?.length && <p className="muted">暂无检查点</p>}
            </div>
            <div className="panel">
              <h3>风险提示</h3>
              {(plan?.risks ?? []).length ? (
                <ul className="risk-list">
                  {plan!.risks.map((risk) => (
                    <li key={risk}>{risk}</li>
                  ))}
                </ul>
              ) : (
                <p className="muted">未识别到明显排期风险</p>
              )}
            </div>
          </div>

          {isLead ? (
            <div className="confirm-bar">
              <label className="field feedback-field">
                <span>修改意见（选填，提交后会重新生成方案）</span>
                <textarea
                  rows={2}
                  value={feedback}
                  onChange={(event) => setFeedback(event.target.value)}
                  placeholder="例如：周三前要完成初稿；把格式规范交给李四"
                />
              </label>
              <div className="confirm-actions">
                <button className="btn ghost danger" onClick={() => decide("reject")} disabled={busy !== ""}>
                  搁置方案
                </button>
                <button
                  className="btn ghost"
                  onClick={() => decide("revise")}
                  disabled={busy !== "" || !feedback.trim()}
                >
                  {busy === "revise" ? "重新生成中…" : "按意见重做"}
                </button>
                <button className="btn primary" onClick={() => decide("approve")} disabled={busy !== ""}>
                  {busy === "approve" ? "写入中…" : "确认并写入看板"}
                </button>
              </div>
            </div>
          ) : (
            <div className="alert info">方案已生成，等待队长确认或搁置；确认后任务会自动写入看板。</div>
          )}
        </>
      ) : (
        <div className="panel">
          <div className="run-result-head">
            <h3>最近一次规划运行</h3>
            <span className={`pill run-${latest.status}`}>{runStatusLabel(latest.status)}</span>
          </div>
          {latest.status === "failed" ? (
            <div className="alert error">{runErrorText(latest.error)}</div>
          ) : latest.result?.published ? (
            <>
              <p>{latest.result.summary}</p>
              <div className="result-stats">
                <div>
                  <strong>{latest.result.task_count}</strong>
                  <span>已写入任务</span>
                </div>
                {latest.result.checkpoints?.map((checkpoint: { date: string; goal: string }) => (
                  <div key={checkpoint.date}>
                    <strong>{formatDate(checkpoint.date)}</strong>
                    <span>{checkpoint.goal}</span>
                  </div>
                ))}
              </div>
              <div className="inline-actions">
                <button
                  className="btn primary"
                  onClick={() => start(true)}
                  disabled={busy !== "" || !isLead}
                  title={!isLead ? "只有队长可以生成分工方案" : undefined}
                >
                  生成新一版方案
                </button>
                <button className="btn ghost" onClick={() => navigate(".")}>
                  回到看板
                </button>
              </div>
            </>
          ) : (
            <p className="muted">这一版方案未发布。你可以重新生成。</p>
          )}
        </div>
      )}
    </section>
  );
}
