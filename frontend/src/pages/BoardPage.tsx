import { useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";

import { FileAsset, Task, TaskHandoff, api } from "../api";
import { useApp } from "../context";
import { dueTone, formatDateTime, formatDue, initials, toDateTimeInput } from "../utils";
import { useProject } from "./ProjectLayout";

const PRIORITY_LABELS: Record<string, string> = { high: "高", medium: "中", low: "低" };
const PRIORITY_ORDER: Record<string, number> = { high: 0, medium: 1, low: 2 };
const HANDOFF_STATUS_LABELS: Record<string, string> = {
  waiting: "上游未交付",
  delivered: "待接收",
  accepted: "已接收",
  needs_more: "需要补充",
};

function sortTasks(tasks: Task[]): Task[] {
  return [...tasks].sort((a, b) => {
    const dueA = a.due_date ? new Date(a.due_date).getTime() : Number.MAX_SAFE_INTEGER;
    const dueB = b.due_date ? new Date(b.due_date).getTime() : Number.MAX_SAFE_INTEGER;
    if (dueA !== dueB) return dueA - dueB;
    const priorityDiff = (PRIORITY_ORDER[a.priority] ?? 9) - (PRIORITY_ORDER[b.priority] ?? 9);
    if (priorityDiff !== 0) return priorityDiff;
    return a.id - b.id;
  });
}

export default function BoardPage() {
  const { project, refresh, isLead } = useProject();
  const { currentUser } = useApp();
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const [activeTask, setActiveTask] = useState<Task | null>(null);
  const [busy, setBusy] = useState("");
  const [toast, setToast] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    if (!toast) return;
    const timer = window.setTimeout(() => setToast(""), 3600);
    return () => window.clearTimeout(timer);
  }, [toast]);

  const runMonitor = async () => {
    setBusy("monitor");
    setError("");
    try {
      const run = await api.startMonitor(project.id);
      await refresh();
      if (run.status === "waiting_confirmation") {
        navigate("insights");
      } else {
        setToast("巡检已完成");
      }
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
      await api.startReview(project.id);
      await refresh();
      navigate("insights");
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy("");
    }
  };

  const sortedTasks = sortTasks(project.tasks);
  const blockedTasks = sortedTasks.filter((task) => task.is_blocked);
  const unassignedTasks = sortedTasks.filter((task) => task.owner_id == null);

  // 从「我的下一步」直达具体任务：打开对应任务抽屉后清理地址栏参数。
  const focusTaskId = Number(searchParams.get("task") ?? "");
  useEffect(() => {
    if (!focusTaskId) return;
    const target = project.tasks.find((task) => task.id === focusTaskId);
    if (!target) return;
    setActiveTask(target);
    const next = new URLSearchParams(searchParams);
    next.delete("task");
    setSearchParams(next, { replace: true });
  }, [focusTaskId, project.tasks, searchParams, setSearchParams]);

  return (
    <section className="board-section">
      <div className="board-toolbar">
        <div>
          <h2>项目看板</h2>
          <p className="muted small">
            {isLead
              ? "按截止时间与优先级排序；进度只能由任务负责人填写，你可以改派、改期、标记受阻，认为未完成时可退回进度并写说明。"
              : "按截止时间与优先级排序；你只能填写自己负责任务的进度，卡住时可标记受阻并说明原因。"}
          </p>
        </div>
        <div className="toolbar-actions">
          <button
            className="btn ghost"
            onClick={runMonitor}
            disabled={busy !== "" || !project.tasks.length || !isLead}
            title={!isLead ? "只有队长可以运行巡检" : undefined}
          >
            {busy === "monitor" ? "巡检中…" : "运行巡检"}
          </button>
          <button
            className="btn primary"
            onClick={runReview}
            disabled={busy !== "" || !project.tasks.length || !isLead}
            title={!isLead ? "只有队长可以发起评分检查" : undefined}
          >
            {busy === "review" ? "检查中…" : "按评分标准检查"}
          </button>
        </div>
      </div>

      {error && <div className="alert error">{error}</div>}
      {toast && <div className="alert success">{toast}</div>}

      {!project.tasks.length ? (
        <div className="empty-card">
          <h3>还没有任务计划</h3>
          <p>先把作业要求和评分标准补全，让 Agent 生成分工与排期，确认后会自动写入看板。</p>
          <Link className="btn primary" to="plan">
            去生成分工方案
          </Link>
        </div>
      ) : (
        <div className="task-board">
          {unassignedTasks.length > 0 && (
            <div className="blocked-panel unassigned-panel">
              <div className="blocked-panel-head">
                <strong>待认领 {unassignedTasks.length} 个</strong>
                <span className="muted small">
                  {isLead
                    ? "原负责人已被移出项目或未指派；任务进度与材料已保留，点击任务可改派给其他成员。"
                    : "原负责人已被移出项目或未指派；任务进度与材料已保留，队长可改派给其他成员。"}
                </span>
              </div>
              <div className="blocked-chips">
                {unassignedTasks.map((task) => (
                  <button key={task.id} className="blocked-chip" onClick={() => setActiveTask(task)}>
                    <span>{task.title}</span>
                    <span className="muted small">进度 {task.progress}% · 待认领</span>
                  </button>
                ))}
              </div>
            </div>
          )}
          {isLead && blockedTasks.length > 0 && (
            <div className="blocked-panel">
              <div className="blocked-panel-head">
                <strong>受阻任务 {blockedTasks.length} 个</strong>
                <span className="muted small">
                  受阻与进度无关，可发生在任意进度上；点任务查看原因，必要时改派、改期或解除受阻。
                </span>
              </div>
              <div className="blocked-chips">
                {blockedTasks.map((task) => (
                  <button key={task.id} className="blocked-chip" onClick={() => setActiveTask(task)}>
                    <span>{task.title}</span>
                    <span className="muted small">{task.blocked_reason || "未填写原因"}</span>
                  </button>
                ))}
              </div>
            </div>
          )}
          <div className="task-list-head">
            <span>全部任务 {sortedTasks.length} 个</span>
            <span className="muted small">按截止时间升序，同一天内高优先级靠前</span>
          </div>
          <div className="task-list">
            {sortedTasks.map((task) => {
              const tone = dueTone(task.due_date, task.status);
              return (
                <button
                  key={task.id}
                  className={`task-card ${task.is_blocked ? "task-blocked" : ""} ${
                    task.owner_id == null ? "task-unassigned" : ""
                  }`}
                  onClick={() => setActiveTask(task)}
                >
                  <div className="task-card-top">
                    <span className={`priority priority-${task.priority}`}>
                      {PRIORITY_LABELS[task.priority]}优先
                    </span>
                    {task.owner_id == null && <span className="pill unassigned">待认领</span>}
                    {task.is_blocked && <span className="pill severity-high">受阻</span>}
                    {task.progress >= 100 && <span className="pill">已完成</span>}
                    {task.due_date && (
                      <span className={`due ${tone}`}>
                        {tone === "overdue" ? "已逾期 " : ""}
                        {formatDue(task.due_date)}
                      </span>
                    )}
                  </div>
                  <strong className="task-title">{task.title}</strong>
                  {task.is_blocked && (
                    <span className="task-blocked-reason">受阻原因：{task.blocked_reason || "未填写"}</span>
                  )}
                  {task.deliverable && <span className="task-deliverable">交付：{task.deliverable}</span>}
                  <div className="progress-line small">
                    <div className="progress-track">
                      <div className="progress-fill" style={{ width: `${task.progress}%` }} />
                    </div>
                    <span>{task.progress}%</span>
                  </div>
                  <div className="task-card-foot">
                    <span className="owner">
                      <span className="avatar tiny" style={{ background: ownerColor(project.members, task.owner_id) }}>
                        {initials(task.owner_name)}
                      </span>
                      {task.owner_name ?? "待认领"}
                    </span>
                    <span className="muted small">{task.estimated_hours}h</span>
                  </div>
                </button>
              );
            })}
          </div>
        </div>
      )}

      {activeTask && (
        <TaskDrawer
          task={activeTask}
          members={project.members}
          files={project.files}
          isLead={isLead}
          currentUserId={currentUser?.id ?? null}
          onClose={() => setActiveTask(null)}
          onRefresh={refresh}
          onSaved={async () => {
            setActiveTask(null);
            await refresh();
            setToast("任务已更新");
          }}
        />
      )}
    </section>
  );
}

