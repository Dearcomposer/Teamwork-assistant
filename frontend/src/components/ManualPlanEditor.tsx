import { useEffect, useRef, useState } from "react";

import { api, ProjectDetail } from "../api";

interface Row {
  key: string;
  id?: number;
  title: string;
  owner_id: string;
  due_date: string;
  priority: "high" | "medium" | "low";
  deliverable: string;
  depends: string[];
  removed: boolean;
}

const keyOf = (id: number) => `t${id}`;

const newBatchId = () =>
  typeof crypto !== "undefined" && "randomUUID" in crypto
    ? crypto.randomUUID()
    : `batch-${Date.now()}-${Math.random().toString(16).slice(2)}`;

function fromProject(project: ProjectDetail): Row[] {
  return project.tasks.map((task) => ({
    key: keyOf(task.id),
    id: task.id,
    title: task.title,
    owner_id: task.owner_id != null ? String(task.owner_id) : "",
    due_date: task.due_date ? task.due_date.slice(0, 10) : "",
    priority: task.priority,
    deliverable: task.deliverable,
    depends: task.depends_on.map(keyOf),
    removed: false,
  }));
}

export default function ManualPlanEditor({
  project,
  onSaved,
}: {
  project: ProjectDetail;
  onSaved: () => Promise<void>;
}) {
  const [rows, setRows] = useState<Row[]>(() => fromProject(project));
  const [counter, setCounter] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [toast, setToast] = useState("");
  // 同一次保存沿用同一批次标识；重试不会重复创建任务
  const batchIdRef = useRef(newBatchId());
  const taskIdKey = project.tasks.map((task) => task.id).sort((a, b) => a - b).join(",");

  useEffect(() => {
    setRows(fromProject(project));
  }, [project.id, taskIdKey]);

  const rotateBatch = () => {
    batchIdRef.current = newBatchId();
  };

  useEffect(() => {
    if (!toast) return;
    const timer = window.setTimeout(() => setToast(""), 3000);
    return () => window.clearTimeout(timer);
  }, [toast]);

  const patchRow = (key: string, patch: Partial<Row>) => {
    rotateBatch();
    setRows((prev) => prev.map((row) => (row.key === key ? { ...row, ...patch } : row)));
  };

  const addRow = () => {
    rotateBatch();
    const next = counter + 1;
    setCounter(next);
    setRows((prev) => [
      ...prev,
      {
        key: `new${next}`,
        title: "",
        owner_id: "",
        due_date: "",
        priority: "medium",
        deliverable: "",
        depends: [],
        removed: false,
      },
    ]);
  };

  const removeRow = (row: Row) => {
    if (row.id && !window.confirm(`确认删除任务「${row.title}」吗？保存后生效。`)) return;
    if (row.id) {
      patchRow(row.key, { removed: true });
    } else {
      rotateBatch();
      setRows((prev) => prev.filter((item) => item.key !== row.key));
    }
  };

  const save = async () => {
    const active = rows.filter((row) => !row.removed);
    if (active.some((row) => !row.title.trim())) {
      setError("任务标题不能为空");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const activeKeys = new Set(active.map((row) => row.key));
      const payload = {
        batch_id: batchIdRef.current,
        tasks: active.map((row) => ({
          client_key: row.key,
          id: row.id ?? null,
          title: row.title.trim(),
          owner_id: row.owner_id ? Number(row.owner_id) : null,
          priority: row.priority,
          due_date: row.due_date ? `${row.due_date}T12:00:00Z` : null,
          deliverable: row.deliverable,
          depends_on_keys: row.depends.filter((key) => activeKeys.has(key)),
        })),
        deleted_task_ids: rows
          .filter((row) => row.removed && row.id)
          .map((row) => row.id as number),
      };
      // 一次请求在单事务内完成整批校验与写入；失败重试沿用同一批次标识
      await api.saveTasksBatch(project.id, payload);
      rotateBatch();
      await onSaved();
      setRows((prev) => prev.filter((row) => !row.removed));
      setToast("手动方案已写入看板");
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const activeRows = rows.filter((row) => !row.removed);

  return (
    <details className="panel" open={!project.tasks.length}>
      <summary>
        <strong>队长手动编排看板</strong>
        <span className="muted small"> 不依赖 Agent：直接增删任务、改派、改期、调优先级与依赖</span>
      </summary>
      <div className="manual-plan">
        {error && <div className="alert error">{error}</div>}
        {toast && <div className="alert success">{toast}</div>}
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
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              {activeRows.map((row) => (
                <tr key={row.key}>
                  <td>
                    <input
                      className="cell-input title"
                      value={row.title}
                      placeholder="任务标题"
                      onChange={(event) => patchRow(row.key, { title: event.target.value })}
                    />
                    <span className="cell-hint">{row.id ? `任务 #${row.id}` : "新任务"}</span>
                  </td>
                  <td>
                    <select
                      value={row.owner_id}
                      onChange={(event) => patchRow(row.key, { owner_id: event.target.value })}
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
                      value={row.due_date}
                      onChange={(event) => patchRow(row.key, { due_date: event.target.value })}
                    />
                  </td>
                  <td>
                    <select
                      value={row.priority}
                      onChange={(event) =>
                        patchRow(row.key, { priority: event.target.value as Row["priority"] })
                      }
                    >
                      <option value="high">高</option>
                      <option value="medium">中</option>
                      <option value="low">低</option>
                    </select>
                  </td>
                  <td>
                    <input
                      className="cell-input"
                      value={row.deliverable}
                      placeholder="交付物"
                      onChange={(event) => patchRow(row.key, { deliverable: event.target.value })}
                    />
                  </td>
                  <td>
                    <select
                      multiple
                      className="dep-select"
                      value={row.depends}
                      onChange={(event) =>
                        patchRow(row.key, {
                          depends: Array.from(event.target.selectedOptions).map((option) => option.value),
                        })
                      }
                    >
                      {activeRows
                        .filter((item) => item.key !== row.key)
                        .map((item) => (
                          <option key={item.key} value={item.key}>
                            {item.id ? `#${item.id} ` : "新 "}
                            {item.title || "未命名"}
                          </option>
                        ))}
                    </select>
                  </td>
                  <td>
                    <button className="btn ghost small-btn danger" onClick={() => removeRow(row)}>
                      删除
                    </button>
                  </td>
                </tr>
              ))}
              {!activeRows.length && (
                <tr>
                  <td colSpan={7} className="muted small">
                    看板还没有任务，点「添加任务」开始手动编排。
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
        <div className="inline-actions">
          <button className="btn ghost" onClick={addRow} disabled={busy}>
            添加任务
          </button>
          <button className="btn primary" onClick={save} disabled={busy || !activeRows.length}>
            {busy ? "保存中…" : "保存并写入看板"}
          </button>
        </div>
      </div>
    </details>
  );
}
