const API_BASE = (import.meta.env.VITE_API_BASE as string | undefined) ?? "/api";

export const TOKEN_KEY = "gwa_token";
export const AUTH_EXPIRED_EVENT = "gwa:auth-expired";

// 使用 sessionStorage 按标签页隔离登录态：同一浏览器不同标签页可同时登录不同账号，
// 互不覆盖；关闭标签页后该页登录态结束。
export function getToken(): string | null {
  return sessionStorage.getItem(TOKEN_KEY);
}

export function setToken(token: string): void {
  sessionStorage.setItem(TOKEN_KEY, token);
}

export function clearToken(): void {
  sessionStorage.removeItem(TOKEN_KEY);
}

export interface User {
  id: number;
  uid: string;
  name: string;
  email: string;
  role: string;
  avatar_color: string;
  school: string;
  college: string;
  class_name: string;
  student_id: string;
  bio: string;
}

export interface PublicUser {
  uid: string;
  name: string;
  avatar_color: string;
}

export interface Collaborator extends PublicUser {
  shared_projects: number;
}

export interface AuthResponse {
  access_token: string;
  token_type: string;
  user: User;
}

export interface Member {
  user_id: number;
  uid: string;
  name: string;
  role: string;
  avatar_color: string;
}

export interface ProjectStats {
  total_tasks: number;
  done_tasks: number;
  overdue_tasks: number;
  blocked_tasks: number;
  progress_percent: number;
  days_left: number | null;
  file_count: number;
}

export interface Project {
  id: number;
  title: string;
  course: string;
  description: string;
  status: string;
  deadline: string | null;
  requirement_text: string;
  rubric_text: string;
  /** 队长选定的「本次提交」文件 ID 集合 */
  submission_file_ids: number[];
  /** 是否已设置过提交清单（true 时以 submission_file_ids 为准，允许为空） */
  submission_selection_set: boolean;
  owner_id: number | null;
  created_at: string;
  members: Member[];
  stats: ProjectStats;
}

export interface Task {
  id: number;
  project_id: number;
  title: string;
  description: string;
  owner_id: number | null;
  owner_name: string | null;
  /** 由进度推导：0 未开始 / 1-99 进行中 / 100 已完成 */
  status: "todo" | "in_progress" | "done";
  is_blocked: boolean;
  blocked_reason: string;
  blocked_at: string | null;
  blocked_by: number | null;
  blocked_by_name: string | null;
  priority: "high" | "medium" | "low";
  progress: number;
  start_date: string | null;
  due_date: string | null;
  estimated_hours: number;
  deliverable: string;
  rubric_refs: string[];
  order_index: number;
  depends_on: number[];
  updated_at: string | null;
}

export interface FileAsset {
  id: number;
  project_id: number;
  uploader_id: number | null;
  uploader_name: string | null;
  task_id: number | null;
  kind: string;
  filename: string;
  content_type: string;
  size_bytes: number;
  created_at: string;
  download_url: string;
}

export interface HandoffFile {
  id: number;
  filename: string;
  kind: string;
  created_at: string;
  download_url: string;
}

export interface UpstreamHandoff {
  upstream_task_id: number;
  upstream_task_title: string;
  owner_name: string | null;
  note: string;
  handed_off_at: string | null;
  files: HandoffFile[];
  /** waiting=上游尚未交付 / delivered=待接收 / accepted=已接收 / needs_more=需要补充 */
  status: "waiting" | "delivered" | "accepted" | "needs_more";
  ack_note: string;
  ack_at: string | null;
}

export interface WaitingTask {
  task_id: number;
  task_title: string;
  owner_name: string | null;
  ack_status: string | null;
}

export interface TaskHandoff {
  task_id: number;
  handoff_note: string;
  handoff_file_ids: number[];
  handed_off_at: string | null;
  upstream: UpstreamHandoff[];
  waiting: WaitingTask[];
}

export interface NextStepItem {
  kind: "due_soon" | "ready_to_start" | "needs_more";
  project_id: number;
  project_title: string;
  task_id: number;
  task_title: string;
  due_date: string | null;
  message: string;
  upstream_task_id: number | null;
  upstream_task_title: string | null;
}

