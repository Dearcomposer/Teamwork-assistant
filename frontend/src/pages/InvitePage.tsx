import { Link, useParams } from "react-router-dom";

import { useAuth } from "../auth";

export default function InvitePage() {
  const { uid } = useParams();
  const { user } = useAuth();
  const normalized = (uid || "").toUpperCase();

  return (
    <div className="auth-screen">
      <div className="auth-card invite-card">
        <div className="auth-brand">
          <span className="brand-mark">组</span>
          <div>
            <strong>小组作业助手</strong>
            <small>Group Work Assistant</small>
          </div>
        </div>
        <h1>小组邀请链接</h1>
        <p className="muted small">这是对方的专属 UID。请把链接发给小组队长。</p>
        <div className="invite-uid">{normalized}</div>
        <p className="muted small">
          队长登录后进入项目「成员管理」，粘贴此链接或 UID，确认昵称与头像后即可添加你。
          链接不包含邮箱等隐私信息。
        </p>
        <Link className="btn primary large" to={user ? "/" : "/login"}>
          {user ? "返回我的项目" : "登录 / 注册"}
        </Link>
      </div>
    </div>
  );
}
