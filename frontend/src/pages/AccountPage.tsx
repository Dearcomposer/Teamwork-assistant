import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";

import { api, User } from "../api";
import { useAuth } from "../auth";
import { initials } from "../utils";

// 预设头像色盘
const AVATAR_PALETTE = [
  "#4f46e5",
  "#0ea5e9",
  "#10b981",
  "#f59e0b",
  "#ef4444",
  "#8b5cf6",
  "#ec4899",
  "#14b8a6",
  "#f97316",
  "#6366f1",
];

const EMPTY: User = {
  id: 0,
  uid: "",
  name: "",
  email: "",
  role: "student",
  avatar_color: AVATAR_PALETTE[0],
  school: "",
  college: "",
  class_name: "",
  student_id: "",
  bio: "",
};

export default function AccountPage() {
  const { user, refreshMe } = useAuth();
  const navigate = useNavigate();
  const [form, setForm] = useState<User>(EMPTY);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [toast, setToast] = useState("");

  useEffect(() => {
    if (user) {
      setForm({ ...user });
    }
  }, [user]);

  useEffect(() => {
    if (!toast) return;
    const t = window.setTimeout(() => setToast(""), 2400);
    return () => window.clearTimeout(t);
  }, [toast]);

  if (!user) {
    return (
      <div className="empty-card">
        <p>未登录，无法查看账户信息。</p>
        <button className="btn primary" onClick={() => navigate("/login")}>
          去登录
        </button>
      </div>
    );
  }

  const dirty = useMemo(() => {
    if (!user) return false;
    return (
      form.name !== user.name ||
      form.avatar_color !== user.avatar_color ||
      form.school !== (user.school ?? "") ||
      form.college !== (user.college ?? "") ||
      form.class_name !== (user.class_name ?? "") ||
      form.student_id !== (user.student_id ?? "") ||
      form.bio !== (user.bio ?? "")
    );
  }, [form, user]);

  const patch = (key: keyof User, value: string) => setForm((prev) => ({ ...prev, [key]: value }));

  const reset = () => {
    if (!user) return;
    setForm({ ...user });
  };

  const save = async () => {
    setBusy(true);
    setError("");
    try {
      await api.updateMe({
        name: form.name.trim(),
        avatar_color: form.avatar_color,
        school: form.school.trim(),
        college: form.college.trim(),
        class_name: form.class_name.trim(),
        student_id: form.student_id.trim(),
        bio: form.bio.trim(),
      });
      await refreshMe();
      setToast("账户资料已保存");
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="account-page">
      <div className="board-toolbar">
        <div>
          <button className="btn ghost small-btn" onClick={() => navigate(-1)} title="返回上一页">
            ← 返回
          </button>
          <h2>账户资料</h2>
          <p className="muted small">邮箱和 UID 不可修改；其余信息可随时更新。</p>
        </div>
        <div className="toolbar-actions">
          <Link to="/" className="btn ghost">
            回到我的项目
          </Link>
        </div>
      </div>

      {error && <div className="alert error">{error}</div>}
      {toast && <div className="alert success">{toast}</div>}

      <div className="account-grid">
        <div className="panel account-summary">
          <div className="account-avatar-block">
            <span className="user-avatar big" style={{ background: form.avatar_color }}>
              {initials(form.name)}
            </span>
            <div>
              <strong className="account-name">{form.name || "未命名"}</strong>
              <small className="muted">UID {user.uid}</small>
              <small className="muted">{user.email}</small>
              {(form.school || form.college || form.class_name) && (
                <small className="muted">
                  {[form.school, form.college, form.class_name].filter(Boolean).join(" · ")}
                </small>
              )}
            </div>
          </div>
          <div className="avatar-palette">
            <span className="muted small">头像颜色</span>
            <div className="palette-list">
              {AVATAR_PALETTE.map((color) => (
                <button
                  key={color}
                  className={`palette-swatch ${form.avatar_color === color ? "active" : ""}`}
                  style={{ background: color }}
                  onClick={() => patch("avatar_color", color)}
                  title={color}
                  type="button"
                />
              ))}
              <label className="palette-custom">
                <input
                  type="color"
                  value={form.avatar_color}
                  onChange={(e) => patch("avatar_color", e.target.value.toUpperCase())}
                />
                自定义
              </label>
            </div>
          </div>
        </div>

        <div className="panel">
          <div className="panel-head">
            <h3>基本信息</h3>
          </div>
          <div className="field-grid">
            <label className="field">
              <span>姓名</span>
              <input
                value={form.name}
                maxLength={80}
                onChange={(e) => patch("name", e.target.value)}
                placeholder="你的名字"
              />
            </label>
            <label className="field">
              <span>学号</span>
              <input
                value={form.student_id}
                maxLength={40}
                onChange={(e) => patch("student_id", e.target.value)}
                placeholder="选填"
              />
            </label>
            <label className="field span-2">
              <span>学校</span>
              <input
                value={form.school}
                maxLength={120}
                onChange={(e) => patch("school", e.target.value)}
                placeholder="如：清华大学"
              />
            </label>
            <label className="field">
              <span>学院</span>
              <input
                value={form.college}
                maxLength={120}
                onChange={(e) => patch("college", e.target.value)}
                placeholder="选填"
              />
            </label>
            <label className="field">
              <span>班级</span>
              <input
                value={form.class_name}
                maxLength={60}
                onChange={(e) => patch("class_name", e.target.value)}
                placeholder="选填"
              />
            </label>
            <label className="field span-2">
              <span>个人简介</span>
              <textarea
                rows={3}
                value={form.bio}
                maxLength={500}
                onChange={(e) => patch("bio", e.target.value)}
                placeholder="一句话介绍一下自己（选填）"
              />
            </label>
          </div>

          <div className="account-actions">
            <button className="btn ghost" onClick={reset} disabled={!dirty || busy}>
              还原
            </button>
            <button className="btn primary" onClick={save} disabled={!dirty || busy}>
              {busy ? "保存中…" : "保存修改"}
            </button>
          </div>
        </div>
      </div>
    </section>
  );
}