export interface MyNextSteps {
  due_soon: NextStepItem[];
  ready_to_start: NextStepItem[];
  needs_more: NextStepItem[];
}

export interface Message {
  id: number;
  project_id: number;
  sender_type: "user" | "agent" | "system";
  sender_id: number | null;
  sender_name: string | null;
  content: string;
  meta: Record<string, any>;
  created_at: string;
}

export interface Reminder {
  id: number;
  project_id: number;
  task_id: number | null;
  user_id: number | null;
  kind: string;
  code?: string;
  severity?: string;
  message: string;
  due_at: string | null;
  status: string;
  /** 当前登录用户是否已读 */
  read?: boolean;
  read_at?: string | null;
  created_at: string;
}

export interface AgentRun {
  id: number;
  project_id: number;
  thread_id: string;
  graph: "planning" | "monitoring" | "review";
  status: "running" | "waiting_confirmation" | "completed" | "failed";
  interrupt: Record<string, any> | null;
  result: Record<string, any> | null;
  error: string | null;
  created_at: string;
  updated_at: string;
}

export interface ProjectDetail extends Project {
  tasks: Task[];
  files: FileAsset[];
  reminders: Reminder[];
  latest_run: AgentRun | null;
  /** 所有仍在等待确认的运行（分工 / 巡检），与最近一次运行无关 */
  pending_runs: AgentRun[];
}

export interface PlanTask {
  key: string;
  /** 看板已有任务 ID；有值表示延续任务，会保留原进度与附件 */
  task_id?: number | null;
  title: string;
  description: string;
  owner_id: number | null;
  owner_name: string;
  priority: "high" | "medium" | "low";
  estimated_hours: number;
  start_date: string;
  due_date: string;
  deliverable: string;
  rubric_refs: string[];
  depends_on_keys: string[];
}

export interface Plan {
  summary: string;
  tasks: PlanTask[];
  checkpoints: { date: string; goal: string }[];
  risks: string[];
  generated_by?: string;
  revision?: number;
}

export interface Adjustment {
  task_id: number | null;
  action: string;
  reason: string;
  message: string;
  new_due_date: string | null;
  new_owner_id: number | null;
  new_priority?: string | null;
}

export interface Finding {
  type: string;
  severity: "high" | "medium" | "low";
  task_id: number | null;
  task_title?: string;
  owner_name?: string | null;
  message: string;
  due_date?: string | null;
  progress?: number | null;
}

export interface ReviewItem {
  criterion: string;
  weight: number;
  score: number;
  comment: string;
  /** 对应的提交文件名 */
  file?: string;
  /** 提交稿中的证据段落 */
  evidence?: string;
}

export interface SubmissionInfo {
  file_ids: number[];
  files: {
    id: number;
    filename: string;
    kind: string;
    readable: boolean;
    /** full=已读取 / partial=部分读取 / unreadable=无法读取 */
    read_status?: "full" | "partial" | "unreadable";
    included_chars?: number;
    total_chars?: number;
  }[];
  readable_count: number;
  has_readable_submission: boolean;
}

export interface Review {
  /** pending_materials：缺少可读取提交稿，只提示待补材料 */
  status?: "scored" | "pending_materials";
  total_score: number | null;
  verdict: string;
  items: ReviewItem[];
  missing: string[];
  risks: string[];
  suggestions: string[];
  submission?: SubmissionInfo;
  stats?: {
    completion_percent: number;
    done_tasks: number;
    total_tasks: number;
    submission_files?: number;
  };
  generated_by?: string;
}

function isAuthPath(path: string): boolean {
  return path === "/auth/login" || path === "/auth/register";
}

