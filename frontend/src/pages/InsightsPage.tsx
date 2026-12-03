import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";

import { Adjustment, AgentRun, Finding, Review, api } from "../api";
import { ACTION_LABELS, REMINDER_KIND_LABELS, formatDate, formatDateTime, runStatusLabel } from "../utils";
import { useProject } from "./ProjectLayout";

interface CheckResult {
  summary: string;
  findings: Finding[];
  reminders_created: number;
  checked_at: string;
}

const READ_STATUS_LABELS: Record<string, string> = {
  full: "已读取",
  partial: "部分读取",
  unreadable: "无法读取",
};

function readStatusText(file: {
  read_status?: string;
  included_chars?: number;
  total_chars?: number;
}): string {
  const label = READ_STATUS_LABELS[file.read_status ?? ""] ?? "已读取";
  if (file.read_status === "partial") {
    return `${label}（${file.included_chars ?? 0}/${file.total_chars ?? 0} 字）`;
  }
  return label;
}

export default function InsightsPage() {
  const { project, refresh, isLead } = useProject();
  const [monitorRun, setMonitorRun] = useState<AgentRun | null>(null);
  const [reviewRun, setReviewRun] = useState<AgentRun | null>(null);
  const [adjustments, setAdjustments] = useState<Adjustment[]>([]);
  const [feedback, setFeedback] = useState("");
  const [checkResult, setCheckResult] = useState<CheckResult | null>(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [toast, setToast] = useState("");
  const [loading, setLoading] = useState(true);

  const loadRuns = async () => {
    setLoading(true);
    try {
      const [monitors, reviews] = await Promise.all([
        api.listRuns(project.id, "monitoring"),
        api.listRuns(project.id, "review"),
      ]);
      setMonitorRun(monitors[0] ?? null);
      setReviewRun(reviews[0] ?? null);
      const draft = monitors[0]?.interrupt?.adjustments?.adjustments as Adjustment[] | undefined;
      setAdjustments((draft ?? []).map((item) => ({ ...item })));
      setError("");
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadRuns();
  }, [project.id]);

  useEffect(() => {
    if (!toast) return;
    const timer = window.setTimeout(() => setToast(""), 3600);
    return () => window.clearTimeout(timer);
  }, [toast]);

  const findings: Finding[] =
    (monitorRun?.interrupt?.findings as Finding[] | undefined) ?? checkResult?.findings ?? [];
  const review = (reviewRun?.result?.review as Review | undefined) ?? null;
  const monitorSummary = monitorRun?.interrupt?.adjustments?.summary as string | undefined;

  const taskTitle = (taskId: number | null) =>
    project.tasks.find((task) => task.id === taskId)?.title ?? (taskId ? `任务 #${taskId}` : "整体");

  const runMonitor = async () => {
    setBusy("monitor");
    setError("");
    try {
      const run = await api.startMonitor(project.id);
      setMonitorRun(run);
      setAdjustments(((run.interrupt?.adjustments?.adjustments as Adjustment[]) ?? []).map((item) => ({ ...item })));
      setFeedback("");
      await refresh();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy("");
    }
  };

  const runReview = async () => {
    setBusy("review");
    setError("");
    try {
      const run = await api.startReview(project.id);
      setReviewRun(run);
      await refresh();
      setToast("评分检查完成");
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy("");
    }
  };

  const runCheck = async () => {
    setBusy("check");
    setError("");
    try {
      const result = await api.runSchedulerCheck(project.id);
      setCheckResult(result);
      await refresh();
      setToast(result.summary);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy("");
    }
  };

  const decide = async (decision: "approve" | "revise" | "reject") => {
    if (!monitorRun) return;
    if (decision === "reject" && !window.confirm("确认不应用本次调整建议吗？")) return;
    setBusy(decision);
    setError("");
    try {
      const payload: Record<string, unknown> = { decision };
      if (feedback.trim()) payload.feedback = feedback.trim();
      if (decision === "approve") payload.adjustments = adjustments;
      const run = await api.resumeRun(monitorRun.id, payload);
      setMonitorRun(run);
      setAdjustments(((run.interrupt?.adjustments?.adjustments as Adjustment[]) ?? []).map((item) => ({ ...item })));
      await refresh();
      if (run.status === "completed") {
        setToast(`已应用 ${run.result?.applied ?? 0} 项调整`);
        setFeedback("");
      }
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy("");
    }
  };

  const updateAdjustment = (index: number, patch: Partial<Adjustment>) => {
    setAdjustments((prev) => prev.map((item, i) => (i === index ? { ...item, ...patch } : item)));
  };

  const markRead = async (reminderId: number) => {
    try {
      await api.updateReminder(reminderId, "read");
      await refresh();
    } catch (err) {
      setError((err as Error).message);
    }
  };

  const monitorWaiting = monitorRun?.status === "waiting_confirmation";
  const reviewHistory = useMemo(() => review?.items ?? [], [review]);

  return (
    <section>
      <div className="board-toolbar">
        <div>
          <h2>巡检与交付评审</h2>
          <p className="muted small">
            定时任务按小时检查截止日期并生成提醒；手动巡检会让 Agent 给出调整建议，确认后写回任务。
            {!isLead && " Agent 巡检、评审与调整确认由队长操作，你可以查看结果。"}
          </p>
        </div>
        <div className="toolbar-actions">
          <button className="btn ghost" onClick={runCheck} disabled={busy !== ""}>
            {busy === "check" ? "检查中…" : "立即定时检查"}
          </button>
          <button
            className="btn ghost"
            onClick={runMonitor}
            disabled={busy !== "" || !project.tasks.length || !isLead}
            title={!isLead ? "只有队长可以发起 Agent 巡检" : undefined}
          >
            {busy === "monitor" ? "巡检中…" : "Agent 巡检并给建议"}
          </button>
          <button
            className="btn primary"
            onClick={runReview}
            disabled={busy !== "" || !project.tasks.length || !isLead}
            title={!isLead ? "只有队长可以发起评审" : undefined}
          >
            {busy === "review" ? "评审中…" : "按评分标准评审"}
          </button>
        </div>
      </div>

      {error && <div className="alert error">{error}</div>}
      {toast && <div className="alert success">{toast}</div>}

      {project.reminders.length > 0 && (
        <div className="panel reminder-panel">
          <div className="panel-head">
            <h3>待处理提醒</h3>
            <span className="pill warn">{project.reminders.length}</span>
          </div>
          {project.reminders.map((reminder) => (
            <div key={reminder.id} className="reminder-row">
              <div>
                <span className={`pill kind-${reminder.kind}`}>
                  {REMINDER_KIND_LABELS[reminder.kind] ?? reminder.kind}
                </span>
                <p>{reminder.message}</p>
                <span className="muted small">
                  {reminder.due_at ? `截止 ${formatDate(reminder.due_at)} · ` : ""}
                  {formatDateTime(reminder.created_at)}
                </span>
              </div>
              <button className="btn ghost small-btn" onClick={() => markRead(reminder.id)}>
                标记已读
              </button>
            </div>
          ))}
        </div>
      )}

      {loading ? (
        <div className="empty-card">正在加载巡检与评审记录…</div>
      ) : (
        <div className="insights-grid">
          <div className="panel">
            <div className="panel-head">
              <h3>健康巡检</h3>
              {monitorRun && <span className={`pill run-${monitorRun.status}`}>{runStatusLabel(monitorRun.status)}</span>}
            </div>

            {monitorSummary && <p className="muted">{monitorSummary}</p>}
            {checkResult && <p className="muted small">{checkResult.summary}（{formatDateTime(checkResult.checked_at)}）</p>}

            {findings.length > 0 ? (
              <div className="finding-list">
                {findings.map((finding, index) => (
                  <div key={`${finding.type}-${finding.task_id ?? "all"}-${index}`} className={`finding ${finding.severity}`}>
                    <div className="finding-head">
                      <span className={`pill severity-${finding.severity}`}>
                        {finding.severity === "high" ? "高风险" : finding.severity === "medium" ? "中风险" : "提示"}
                      </span>
                      {finding.task_title && <strong>{finding.task_title}</strong>}
                    </div>
                    <p>{finding.message}</p>
                  </div>
                ))}
              </div>
            ) : (
              <div className="empty-inline">当前没有发现逾期、阻塞或材料缺失问题。</div>
            )}

            {monitorWaiting && (
              <div className="adjust-block">
                <div className="panel-head">
                  <h3>调整建议待确认</h3>
                  <span className="pill warn">{adjustments.length} 项</span>
                </div>
                <div className="adjust-list">
                  {adjustments.map((adjustment, index) => (
                    <div key={`${adjustment.task_id}-${adjustment.action}-${index}`} className="adjust-row">
                      <div className="adjust-top">
                        <strong>{taskTitle(adjustment.task_id)}</strong>
                        <span className="pill">{ACTION_LABELS[adjustment.action] ?? adjustment.action}</span>
                      </div>
                      <p className="muted small">{adjustment.message || adjustment.reason}</p>
                      <div className="adjust-fields">
                        <label className="field">
                          <span>新截止日期</span>
                          <input
                            type="date"
                            value={adjustment.new_due_date?.slice(0, 10) ?? ""}
                            disabled={!isLead}
                            onChange={(event) => updateAdjustment(index, { new_due_date: event.target.value })}
                          />
                        </label>
                        <label className="field">
                          <span>改派给</span>
                          <select
                            value={adjustment.new_owner_id ?? ""}
                            disabled={!isLead}
                            onChange={(event) =>
                              updateAdjustment(index, {
                                new_owner_id: event.target.value ? Number(event.target.value) : null,
                              })
                            }
                          >
                            <option value="">保持不变</option>
                            {project.members.map((member) => (
                              <option key={member.user_id} value={member.user_id}>
                                {member.name}
                              </option>
                            ))}
                          </select>
                        </label>
                      </div>
                    </div>
                  ))}
                </div>
                {isLead ? (
                  <>
                    <label className="field">
                      <span>修改意见（重新生成调整建议时使用）</span>
                      <textarea
                        rows={2}
                        value={feedback}
                        onChange={(event) => setFeedback(event.target.value)}
                        placeholder="例如：不要把最终整合改派给赵六"
                      />
                    </label>
                    <div className="inline-actions right">
                      <button className="btn ghost danger" onClick={() => decide("reject")} disabled={busy !== ""}>
                        不应用
                      </button>
                      <button
                        className="btn ghost"
                        onClick={() => decide("revise")}
                        disabled={busy !== "" || !feedback.trim()}
                      >
                        重新建议
                      </button>
                      <button className="btn primary" onClick={() => decide("approve")} disabled={busy !== ""}>
                        {busy === "approve" ? "应用中…" : "确认应用调整"}
                      </button>
                    </div>
                  </>
                ) : (
                  <div className="alert info">队长正在确认调整建议，你暂时只能查看。</div>
                )}
              </div>
            )}

            {!monitorWaiting && monitorRun && (monitorRun.result?.applied ?? 0) > 0 && (
              <div className="alert success">已应用 {monitorRun.result?.applied} 项调整，看板已更新。</div>
            )}
          </div>

          <div className="panel">
            <div className="panel-head">
              <h3>交付评审</h3>
              {reviewRun && <span className={`pill run-${reviewRun.status}`}>{runStatusLabel(reviewRun.status)}</span>}
            </div>

            {!review ? (
              <div className="empty-inline">
                {isLead
                  ? "上传最终材料后点击「按评分标准评审」，Agent 会逐项打分并列出缺失与风险。"
                  : "队长上传最终材料并发起评审后，这里会显示逐项得分、缺失项与提交前建议。"}
              </div>
            ) : review.status === "pending_materials" || review.total_score == null ? (
              <div className="review-block pending-review">
                <div className="pending-head">
                  <span className="pill warn">待补材料</span>
                  <h3>暂无可读取的本次提交稿</h3>
                </div>
                <p className="muted">
                  系统只评审队长选定的「本次提交」文件。当前没有可提取文本的提交稿，因此暂不给出分数，避免普通材料被误当成最终稿。
                </p>
                {review.submission?.files?.length ? (
                  <div>
                    <h4>已选定的提交文件</h4>
                    <ul className="risk-list">
                      {review.submission.files.map((file) => (
                        <li key={file.id}>
                          {file.filename}
                          <span className="muted small"> · {readStatusText(file)}</span>
                        </li>
                      ))}
                    </ul>
                  </div>
                ) : null}
                {review.missing.length > 0 && (
                  <div>
                    <h4>待补材料</h4>
                    <ul className="risk-list">
                      {review.missing.map((item) => (
                        <li key={item}>{item}</li>
                      ))}
                    </ul>
                  </div>
                )}
                <Link className="btn primary" to={`/projects/${project.id}/files`}>
                  去材料页选择本次提交文件
                </Link>
              </div>
            ) : (
              <div className="review-block">
                <div className="score-row">
                  <div
                    className="score-ring"
                    style={{
                      background: `conic-gradient(#4f46e5 ${(review.total_score ?? 0) * 3.6}deg, #e2e8f0 0deg)`,
                    }}
                  >
                    <div>
                      <strong>{review.total_score}</strong>
                      <span>预估得分</span>
                    </div>
                  </div>
                  <div>
                    <span className="eyebrow">评审结论</span>
                    <h3>{review.verdict}</h3>
                    <p className="muted small">
                      {review.generated_by === "llm" ? "由 LLM 依据评分标准评估" : "由规则引擎依据提交稿证据评估"}
                    </p>
                  </div>
                </div>

                {review.submission?.files?.length ? (
                  <div className="submission-read-status">
                    <h4>文件读取情况</h4>
                    <ul className="risk-list">
                      {review.submission.files.map((file) => (
                        <li key={file.id}>
                          {file.filename}
                          <span className="muted small"> · {readStatusText(file)}</span>
                        </li>
                      ))}
                    </ul>
                  </div>
                ) : null}

                <div className="rubric-list">
                  {reviewHistory.map((item) => (
                    <div key={item.criterion} className="rubric-row">
                      <div className="rubric-top">
                        <strong>{item.criterion}</strong>
                        <span>
                          {item.score} / 100 · 权重 {item.weight}%
                        </span>
                      </div>
                      <div className="progress-track">
                        <div className="progress-fill" style={{ width: `${item.score}%` }} />
                      </div>
                      <p className="muted small">{item.comment}</p>
                      {item.file ? <span className="rubric-file">对应文件：{item.file}</span> : null}
                      {item.evidence ? <p className="rubric-evidence">证据：{item.evidence}</p> : null}
                    </div>
                  ))}
                </div>

                {review.missing.length > 0 && (
                  <div>
                    <h4>缺失项</h4>
                    <ul className="risk-list">
                      {review.missing.map((item) => (
                        <li key={item}>{item}</li>
                      ))}
                    </ul>
                  </div>
                )}
                {review.suggestions.length > 0 && (
                  <div>
                    <h4>提交前建议</h4>
                    <ul className="suggestion-list">
                      {review.suggestions.map((item) => (
                        <li key={item}>{item}</li>
                      ))}
                    </ul>
                  </div>
                )}
                <span className="muted small">评审时间：{formatDateTime(reviewRun?.created_at)}</span>
              </div>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
