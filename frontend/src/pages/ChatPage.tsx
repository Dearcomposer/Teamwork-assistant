import { FormEvent, useEffect, useRef, useState } from "react";

import { Message, api } from "../api";
import { useApp } from "../context";
import { useProject } from "./ProjectLayout";

const QUICK_PROMPTS = ["现在进度怎么样？", "有哪些风险需要处理？", "接下来应该先做什么？", "如何重新分工？"];

const META_LABELS: Record<string, string> = {
  plan_published: "分工方案",
  plan_rejected: "方案驳回",
  adjustments_applied: "巡检调整",
  adjustments_rejected: "调整驳回",
  rubric_review: "评分检查",
  health_check: "定时巡检",
  chat_reply: "助手回复",
};

export default function ChatPage() {
  const { project } = useProject();
  const { currentUser } = useApp();
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");
  const bottomRef = useRef<HTMLDivElement | null>(null);

  const load = async () => {
    try {
      const list = await api.listMessages(project.id);
      setMessages(list);
    } catch (err) {
      setError((err as Error).message);
    }
  };

  useEffect(() => {
    void load();
    const timer = window.setInterval(load, 6000);
    return () => window.clearInterval(timer);
  }, [project.id]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages.length]);

  const send = async (event: FormEvent) => {
    event.preventDefault();
    const content = input.trim();
    if (!content || sending) return;
    setSending(true);
    setError("");
    setInput("");
    try {
      const created = await api.sendMessage(project.id, content);
      setMessages((prev) => [...prev, ...created.filter((item) => !prev.some((old) => old.id === item.id))]);
    } catch (err) {
      setError((err as Error).message);
      setInput(content);
    } finally {
      setSending(false);
    }
  };

  return (
    <section className="chat-section">
      <div className="chat-panel">
        <div className="chat-head">
          <div>
            <h2>小组聊天</h2>
            <p className="muted small">助手能看到看板、成员分工与巡检发现；请求重排分工请使用「分工确认」页。</p>
          </div>
          <span className="pill">{project.members.length} 名成员</span>
        </div>

        <div className="chat-messages">
          {messages.length === 0 && <div className="chat-empty">还没有消息。问点什么，或点击下方快捷问题。</div>}
          {messages.map((message) => {
            const mine = message.sender_type === "user" && message.sender_id === currentUser?.id;
            const label = META_LABELS[message.meta?.kind] ?? "";
            return (
              <div key={message.id} className={`message-row ${message.sender_type} ${mine ? "mine" : ""}`}>
                <span className={`avatar ${message.sender_type === "agent" ? "agent-avatar" : ""}`}>
                  {message.sender_type === "agent" ? "AI" : (message.sender_name ?? "?").slice(0, 1)}
                </span>
                <div className="message-body">
                  <div className="message-meta">
                    <strong>{message.sender_type === "agent" ? "小组作业助手" : message.sender_name ?? "成员"}</strong>
                    <span>{new Date(message.created_at).toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" })}</span>
                    {label && <span className="message-tag">{label}</span>}
                  </div>
                  <p>{message.content}</p>
                </div>
              </div>
            );
          })}
          {sending && (
            <div className="message-row agent">
              <span className="avatar agent-avatar">AI</span>
              <div className="message-body">
                <div className="typing">
                  <span />
                  <span />
                  <span />
                </div>
              </div>
            </div>
          )}
          <div ref={bottomRef} />
        </div>

        <div className="quick-prompts">
          {QUICK_PROMPTS.map((prompt) => (
            <button key={prompt} className="chip" onClick={() => setInput(prompt)}>
              {prompt}
            </button>
          ))}
        </div>

        {error && <div className="alert error">{error}</div>}

        <form className="chat-input" onSubmit={send}>
          <textarea
            rows={2}
            value={input}
            onChange={(event) => setInput(event.target.value)}
            placeholder="询问进度、风险或下一步动作…（Enter 发送，Shift+Enter 换行）"
            onKeyDown={(event) => {
              if (event.key === "Enter" && !event.shiftKey) {
                event.preventDefault();
                void send(event);
              }
            }}
          />
          <button className="btn primary" type="submit" disabled={sending || !input.trim()}>
            {sending ? "思考中…" : "发送"}
          </button>
        </form>
      </div>
    </section>
  );
}