function handleUnauthorized(): void {
  clearToken();
  window.dispatchEvent(new Event(AUTH_EXPIRED_EVENT));
}

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const headers: Record<string, string> = { ...(options.headers as Record<string, string> | undefined) };
  if (!(options.body instanceof FormData)) {
    headers["Content-Type"] = "application/json";
  }
  const token = getToken();
  if (token) headers.Authorization = `Bearer ${token}`;

  const response = await fetch(`${API_BASE}${path}`, { ...options, headers });
  if (!response.ok) {
    if (response.status === 401 && !isAuthPath(path)) {
      handleUnauthorized();
    }
    let detail = `请求失败（${response.status}）`;
    try {
      const data = await response.json();
      detail = data.detail || detail;
      if (Array.isArray(detail)) detail = "参数校验失败";
    } catch {
      /* ignore */
    }
    throw new Error(String(detail));
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

export const api = {
  login: (email: string, password: string) =>
    request<AuthResponse>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    }),
  register: (name: string, email: string, password: string) =>
    request<AuthResponse>("/auth/register", {
      method: "POST",
      body: JSON.stringify({ name, email, password }),
    }),
  logout: () => request<void>("/auth/logout", { method: "POST" }),
  me: () => request<User>("/auth/me"),
  updateMe: (payload: Record<string, unknown>) =>
    request<User>("/auth/me", { method: "PATCH", body: JSON.stringify(payload) }),

  lookupUser: (uid: string) => request<PublicUser>(`/users/lookup?uid=${encodeURIComponent(uid)}`),
  collaboratorCandidates: (projectId: number) =>
    request<Collaborator[]>(`/projects/${projectId}/collaborator-candidates`),
  addMember: (projectId: number, uid: string) =>
    request<Member[]>(`/projects/${projectId}/members`, {
      method: "POST",
      body: JSON.stringify({ uid }),
    }),
  removeMember: (projectId: number, userId: number) =>
    request<Member[]>(`/projects/${projectId}/members/${userId}`, { method: "DELETE" }),

  listProjects: () => request<Project[]>("/projects"),
  myNextSteps: () => request<MyNextSteps>("/my/next-steps"),
  getProject: (id: number) => request<ProjectDetail>(`/projects/${id}`),
  createProject: (payload: Record<string, unknown>) =>
    request<ProjectDetail>("/projects", { method: "POST", body: JSON.stringify(payload) }),
  updateProject: (id: number, payload: Record<string, unknown>) =>
    request<Project>(`/projects/${id}`, { method: "PATCH", body: JSON.stringify(payload) }),
  updateTask: (id: number, payload: Record<string, unknown>) =>
    request<Task>(`/tasks/${id}`, { method: "PATCH", body: JSON.stringify(payload) }),
  createTask: (projectId: number, payload: Record<string, unknown>) =>
    request<Task>(`/projects/${projectId}/tasks`, { method: "POST", body: JSON.stringify(payload) }),
  saveTasksBatch: (projectId: number, payload: Record<string, unknown>) =>
    request<{ batch_id: string; replayed: boolean; tasks: Task[] }>(
      `/projects/${projectId}/tasks/batch`,
      { method: "PUT", body: JSON.stringify(payload) },
    ),
  deleteTask: (taskId: number) => request<void>(`/tasks/${taskId}`, { method: "DELETE" }),
  blockTask: (taskId: number, reason: string) =>
    request<Task>(`/tasks/${taskId}/block`, { method: "POST", body: JSON.stringify({ reason }) }),
  unblockTask: (taskId: number) =>
    request<Task>(`/tasks/${taskId}/unblock`, { method: "POST" }),
  transferLead: (projectId: number, userId: number) =>
    request<Member[]>(`/projects/${projectId}/transfer-lead`, {
      method: "POST",
      body: JSON.stringify({ user_id: userId }),
    }),
  addProgress: (id: number, progress: number, note: string) =>
    request(`/tasks/${id}/progress`, { method: "POST", body: JSON.stringify({ progress, note }) }),
  getTaskHandoff: (taskId: number) => request<TaskHandoff>(`/tasks/${taskId}/handoff`),
  ackTaskHandoff: (
    taskId: number,
    payload: { upstream_task_id: number; status: "accepted" | "needs_more"; note?: string },
  ) =>
    request<TaskHandoff>(`/tasks/${taskId}/handoff/ack`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  listMessages: (projectId: number) => request<Message[]>(`/projects/${projectId}/messages`),
  sendMessage: (projectId: number, content: string) =>
    request<Message[]>(`/projects/${projectId}/messages`, {
      method: "POST",
      body: JSON.stringify({ content }),
    }),
  setSubmission: (projectId: number, fileIds: number[]) =>
    request<{ file_ids: number[] }>(`/projects/${projectId}/submission`, {
      method: "PUT",
      body: JSON.stringify({ file_ids: fileIds }),
    }),
  listFiles: (projectId: number) => request<FileAsset[]>(`/projects/${projectId}/files`),
  uploadFile: (projectId: number, form: FormData) =>
    request<FileAsset>(`/projects/${projectId}/files`, { method: "POST", body: form }),
  deleteFile: (fileId: number) => request<void>(`/files/${fileId}`, { method: "DELETE" }),
  downloadFile: async (fileId: number, filename: string) => {
    const token = getToken();
    const response = await fetch(`${API_BASE}/files/${fileId}/download`, {
      headers: token ? { Authorization: `Bearer ${token}` } : undefined,
    });
    if (!response.ok) {
      if (response.status === 401) handleUnauthorized();
      throw new Error(`下载失败（${response.status}）`);
    }
    const blob = await response.blob();
    const objectUrl = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = objectUrl;
    anchor.download = filename;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    URL.revokeObjectURL(objectUrl);
  },
  exportSubmission: async (projectId: number) => {
    const token = getToken();
    const response = await fetch(`${API_BASE}/projects/${projectId}/submission/export`, {
      headers: token ? { Authorization: `Bearer ${token}` } : undefined,
    });
    if (!response.ok) {
      if (response.status === 401) handleUnauthorized();
      let detail = `导出失败（${response.status}）`;
      try {
        const data = await response.json();
        detail = data.detail || detail;
      } catch {
        /* ignore */
      }
      throw new Error(String(detail));
    }
    const blob = await response.blob();
    const disposition = response.headers.get("Content-Disposition") || "";
    const match = /filename\*=UTF-8''([^;]+)/i.exec(disposition);
    const filename = match ? decodeURIComponent(match[1]) : "提交包.zip";
    const objectUrl = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = objectUrl;
    anchor.download = filename;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    URL.revokeObjectURL(objectUrl);
  },
  startPlan: (projectId: number) =>
    request<AgentRun>(`/projects/${projectId}/agent/plan`, { method: "POST" }),
  startMonitor: (projectId: number) =>
    request<AgentRun>(`/projects/${projectId}/agent/monitor`, { method: "POST" }),
  startReview: (projectId: number) =>
    request<AgentRun>(`/projects/${projectId}/agent/review`, { method: "POST" }),
  listRuns: (projectId: number, graph?: string) =>
    request<AgentRun[]>(`/projects/${projectId}/agent/runs${graph ? `?graph=${graph}` : ""}`),
  resumeRun: (runId: number, payload: Record<string, unknown>) =>
    request<AgentRun>(`/agent/runs/${runId}/resume`, { method: "POST", body: JSON.stringify(payload) }),
  runSchedulerCheck: (projectId: number) =>
    request<{
      summary: string;
      findings: Finding[];
      reminders_created: number;
      reminders: Reminder[];
      checked_at: string;
    }>(`/projects/${projectId}/scheduler/check`, { method: "POST" }),
  listReminders: (projectId: number) => request<Reminder[]>(`/projects/${projectId}/reminders`),
  updateReminder: (reminderId: number, status: string) =>
    request<Reminder>(`/reminders/${reminderId}`, { method: "PATCH", body: JSON.stringify({ status }) }),
  systemInfo: () =>
    request<{
      app: string;
      llm_enabled: boolean;
      llm_model: string | null;
      checkpointer: string;
      database: string;
      scheduler: { running: boolean; jobs: { id: string; next_run_time: string | null }[] };
    }>("/system/info"),
};
