import { FormEvent, useState } from "react";
import { Navigate, useNavigate } from "react-router-dom";

import { useAuth } from "../auth";

export default function LoginPage() {
  const { user, loading, login, register } = useAuth();
  const navigate = useNavigate();
  const [mode, setMode] = useState<"login" | "register">("login");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  if (loading) {
    return (
      <div className="auth-screen">
        <div className="empty-card">正在检查登录状态…</div>
      </div>
    );
  }
  if (user) return <Navigate to="/" replace />;

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      if (mode === "login") {
        await login(email.trim(), password);
      } else {
        await register(name.trim(), email.trim(), password);
      }
      navigate("/", { replace: true });
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const switchMode = (next: "login" | "register") => {
    setMode(next);
    setError("");
  };

  return (
    <div className="auth-screen">
      <div className="auth-card">
        <div className="auth-brand">
          <span className="brand-mark">组</span>
          <div>
            <strong>小组作业助手</strong>
            <small>Group Work Assistant</small>
          </div>
        </div>
        <h1>{mode === "login" ? "登录" : "注册新账号"}</h1>
        <p className="muted small">
          {mode === "login" ? "登录后查看你参与的小组项目与任务。" : "注册后即可创建项目，项目成员仍由队长添加。"}
        </p>

        <div className="auth-tabs">
          <button
            type="button"
            className={mode === "login" ? "on" : ""}
            onClick={() => switchMode("login")}
          >
            登录
          </button>
          <button
            type="button"
            className={mode === "register" ? "on" : ""}
            onClick={() => switchMode("register")}
          >
            注册
          </button>
        </div>

        <form className="auth-form" onSubmit={submit}>
          {mode === "register" && (
            <label className="field">
              <span>姓名</span>
              <input
                value={name}
                onChange={(event) => setName(event.target.value)}
                placeholder="例如：张三"
                autoComplete="name"
                required
              />
            </label>
          )}
          <label className="field">
            <span>邮箱</span>
            <input
              type="email"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              placeholder="zhangsan@example.com"
              autoComplete="email"
              required
            />
          </label>
          <label className="field">
            <span>密码</span>
            <input
              type="password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              placeholder={mode === "register" ? "至少 6 位" : "请输入密码"}
              autoComplete={mode === "register" ? "new-password" : "current-password"}
              minLength={6}
              required
            />
          </label>
          {error && <div className="alert error">{error}</div>}
          <button className="btn primary large" type="submit" disabled={busy}>
            {busy ? "请稍候…" : mode === "login" ? "登录" : "注册并登录"}
          </button>
        </form>

        <div className="auth-demo">
          <strong>演示账号</strong>
          <span>张三 zhangsan@example.com · 李四 lisi@example.com</span>
          <span>王五 wangwu@example.com · 赵六 zhaoliu@example.com</span>
          <span>统一初始密码：groupwork123</span>
        </div>
      </div>
    </div>
  );
}