function ownerColor(members: { user_id: number; avatar_color: string }[], ownerId: number | null): string {
  return members.find((member) => member.user_id === ownerId)?.avatar_color ?? "#94a3b8";
}

function TaskDrawer({
  task,
  members,
  files,
  isLead,
  currentUserId,
  onClose,
  onRefresh,
  onSaved,
}: {
  task: Task;
  members: { user_id: number; name: string; avatar_color: string }[];
  files: FileAsset[];
  isLead: boolean;
  currentUserId: number | null;
  onClose: () => void;
  onRefresh: () => Promise<void>;
  onSaved: () => Promise<void>;
}) {
  const isOwner = currentUserId != null && task.owner_id === currentUserId;
  const canEditProgress = isOwner;
  const canEditSchedule = isLead;
  const canBlock = isOwner || isLead;
  const canRollback = isLead && !isOwner && task.progress > 0;
  const [progress, setProgress] = useState(task.progress);
  const [ownerId, setOwnerId] = useState<string>(task.owner_id != null ? String(task.owner_id) : "");
  const [note, setNote] = useState("");
  const [dueDate, setDueDate] = useState(toDateTimeInput(task.due_date));
  const [dueTouched, setDueTouched] = useState(false);
  const [rollbackValue, setRollbackValue] = useState(Math.max(0, task.progress - 10));
  const [rollbackNote, setRollbackNote] = useState("");
  const [blockOpen, setBlockOpen] = useState(false);
  const [blockReason, setBlockReason] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [handoff, setHandoff] = useState<TaskHandoff | null>(null);
  const [handoffNote, setHandoffNote] = useState("");
  const [handoffFileIds, setHandoffFileIds] = useState<number[]>([]);
  const [handoffLoading, setHandoffLoading] = useState(true);
  const [ackNotes, setAckNotes] = useState<Record<number, string>>({});
  const [ackBusy, setAckBusy] = useState("");

  const taskFiles = files.filter((file) => file.task_id === task.id);

  useEffect(() => {
    let cancelled = false;
    setHandoffLoading(true);
    api
      .getTaskHandoff(task.id)
      .then((data) => {
        if (cancelled) return;
        setHandoff(data);
        setHandoffNote(data.handoff_note);
        setHandoffFileIds(data.handoff_file_ids);
      })
      .catch((err: Error) => {
        if (!cancelled) setError(err.message);
      })
      .finally(() => {
        if (!cancelled) setHandoffLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [task.id]);

  const toggleHandoffFile = (fileId: number) => {
    setHandoffFileIds((prev) =>
      prev.includes(fileId) ? prev.filter((id) => id !== fileId) : [...prev, fileId],
    );
  };

  const ackHandoff = async (upstreamId: number, status: "accepted" | "needs_more") => {
    setAckBusy(`${upstreamId}-${status}`);
    setError("");
    try {
      const data = await api.ackTaskHandoff(task.id, {
        upstream_task_id: upstreamId,
        status,
        note: ackNotes[upstreamId] ?? "",
      });
      setHandoff(data);
      await onRefresh();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setAckBusy("");
    }
  };

  const save = async () => {
    setSaving(true);
    setError("");
    try {
      if (canEditProgress) {
        if (note.trim()) {
          await api.addProgress(task.id, progress, note.trim());
        } else if (progress !== task.progress) {
          await api.updateTask(task.id, { progress });
        }
      }
      const payload: Record<string, unknown> = {};
      if (canEditSchedule) {
        // 只有用户实际改过截止时间才发送该字段，避免改派负责人时把原时分覆盖掉。
        if (dueTouched) {
          payload.due_date = dueDate ? new Date(dueDate).toISOString() : null;
        }
        const nextOwner = ownerId === "" ? null : Number(ownerId);
        if (nextOwner !== task.owner_id) payload.owner_id = nextOwner;
      }
      if (canEditProgress && handoff) {
        const sortedNext = [...handoffFileIds].sort((a, b) => a - b);
        const sortedCurrent = [...handoff.handoff_file_ids].sort((a, b) => a - b);
        if (
          handoffNote.trim() !== handoff.handoff_note ||
          sortedNext.join(",") !== sortedCurrent.join(",")
        ) {
          payload.handoff_note = handoffNote.trim();
          payload.handoff_file_ids = handoffFileIds;
        }
      }
      if (Object.keys(payload).length) {
        await api.updateTask(task.id, payload);
      }
      await onSaved();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSaving(false);
    }
  };

  const rollback = async () => {
    if (!rollbackNote.trim()) {
      setError("退回进度需要填写说明");
      return;
    }
    setSaving(true);
    setError("");
    try {
      await api.updateTask(task.id, { progress: rollbackValue, progress_note: rollbackNote.trim() });
      await onSaved();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSaving(false);
    }
  };

  const block = async () => {
    if (!blockReason.trim()) {
      setError("请填写受阻原因");
      return;
    }
    setSaving(true);
    setError("");
    try {
      await api.blockTask(task.id, blockReason.trim());
      await onSaved();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSaving(false);
    }
  };

  const unblock = async () => {
    setSaving(true);
    setError("");
    try {
      await api.unblockTask(task.id);
      await onSaved();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="drawer-backdrop" onClick={onClose}>
      <aside className="drawer" onClick={(event) => event.stopPropagation()}>
        <div className="drawer-head">
          <div>
            <span className="eyebrow">任务 #{task.id}</span>
            <h2>{task.title}</h2>
          </div>
          <button className="icon-btn" onClick={onClose}>
            关闭
          </button>
        </div>

        {task.description && <p className="drawer-desc">{task.description}</p>}

        <div className="drawer-meta">
          <div>
            <span>负责人</span>
            <strong>{task.owner_name ?? "待认领"}</strong>
          </div>
          <div>
            <span>交付物</span>
            <strong>{task.deliverable || "未设置"}</strong>
          </div>
          <div>
            <span>依赖任务</span>
            <strong>{task.depends_on.length ? task.depends_on.map((id) => `#${id}`).join("、") : "无"}</strong>
          </div>
          <div>
            <span>评分维度</span>
            <strong>{task.rubric_refs.length ? task.rubric_refs.join("、") : "无"}</strong>
          </div>
        </div>

        {!canEditProgress && (
          <div className="alert info">
            {isLead
              ? `进度只能由任务负责人${task.owner_name ? `（${task.owner_name}）` : ""}填写；你可以改派、改期、标记受阻，或在认为未完成时退回进度。`
              : `这是${task.owner_name ?? "其他成员"}负责的任务，你只能查看。`}
          </div>
        )}

        <div className="form-grid">
          {canEditSchedule && (
            <label className="field span-2">
              <span>负责人（队长可改派）</span>
              <select value={ownerId} onChange={(event) => setOwnerId(event.target.value)}>
                <option value="">待认领</option>
                {members.map((member) => (
                  <option key={member.user_id} value={member.user_id}>
                    {member.name}
                  </option>
                ))}
              </select>
            </label>
          )}
          <label className="field">
            <span>截止时间（本地时间）</span>
            <input
              type="datetime-local"
              step={60}
              value={dueDate}
              disabled={!canEditSchedule}
              onChange={(event) => {
                setDueDate(event.target.value);
                setDueTouched(true);
              }}
            />
          </label>
          <label className="field">
            <span>当前进度（由进度推导状态）</span>
            <input type="text" value={`${task.progress}%`} readOnly />
          </label>
          {canEditProgress && (
            <label className="field span-2">
              <span>进度：{progress}%（0% 未开始，100% 已完成）</span>
              <input
                type="range"
                min={0}
                max={100}
                step={5}
                value={progress}
                onChange={(event) => setProgress(Number(event.target.value))}
              />
            </label>
          )}
          {canEditProgress && (
            <label className="field span-2">
              <span>进度说明（选填）</span>
              <textarea
                rows={3}
                value={note}
                onChange={(event) => setNote(event.target.value)}
                placeholder="例如：完成问卷回收，正在整理数据"
              />
            </label>
          )}
        </div>

        {canRollback && (
          <div className="rollback-box">
            <div className="panel-head">
              <strong>退回进度</strong>
              <span className="muted small">认为负责人标得过高时使用，必须填写说明</span>
            </div>
            <div className="inline-actions">
              <input
                type="number"
                min={0}
                max={99}
                value={rollbackValue}
                onChange={(event) => setRollbackValue(Number(event.target.value))}
                style={{ width: 90 }}
              />
              <input
                type="text"
                value={rollbackNote}
                onChange={(event) => setRollbackNote(event.target.value)}
                placeholder="退回原因，例如：案例分析章节还没写"
              />
              <button className="btn ghost" onClick={rollback} disabled={saving}>
                退回并说明
              </button>
            </div>
          </div>
        )}

        {(canBlock || task.is_blocked) && (
          <div className={`block-section ${task.is_blocked ? "is-blocked" : ""}`}>
            {task.is_blocked ? (
              <>
                <div className="block-head">
                  <span className="pill severity-high">受阻</span>
                  <strong>{task.blocked_reason || "未填写原因"}</strong>
                </div>
                <span className="muted small">
                  {task.blocked_by_name ? `${task.blocked_by_name} ` : ""}
                  {formatDateTime(task.blocked_at)} 标记，与当前进度 {task.progress}% 无关
                </span>
                {canBlock && (
                  <button className="btn ghost small-btn" onClick={unblock} disabled={saving}>
                    解除受阻
                  </button>
                )}
              </>
            ) : blockOpen ? (
              <>
                <textarea
                  rows={2}
                  value={blockReason}
                  onChange={(event) => setBlockReason(event.target.value)}
                  placeholder="写明卡点，例如：等外部访谈对象回复，暂时无法继续"
                />
                <div className="inline-actions">
                  <button className="btn ghost" onClick={() => setBlockOpen(false)} disabled={saving}>
                    取消
                  </button>
                  <button className="btn primary" onClick={block} disabled={saving || !blockReason.trim()}>
                    确认标记受阻
                  </button>
                </div>
              </>
            ) : (
              <button className="btn ghost small-btn" onClick={() => setBlockOpen(true)}>
                标记受阻
              </button>
            )}
          </div>
        )}

        <div className="handoff-section">
          <div className="panel-head">
            <strong>上游交付</strong>
            <span className="muted small">接手前先确认文件和交接说明</span>
          </div>
          {handoffLoading ? (
            <div className="empty-inline">正在加载交接信息…</div>
          ) : handoff && handoff.upstream.length > 0 ? (
            handoff.upstream.map((upstream) => (
              <div key={upstream.upstream_task_id} className="handoff-item">
                <div className="handoff-item-head">
                  <strong>{upstream.upstream_task_title}</strong>
                  <span className={`pill handoff-status-${upstream.status}`}>
                    {HANDOFF_STATUS_LABELS[upstream.status] ?? upstream.status}
                  </span>
                </div>
                <span className="muted small">
                  {upstream.owner_name ?? "未指派"}
                  {upstream.handed_off_at ? ` · 交接于 ${formatDateTime(upstream.handed_off_at)}` : ""}
                </span>
                {upstream.note && <p className="handoff-note">「{upstream.note}」</p>}
                {upstream.files.length > 0 && (
                  <div className="handoff-files">
                    {upstream.files.map((file) => (
                      <button
                        key={file.id}
                        className="chip"
                        onClick={() => void api.downloadFile(file.id, file.filename)}
                      >
                        {file.filename}
                      </button>
                    ))}
                  </div>
                )}
                {upstream.status === "delivered" && (
                  <div className="handoff-ack">
                    <input
                      value={ackNotes[upstream.upstream_task_id] ?? ""}
                      onChange={(event) =>
                        setAckNotes((prev) => ({
                          ...prev,
                          [upstream.upstream_task_id]: event.target.value,
                        }))
                      }
                      placeholder="需要补充时写明缺什么（选填）"
                    />
                    <div className="inline-actions">
                      <button
                        className="btn primary small-btn"
                        onClick={() => ackHandoff(upstream.upstream_task_id, "accepted")}
                        disabled={ackBusy !== ""}
                      >
                        已接收
                      </button>
                      <button
                        className="btn ghost small-btn"
                        onClick={() => ackHandoff(upstream.upstream_task_id, "needs_more")}
                        disabled={ackBusy !== ""}
                      >
                        需要补充
                      </button>
                    </div>
                  </div>
                )}
                {upstream.status === "needs_more" && upstream.ack_note && (
                  <span className="muted small">补充要求：{upstream.ack_note}</span>
                )}
              </div>
            ))
          ) : (
            <div className="empty-inline">没有上游依赖任务。</div>
          )}

          <div className="panel-head handoff-subhead">
            <strong>{canEditProgress ? "我的交付" : "最近一次交接说明"}</strong>
            {handoff?.handed_off_at && (
              <span className="muted small">{formatDateTime(handoff.handed_off_at)}</span>
            )}
          </div>
          {canEditProgress ? (
            <>
              <label className="field">
                <span>交接说明</span>
                <textarea
                  rows={2}
                  value={handoffNote}
                  onChange={(event) => setHandoffNote(event.target.value)}
                  placeholder="例如：请用表 2 的有效样本，表 1 含测试数据"
                />
              </label>
              <div className="handoff-file-picker">
                <span className="muted small">交付文件（仅显示关联到本任务的文件）</span>
                {taskFiles.length > 0 ? (
                  taskFiles.map((file) => (
                    <label key={file.id} className="submission-check">
                      <input
                        type="checkbox"
                        checked={handoffFileIds.includes(file.id)}
                        onChange={() => toggleHandoffFile(file.id)}
                      />
                      {file.filename}
                    </label>
                  ))
                ) : (
                  <span className="muted small">
                    本任务还没有关联文件，可到材料页上传阶段材料并关联此任务。
                  </span>
                )}
              </div>
            </>
          ) : handoff && (handoff.handoff_note || handoff.handoff_file_ids.length) ? (
            <>
              {handoff.handoff_note && <p className="handoff-note">「{handoff.handoff_note}」</p>}
              {handoff.handoff_file_ids.length > 0 && (
                <div className="handoff-files">
                  {handoff.handoff_file_ids.map((fileId) => {
                    const file = files.find((item) => item.id === fileId);
                    return file ? (
                      <button
                        key={file.id}
                        className="chip"
                        onClick={() => void api.downloadFile(file.id, file.filename)}
                      >
                        {file.filename}
                      </button>
                    ) : null;
                  })}
                </div>
              )}
            </>
          ) : (
            <span className="muted small">负责人还没有填写交接说明。</span>
          )}

          <div className="panel-head handoff-subhead">
            <strong>谁在等我</strong>
          </div>
          {handoff && handoff.waiting.length > 0 ? (
            <div className="handoff-waiting">
              {handoff.waiting.map((item) => (
                <span key={item.task_id} className="owner">
                  {item.task_title} · {item.owner_name ?? "未指派"}
                  {item.ack_status === "needs_more"
                    ? "（需要补充）"
                    : item.ack_status === "accepted"
                      ? "（已接收）"
                      : ""}
                </span>
              ))}
            </div>
          ) : (
            <span className="muted small">暂无下游任务。</span>
          )}
        </div>

        <div className="drawer-people">
          {members.map((member) => (
            <span key={member.user_id} className="owner">
              <span className="avatar tiny" style={{ background: member.avatar_color }}>
                {initials(member.name)}
              </span>
              {member.name}
              {member.user_id === task.owner_id ? "（当前）" : ""}
            </span>
          ))}
        </div>

        {error && <div className="alert error">{error}</div>}
        <div className="drawer-actions">
          <button className="btn ghost" onClick={onClose}>
            {canEditProgress || canEditSchedule ? "取消" : "关闭"}
          </button>
          {(canEditProgress || canEditSchedule) && (
            <button className="btn primary" onClick={save} disabled={saving}>
              {saving ? "保存中…" : "保存更新"}
            </button>
          )}
        </div>
      </aside>
    </div>
  );
}
