import { ReactNode, useState } from "react";
import { Link, useLocation } from "react-router-dom";

import { useAuth } from "../auth";
import { copyText, initials, inviteUrl } from "../utils";

export function TopBar({ children }: { children?: ReactNode }) {
  const { user, logout } = useAuth();
  const [copied, setCopied] = useState<"" | "uid" | "link">("");
  const location = useLocation();

  const copy = async (value: string, kind: "uid" | "link") => {
    await copyText(value);
    setCopied(kind);
    window.setTimeout(() => setCopied(""), 1600);
  };

  const isActive = (path: string) =>
    path === "/account" ? location.pathname === "/account" : location.pathname.startsWith(path);

  return (
    <header className="topbar">
      <Link to="/" className="brand">
        <span className="brand-mark">组</span>
        <span>
          <strong>小组作业助手</strong>
          <small>Group Work Assistant</small>
        </span>
      </Link>
      <div className="topbar-right">
        {children}
        {user && (
          <>
            <Link to="/" className={`chip-btn nav-link ${isActive("/") ? "active" : ""}`}>
              我的项目
            </Link>
            <Link to="/account" className={`chip-btn nav-link ${isActive("/account") ? "active" : ""}`}>
              账户
            </Link>
            <div className="user-chip">
              <span className="user-avatar" style={{ background: user.avatar_color }}>
                {initials(user.name)}
              </span>
              <span className="user-meta">
                <strong>{user.name}</strong>
                <small>UID {user.uid}</small>
              </span>
              <span className="uid-actions">
                <button className="chip-btn" onClick={() => copy(user.uid, "uid")} title="复制我的 UID">
                  {copied === "uid" ? "已复制" : "UID"}
                </button>
                <button className="chip-btn" onClick={() => copy(inviteUrl(user.uid), "link")} title="复制邀请链接">
                  {copied === "link" ? "已复制" : "邀请链接"}
                </button>
              </span>
              <button className="btn ghost small-btn" onClick={() => void logout()}>
                退出登录
              </button>
            </div>
          </>
        )}
      </div>
    </header>
  );
}
