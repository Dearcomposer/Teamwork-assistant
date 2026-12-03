import { FormEvent, useEffect, useState } from "react";

import { FileAsset, api } from "../api";
import { useApp } from "../context";
import { KIND_LABELS, fileSize, formatDateTime } from "../utils";
import { useProject } from "./ProjectLayout";

const KINDS = ["requirement", "material", "submission", "attachment"];
const MEMBER_KINDS = ["material", "attachment"];

export default function MaterialsPage() {
  const { project, refresh, isLead } = useProject();
  const { currentUser } = useApp();
  const [files, setFiles] = useState<FileAsset[]>(project.files);
  const [kind, setKind] = useState("material");
  const [taskId, setTaskId] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [filter, setFilter] = useState("all");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [toast, setToast] = useState("");
  const [selectedIds, setSelectedIds] = useState<number[]>(project.submission_file_ids ?? []);
  const [submissionBusy, setSubmissionBusy] = useState(false);
  const [exportBusy, setExportBusy] = useState(false);

  useEffect(() => {
    setFiles(project.files);
  }, [project.files]);

  useEffect(() => {
    setSelectedIds(project.submission_file_ids ?? []);
  }, [project.submission_file_ids]);

  useEffect(() => {
    if (!toast) return;
    const timer = window.setTimeout(() => setToast(""), 3500);
    return () => window.clearTimeout(timer);
  }, [toast]);

  const myTasks = project.tasks.filter((task) => task.owner_id === currentUser?.id);
  const selectableTasks = isLead ? project.tasks : myTasks;
  const allowedKinds = isLead ? KINDS : MEMBER_KINDS;
  const savedSubmissionCount = project.submission_file_ids?.length ?? 0;
  const effectiveSubmissionCount = project.submission_selection_set
    ? savedSubmissionCount
    : files.filter((item) => item.kind === "submission").length;

  useEffect(() => {
    if (!allowedKinds.includes(kind)) setKind("material");
    if (taskId && !selectableTasks.some((task) => String(task.id) === taskId)) setTaskId("");
  }, [isLead, currentUser?.id, project.tasks]);

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!file) {
      setError("请选择文件");
      return;
    }
    if (!isLead && !taskId) {
      setError("请选择你负责的任务后再上传材料");
      return;
    }
    setBusy(true);
    setError("");
    const form = new FormData();
    form.append("file", file);
    form.append("kind", kind);
    if (taskId) form.append("task_id", taskId);
    try {
      await api.uploadFile(project.id, form);
      const list = await api.listFiles(project.id);
      setFiles(list);
      setFile(null);
      setTaskId("");
      (event.target as HTMLFormElement).reset();
      await refresh();
      setToast("文件已上传");
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const toggleSubmission = (fileId: number) => {
    setSelectedIds((prev) =>
      prev.includes(fileId) ? prev.filter((id) => id !== fileId) : [...prev, fileId]
    );
  };

  const saveSubmission = async () => {
    if (
      selectedIds.length === 0 &&
      !window.confirm("保存空清单后，评审将不再读取旧最终稿。确认清空本次提交？")
    ) {
      return;
    }
    setSubmissionBusy(true);
    setError("");
    try {
      await api.setSubmission(project.id, selectedIds);
      await refresh();
      setToast(selectedIds.length ? "本次提交文件已保存" : "本次提交已清空，请重新选择最终提交稿");
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSubmissionBusy(false);
    }
  };

  const exportPackage = async () => {
    setExportBusy(true);
    setError("");
    try {
      await api.exportSubmission(project.id);
      setToast("提交包已开始下载，内含文件名、任务与版本时间清单");
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setExportBusy(false);
    }
  };

  const remove = async (asset: FileAsset) => {
    if (!window.confirm(`确认删除「${asset.filename}」吗？`)) return;
    try {
      await api.deleteFile(asset.id);
      setFiles((prev) => prev.filter((item) => item.id !== asset.id));
      await refresh();
    } catch (err) {
      setError((err as Error).message);
    }
  };

  const visible = filter === "all" ? files : files.filter((item) => item.kind === filter);

  return (
    <section>
      <div className="board-toolbar">
        <div>
          <h2>材料与文件</h2>
          <p className="muted small">
            上传作业要求、阶段材料和最终提交件。材料会自动关联任务并提取文本，供巡检和评分检查使用。
            {isLead
              ? "你是队长，可上传任意类型并关联任意任务。"
              : "你只能上传「阶段材料/附件」，且必须关联自己负责的任务。"}
          </p>
        </div>
      </div>

      <form className="panel upload-panel" onSubmit={submit}>
        <div className="upload-grid">
          <label className="field">
            <span>文件类型</span>
            <select value={kind} onChange={(event) => setKind(event.target.value)}>
              {allowedKinds.map((item) => (
                <option key={item} value={item}>
                  {KIND_LABELS[item]}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>{isLead ? "关联任务（选填）" : "关联任务（必选）"}</span>
            <select value={taskId} onChange={(event) => setTaskId(event.target.value)}>
              <option value="">{isLead ? "不关联" : "选择你负责的任务"}</option>
              {selectableTasks.map((task) => (
                <option key={task.id} value={task.id}>
                  #{task.id} {task.title}
                </option>
              ))}
            </select>
          </label>
          <label className="field file-field">
            <span>选择文件（≤25MB）</span>
            <input
              type="file"
              onChange={(event) => setFile(event.target.files?.[0] ?? null)}
              accept=".txt,.md,.pdf,.docx,.pptx,.csv,.json,.png,.jpg,.jpeg,.zip"
            />
          </label>
          <button className="btn primary" type="submit" disabled={busy}>
            {busy ? "上传中…" : "上传文件"}
          </button>
        </div>
        <p className="muted small">支持文本抽取：txt / md / csv / pdf / docx；其他格式仅存档。</p>
      </form>

      {error && <div className="alert error">{error}</div>}
      {toast && <div className="alert success">{toast}</div>}
      {!isLead && myTasks.length === 0 && (
        <div className="alert info">你目前没有负责任务，暂时不能上传材料；如需上传请让队长先给你分配任务。</div>
      )}

      <div className="panel submission-panel">
        <div className="panel-head">
          <h3>本次提交</h3>
          <span className="pill">{selectedIds.length} 个文件</span>
        </div>
        <p className="muted small">
          评审只会读取这里选中的文件作为最终提交稿；未选中的阶段材料与历史草稿不会进入评分。
          {!project.submission_selection_set &&
            selectedIds.length === 0 &&
            "尚未设置过提交清单，系统会临时使用标记为「最终提交」的旧文件。"}
          {project.submission_selection_set &&
            selectedIds.length === 0 &&
            "本次提交已清空，评审不会读取任何文件，请重新勾选最终提交稿后保存。"}
        </p>
        {isLead ? (
          <div className="inline-actions">
            <button className="btn ghost small-btn" onClick={saveSubmission} disabled={submissionBusy}>
              {submissionBusy ? "保存中…" : "保存本次提交"}
            </button>
            <button
              className="btn primary small-btn"
              onClick={exportPackage}
              disabled={exportBusy || effectiveSubmissionCount === 0}
              title={effectiveSubmissionCount === 0 ? "先勾选并保存本次提交文件" : undefined}
            >
              {exportBusy ? "打包中…" : "导出提交包（ZIP）"}
            </button>
            <span className="muted small">ZIP 内附文件名、对应任务与版本时间清单。</span>
          </div>
        ) : (
          <span className="muted small">由队长选择本次提交文件。</span>
        )}
      </div>

      <div className="filter-row">
        <button className={`chip ${filter === "all" ? "active" : ""}`} onClick={() => setFilter("all")}>
          全部 {files.length}
        </button>
        {KINDS.map((item) => (
          <button
            key={item}
            className={`chip ${filter === item ? "active" : ""}`}
            onClick={() => setFilter(item)}
          >
            {KIND_LABELS[item]} {files.filter((asset) => asset.kind === item).length}
          </button>
        ))}
      </div>

      <div className="file-list panel">
        {visible.length === 0 ? (
          <div className="empty-inline">这个分类下还没有文件。</div>
        ) : (
          visible.map((asset) => (
            <div key={asset.id} className="file-row">
              <div className="file-icon">{asset.filename.split(".").pop()?.toUpperCase().slice(0, 4) || "FILE"}</div>
              <div className="file-main">
                <div className="file-name-line">
                  <strong>{asset.filename}</strong>
                  <span className={`pill kind-${asset.kind}`}>{KIND_LABELS[asset.kind] ?? asset.kind}</span>
                  {selectedIds.includes(asset.id) && <span className="pill">本次提交</span>}
                  {asset.task_id && <span className="muted small">任务 #{asset.task_id}</span>}
                </div>
                <span className="muted small">
                  {fileSize(asset.size_bytes)} · {asset.uploader_name ?? "未知上传者"} · {formatDateTime(asset.created_at)}
                </span>
              </div>
              <div className="file-actions">
                {isLead && asset.kind !== "requirement" && (
                  <label className="submission-check">
                    <input
                      type="checkbox"
                      checked={selectedIds.includes(asset.id)}
                      onChange={() => toggleSubmission(asset.id)}
                    />
                    本次提交
                  </label>
                )}
                <button
                  className="btn ghost small-btn"
                  onClick={() => void api.downloadFile(asset.id, asset.filename)}
                >
                  下载
                </button>
                {(isLead || asset.uploader_id === currentUser?.id) && (
                  <button className="btn ghost small-btn danger" onClick={() => remove(asset)}>
                    删除
                  </button>
                )}
              </div>
            </div>
          ))
        )}
      </div>
    </section>
  );
}
