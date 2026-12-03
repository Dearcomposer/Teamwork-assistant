export const PROJECT_STATUS_LABELS: Record<string, string> = {
  draft: "待规划",
  planning: "规划中",
  active: "进行中",
  review: "待提交",
  done: "已完成",
};

export const ACTION_LABELS: Record<string, string> = {
  reschedule: "重排截止",
  reassign: "改派负责人",
  remind: "提醒",
  request_upload: "催交材料",
  unblock: "解除阻塞",
  escalate: "升级处理",
};

export const REMINDER_KIND_LABELS: Record<string, string> = {
  deadline: "截止提醒",
  blocked: "受阻提醒",
  missing_material: "材料缺失",
  adjustment: "调整建议",
  member_removed: "成员移除",
};

export const KIND_LABELS: Record<string, string> = {
  requirement: "作业要求",
  material: "阶段材料",
  submission: "最终提交",
  attachment: "附件",
};

export function formatDate(value?: string | null): string {
  if (!value) return "未设置";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value.slice(0, 10);
  return date.toLocaleDateString("zh-CN", { month: "2-digit", day: "2-digit" });
}

export function formatDateTime(value?: string | null): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function dateInput(value?: string | null): string {
  return value ? value.slice(0, 10) : "";
}

/** 把后端的 UTC 时间转成 <input type="datetime-local"> 需要的本地时间。 */
export function toDateTimeInput(value?: string | null): string {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  const pad = (num: number) => String(num).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(
    date.getHours(),
  )}:${pad(date.getMinutes())}`;
}

/** 展示截止时间：按后端约定存为 12:00 UTC 的为纯日期，否则显示本地时分。 */
export function formatDue(value?: string | null): string {
  if (!value) return "未设置";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value.slice(0, 10);
  const dateOnly = date.getUTCHours() === 12 && date.getUTCMinutes() === 0;
  if (dateOnly) return formatDate(value);
  return date.toLocaleString("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function daysLeft(value?: string | null): number | null {
  if (!value) return null;
  const deadline = new Date(value);
  if (Number.isNaN(deadline.getTime())) return null;
  return Math.max(0, Math.ceil((deadline.getTime() - Date.now()) / 86400000));
}

export function dueTone(value?: string | null, status?: string): "overdue" | "soon" | "normal" {
  if (!value) return "normal";
  if (status === "done") return "normal";
  const diff = new Date(value).getTime() - Date.now();
  if (diff < 0) return "overdue";
  if (diff < 2 * 86400000) return "soon";
  return "normal";
}

export function fileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

export function initials(name?: string | null): string {
  return (name || "?").trim().slice(0, 1);
}

export function runStatusLabel(status: string): string {
  const labels: Record<string, string> = {
    running: "运行中",
    waiting_confirmation: "等待确认",
    completed: "已完成",
    failed: "失败",
  };
  return labels[status] ?? status;
}

export function runErrorText(error: string | null | undefined): string {
  if (!error) return "运行失败";
  if (error.includes("consuming input failed") || error.includes("server closed the connection")) {
    return "数据库连接中断，本次运行未完成（通常是数据库或后端重启导致）。服务已恢复，请点击右上角「重新生成方案」重试。";
  }
  return error;
}

export function inviteUrl(uid: string): string {
  return `${window.location.origin}/invite/${uid}`;
}

export function parseUidInput(value: string): string {
  const raw = value.trim();
  if (!raw) return "";
  try {
    const url = new URL(raw);
    const match = url.pathname.match(/\/invite\/([A-Za-z0-9]+)/);
    if (match) return match[1].toUpperCase();
    const fromQuery = url.searchParams.get("uid");
    if (fromQuery) return fromQuery.toUpperCase();
  } catch {
    // 不是链接，按 UID 处理
  }
  return raw.toUpperCase();
}

export function isUid(value: string): boolean {
  return /^[A-Z0-9]{8}$/.test(value);
}

export async function copyText(text: string): Promise<void> {
  try {
    await navigator.clipboard.writeText(text);
    return;
  } catch {
    // 非安全上下文时回退到 textarea + execCommand
  }
  const area = document.createElement("textarea");
  area.value = text;
  area.style.position = "fixed";
  area.style.opacity = "0";
  document.body.appendChild(area);
  area.select();
  document.execCommand("copy");
  area.remove();
}
