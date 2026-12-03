import { useEffect, useState } from "react";

import { api, Collaborator, Member, ProjectDetail, PublicUser, User } from "../api";
import { copyText, initials, inviteUrl, isUid, parseUidInput } from "../utils";

interface MemberManagerProps {
  project: ProjectDetail;
  currentUser: User;
  onClose: () => void;
  onChanged: () => Promise<void>;
}

export default function MemberManager({ project, currentUser, onClose, onChanged }: MemberManagerProps) {
  const [members, setMembers] = useState<Member[]>(project.members);
  const [uidInput, setUidInput] = useState("");
  const [candidate, setCandidate] = useState<PublicUser | null>(null);
  const [removing, setRemoving] = useState<Member | null>(null);
  const [collaborators, setCollaborators] = useState<Collaborator[]>([]);
  const [loadingCollaborators, setLoadingCollaborators] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  useEffect(() => {
    let cancelled = false;
    setLoadingCollaborators(true);
    api
      .collaboratorCandidates(project.id)
      .then((items) => {
        if (!cancelled) setCollaborators(items);
      })
      .catch(() => {
        if (!cancelled) setCollaborators([]);
      })
      .finally(() => {
        if (!cancelled) setLoadingCollaborators(false);
      });
    return () => {
      cancelled = true;
    };
  }, [project.id]);

  const flash = (message: string) => {
    setNotice(message);
    window.setTimeout(() => setNotice(""), 2200);
  };

  const lookup = async () => {
    const uid = parseUidInput(uidInput);
    if (!isUid(uid)) {
      setError("请输入 8 位 UID，或粘贴完整的邀请链接");
      return;
    }
    if (members.some((member) => member.uid === uid)) {
      setError("该用户已经在项目中");
      return;
    }
    setBusy(true);
    setError("");
    setCandidate(null);
    try {
      const profile = await api.lookupUser(uid);
      setCandidate(profile);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const pickCollaborator = (item: Collaborator) => {
    setUidInput(item.uid);
    setCandidate(item);
    setError("");
  };

  const confirmAdd = async () => {
    if (!candidate) return;
    setBusy(true);
    setError("");
    try {
      const next = await api.addMember(project.id, candidate.uid);
      setMembers(next);
      setCandidate(null);
      setUidInput("");
      setCollaborators((items) => items.filter((item) => item.uid !== candidate.uid));
      flash(`已添加 ${candidate.name}`);
      await onChanged();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const affectedTasks = (member: Member) =>
    project.tasks.filter((task) => task.owner_id === member.user_id).length;

  const confirmRemove = async () => {
    if (!removing) return;
    const affected = affectedTasks(removing);
    setBusy(true);
    setError("");
    try {
      const next = await api.removeMember(project.id, removing.user_id);
      setMembers(next);
      setRemoving(null);
      flash(`已移除 ${removing.name}${affected > 0 ? `，${affected} 个任务待认领` : ""}`);
      await onChanged();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const copyMyLink = async () => {
    await copyText(inviteUrl(currentUser.uid));
    flash("你的邀请链接已复制");
  };

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal-card wide member-manager" onClick={(event) => event.stopPropagation()}>
        <div className="modal-head">
          <div>
            <h2>成员管理</h2>
            <p className="muted small">只支持 UID 精确邀请，不展示全站用户列表或邮箱。移除成员后其任务变为待认领，进度与材料保留。</p>
          </div>
          <button className="icon-btn" onClick={onClose}>
            关闭
          </button>
        </div>

        <div className="member-current">
          <span className="muted small">当前成员（{members.length}）</span>
          <div className="member-current-grid">
            {members.map((member) => (
              <div key={member.user_id} className="member-current-item">
                <span className="avatar" style={{ background: member.avatar_color }}>
                  {initials(member.name)}
                </span>
                <span className="member-current-meta">
                  <strong>{member.name}</strong>
                  <small>
                    UID {member.uid}
                    {member.role === "lead" ? " · 队长" : ""}
                  </small>
                </span>
                {member.user_id !== currentUser.id && (
                  <button
                    className="icon-btn danger-text member-remove"
                    onClick={() => {
                      setRemoving(member);
                      setError("");
                    }}
                    disabled={busy}
                    title="移除后其任务会变为待认领"
                  >
                    移除
                  </button>
                )}
              </div>
            ))}
          </div>

          {removing && (
            <div className="candidate-card remove-confirm">
              <span className="avatar large" style={{ background: removing.avatar_color }}>
                {initials(removing.name)}
              </span>
              <div>
                <strong>移除 {removing.name}？</strong>
                <small>
                  {affectedTasks(removing) > 0
                    ? `其名下 ${affectedTasks(removing)} 个任务会变为待认领，进度与材料保留。`
                    : "其名下没有任务。"}
                </small>
              </div>
              <div className="candidate-actions">
                <button className="btn ghost small-btn" onClick={() => setRemoving(null)} disabled={busy}>
                  取消
                </button>
                <button className="btn danger-solid small-btn" onClick={confirmRemove} disabled={busy}>
                  {busy ? "移除中…" : "确认移除"}
                </button>
              </div>
            </div>
          )}
        </div>

        <div className="member-add">
          <label className="field">
            <span>输入对方 UID 或邀请链接</span>
            <div className="inline-actions">
              <input
                value={uidInput}
                onChange={(event) => {
                  setUidInput(event.target.value);
                  setCandidate(null);
                  setError("");
                }}
                placeholder="例如：ABCD2345，或 https://.../invite/ABCD2345"
              />
              <button className="btn primary" onClick={lookup} disabled={busy || !uidInput.trim()}>
                {busy ? "查询中…" : "查找并确认"}
              </button>
            </div>
          </label>
          <div className="member-hint-row">
            <span className="muted small">让对方在顶栏复制自己的邀请链接发给你；也可直接输入 8 位 UID。</span>
            <button className="btn ghost small-btn" onClick={copyMyLink}>
              复制我的邀请链接
            </button>
          </div>

          {candidate && (
            <div className="candidate-card">
              <span className="avatar large" style={{ background: candidate.avatar_color }}>
                {initials(candidate.name)}
              </span>
              <div>
                <strong>{candidate.name}</strong>
                <small>UID {candidate.uid}</small>
              </div>
              <div className="candidate-actions">
                <button className="btn ghost small-btn" onClick={() => setCandidate(null)}>
                  取消
                </button>
                <button className="btn primary small-btn" onClick={confirmAdd} disabled={busy}>
                  {busy ? "添加中…" : "确认添加"}
                </button>
              </div>
            </div>
          )}

          {error && <div className="alert error">{error}</div>}
          {notice && <div className="alert success">{notice}</div>}
        </div>

        <div className="collaborator-section">
          <div className="panel-head">
            <h3>合作过的成员</h3>
            <span className="muted small">按历史共同项目推导，不是好友关系</span>
          </div>
          {loadingCollaborators ? (
            <div className="muted small">正在加载…</div>
          ) : collaborators.length === 0 ? (
            <div className="muted small">暂时没有可快捷添加的合作成员。</div>
          ) : (
            <div className="collaborator-grid">
              {collaborators.map((item) => (
                <button key={item.uid} className="collaborator-card" onClick={() => pickCollaborator(item)}>
                  <span className="avatar" style={{ background: item.avatar_color }}>
                    {initials(item.name)}
                  </span>
                  <span>
                    <strong>{item.name}</strong>
                    <small>共同项目 {item.shared_projects} 个</small>
                  </span>
                  <span className="collaborator-pick">选择</span>
                </button>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
