import { useEffect, useLayoutEffect, useRef, useState } from "react";
import {
  ArrowRight,
  ChevronLeft,
  ImagePlus,
  LoaderCircle,
  LogOut,
  Menu,
  MessageSquare,
  MoreHorizontal,
  Pencil,
  Pin,
  PinOff,
  Plus,
  RefreshCw,
  Settings2,
  Sparkles,
  Trash2,
  X,
} from "lucide-react";
import { ApiError, request, type User } from "../api";
import AccountPanel from "./AccountPanel";
import Composer from "./Composer";
import MessageList from "./MessageList";
import { effectiveGenerationMode } from "./generationMode";
import type {
  Conversation,
  ConversationPage,
  Draft,
  Job,
  Message,
  MessagePage,
  GenerationCapabilities,
} from "./types";

function freshDraft(): Draft {
  return {
    text: "",
    files: [],
    clientId: crypto.randomUUID(),
    aspectRatio: "1:1",
    resolution: "4K",
  };
}
function mergeMessages(current: Message[], incoming: Message[]) {
  const map = new Map(current.map((message) => [message.id, message]));
  for (const message of incoming) map.set(message.id, message);
  return [...map.values()].sort((a, b) => a.sequence - b.sequence);
}

function upsertConversation(items: Conversation[], value: Conversation) {
  return [value, ...items.filter((item) => item.id !== value.id)].sort(
    (a, b) =>
      Number(Boolean(b.pinned)) - Number(Boolean(a.pinned)) ||
      b.updated_at.localeCompare(a.updated_at) ||
      b.id.localeCompare(a.id),
  );
}

export default function ChatWorkspace({
  user,
  onUser,
  onLogout,
  onExpired,
}: {
  user: User;
  onUser: (user: User) => void;
  onLogout: () => void;
  onExpired: (message: string) => void;
}) {
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [listNext, setListNext] = useState<number | null>(null);
  const [current, setCurrent] = useState<string | null>(null);
  const currentRef = useRef<string | null>(null);
  const viewVersion = useRef(0);
  const interacted = useRef(false);
  const refreshingVersion = useRef<number | null>(null);
  // Only history GETs prove that all intervening sequences have been loaded.
  const syncedSequence = useRef(0);
  const [messages, setMessages] = useState<Message[]>([]);
  const messagesRef = useRef(messages);
  messagesRef.current = messages;
  const [before, setBefore] = useState<number | null>(null);
  const [loading, setLoading] = useState(false);
  const [earlierLoading, setEarlierLoading] = useState(false);
  const [listLoading, setListLoading] = useState(false);
  const [sending, setSending] = useState(false);
  const [capabilities, setCapabilities] =
    useState<GenerationCapabilities | null>(null);
  const sendingRef = useRef(false);
  const [error, setError] = useState("");
  const [section, setSection] = useState<"chat" | "account">("chat");
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<Conversation | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [actionsFor, setActionsFor] = useState<string | null>(null);
  const [renameTarget, setRenameTarget] = useState<Conversation | null>(null);
  const [renameTitle, setRenameTitle] = useState("");
  const [renameError, setRenameError] = useState("");
  const [updating, setUpdating] = useState(false);
  const [selectedSnapshot, setSelectedSnapshot] = useState<Conversation | null>(
    null,
  );
  const [drafts, setDrafts] = useState<Record<string, Draft>>({
    new: freshDraft(),
  });
  const bottom = useRef<HTMLDivElement>(null);
  const scrollArea = useRef<HTMLDivElement>(null);
  const prependScroll = useRef<{
    version: number;
    height: number;
    top: number;
  } | null>(null);
  const draftKey = current || "new";
  const draft = drafts[draftKey] || freshDraft();
  const selected =
    conversations.find((item) => item.id === current) ??
    (selectedSnapshot?.id === current ? selectedSnapshot : null);
  const actionsBusy = sending || updating || listLoading || deleting;

  function handleError(cause: unknown) {
    if (cause instanceof ApiError && cause.status === 401)
      onExpired(cause.message);
    else setError((cause as Error).message);
  }
  function changeDraft(value: Draft) {
    interacted.current = true;
    setDrafts((old) => ({ ...old, [draftKey]: value }));
  }
  async function selectConversation(id: string | null) {
    interacted.current = true;
    setActionsFor(null);
    setSelectedSnapshot(null);
    const version = ++viewVersion.current;
    currentRef.current = id;
    setCurrent(id);
    setMessages([]);
    syncedSequence.current = 0;
    setBefore(null);
    setError("");
    setSection("chat");
    setSidebarOpen(false);
    if (!id) {
      setLoading(false);
      return;
    }
    setLoading(true);
    try {
      const result = await request<MessagePage>(
        `/conversations/${id}/messages`,
      );
      if (viewVersion.current === version) {
        setMessages((old) => mergeMessages(result.messages, old));
        syncedSequence.current = result.messages.at(-1)?.sequence ?? 0;
        setBefore(result.next_before);
      }
    } catch (cause) {
      if (viewVersion.current === version) handleError(cause);
    } finally {
      if (viewVersion.current === version) setLoading(false);
    }
  }
  async function refresh() {
    const id = currentRef.current;
    const version = viewVersion.current;
    if (!id || loading || refreshingVersion.current === version) return;
    refreshingVersion.current = version;
    const snapshot = messagesRef.current;
    try {
      async function readForward(start: number) {
        let after: number | null = start;
        let incoming: Message[] = [];
        while (after !== null) {
          const result: MessagePage = await request<MessagePage>(
            `/conversations/${id}/messages?after=${after}&limit=100`,
          );
          if (viewVersion.current !== version) return [];
          incoming = mergeMessages(incoming, result.messages);
          after = result.next_after ?? null;
        }
        return incoming;
      }
      let incoming = await readForward(syncedSequence.current);
      if (viewVersion.current !== version) return;
      const pendingIds = [
        ...new Set(
          [...snapshot, ...incoming]
            .filter(
              (message) =>
                message.job &&
                !["succeeded", "failed"].includes(message.job.status),
            )
            .map((message) => message.job!.id),
        ),
      ];
      const jobs = await Promise.all(
        pendingIds.map((jobId) => request<Job>(`/generation/jobs/${jobId}`)),
      );
      if (viewVersion.current !== version) return;
      // A successful status read must be followed by a history read: publication
      // may have committed between the first history request and the status read.
      if (jobs.some((job) => job.status === "succeeded")) {
        incoming = mergeMessages(
          incoming,
          await readForward(
            incoming.at(-1)?.sequence ?? syncedSequence.current,
          ),
        );
      }
      const updates = new Map(jobs.map((job) => [job.id, job]));
      if (viewVersion.current === version) {
        syncedSequence.current =
          incoming.at(-1)?.sequence ?? syncedSequence.current;
        setMessages((old) =>
          mergeMessages(old, incoming).map((message) =>
            message.job && updates.has(message.job.id)
              ? { ...message, job: updates.get(message.job.id)! }
              : message,
          ),
        );
        setError("");
      }
    } catch (cause) {
      if (viewVersion.current === version) handleError(cause);
    } finally {
      if (refreshingVersion.current === version)
        refreshingVersion.current = null;
    }
  }
  async function loadList(offset = 0) {
    setListLoading(true);
    try {
      const result = await request<ConversationPage>(
        `/conversations?offset=${offset}&limit=30`,
      );
      setConversations((old) =>
        offset
          ? [
              ...old,
              ...result.items.filter(
                (item) => !old.some((existing) => existing.id === item.id),
              ),
            ]
          : result.items,
      );
      setListNext(result.next_offset);
    } catch (cause) {
      handleError(cause);
    } finally {
      setListLoading(false);
    }
  }
  useEffect(() => {
    let active = true;
    request<GenerationCapabilities>("/generation/capabilities")
      .then((result) => {
        if (active) setCapabilities(result);
      })
      .catch(() => {
        if (active) setError("无法读取模型能力，请刷新页面后重试");
      });
    return () => {
      active = false;
    };
  }, []);
  useEffect(() => {
    let active = true;
    const initialVersion = viewVersion.current;
    setListLoading(true);
    request<ConversationPage>("/conversations?offset=0&limit=30")
      .then((result) => {
        if (!active) return;
        setConversations((old) =>
          interacted.current
            ? [
                ...old,
                ...result.items.filter(
                  (item) => !old.some((existing) => existing.id === item.id),
                ),
              ]
            : result.items,
        );
        setListNext(result.next_offset);
        if (
          result.items.length &&
          !interacted.current &&
          viewVersion.current === initialVersion
        )
          void selectConversation(result.items[0].id);
      })
      .catch((cause) => {
        if (active) handleError(cause);
      })
      .finally(() => {
        if (active) setListLoading(false);
      });
    return () => {
      active = false;
      viewVersion.current++;
    };
  }, []);
  const activeJobs = messages
    .filter(
      (message) =>
        message.job &&
        (["queued", "processing"].includes(message.job.status) ||
          (message.job.status === "succeeded" &&
            message.job.output_message_id &&
            !messages.some(
              (item) => item.id === message.job!.output_message_id,
            ))),
    )
    .map((message) => message.job!.id)
    .join(",");
  useEffect(() => {
    if (!activeJobs || section !== "chat" || loading) return;
    const interval = window.setInterval(() => void refresh(), 2500);
    return () => window.clearInterval(interval);
  }, [activeJobs, current, section, loading]);
  useLayoutEffect(() => {
    const saved = prependScroll.current;
    if (saved && saved.version === viewVersion.current && scrollArea.current) {
      scrollArea.current.scrollTop =
        saved.top + scrollArea.current.scrollHeight - saved.height;
    }
    prependScroll.current = null;
  }, [messages]);
  const lastMessageId = messages.at(-1)?.id;
  useEffect(() => {
    bottom.current?.scrollIntoView?.({ behavior: "smooth", block: "end" });
  }, [lastMessageId, sending]);

  async function loadEarlier() {
    const id = currentRef.current;
    const version = viewVersion.current;
    if (!id || !before || earlierLoading) return;
    setEarlierLoading(true);
    try {
      const result = await request<MessagePage>(
        `/conversations/${id}/messages?before=${before}`,
      );
      if (viewVersion.current === version) {
        if (scrollArea.current)
          prependScroll.current = {
            version,
            height: scrollArea.current.scrollHeight,
            top: scrollArea.current.scrollTop,
          };
        setMessages((old) => mergeMessages(result.messages, old));
        setBefore(result.next_before);
      }
    } catch (cause) {
      if (viewVersion.current === version) handleError(cause);
    } finally {
      setEarlierLoading(false);
    }
  }
  async function submit() {
    if (
      !capabilities ||
      sendingRef.current ||
      updating ||
      (!draft.text.trim() && !draft.files.length)
    )
      return;
    interacted.current = true;
    sendingRef.current = true;
    setSending(true);
    setError("");
    const snapshot = draft;
    const sourceKey = draftKey;
    const version = viewVersion.current;
    let id = currentRef.current;
    try {
      if (!id) {
        const created = await request<Conversation>(
          "/conversations",
          "POST",
          {},
        );
        id = created.id;
        setConversations((old) => upsertConversation(old, created));
        // Move the unsent draft to its new conversation, also on a network error.
        setDrafts((old) => ({
          ...old,
          [created.id]: snapshot,
          new: freshDraft(),
        }));
        if (viewVersion.current === version) {
          currentRef.current = id;
          setCurrent(id);
          setMessages([]);
        }
      }
      const form = new FormData();
      form.append("text", snapshot.text);
      form.append("client_message_id", snapshot.clientId);
      form.append("aspect_ratio", snapshot.aspectRatio);
      form.append("resolution", snapshot.resolution || "4K");
      if (snapshot.baseImage) {
        form.append("base_attachment_id", snapshot.baseImage.id);
      }
      if (effectiveGenerationMode(snapshot, capabilities) === "fast") {
        form.append("generation_mode", "fast");
      }
      snapshot.files.forEach((file) => form.append("files", file));
      const result = await request<{
        conversation: Conversation;
        messages: Message[];
      }>(`/conversations/${id}/messages`, "POST", form);
      setConversations((old) => upsertConversation(old, result.conversation));
      setDrafts((old) => {
        const next = { ...old, [id!]: freshDraft() };
        if (sourceKey !== "new" && sourceKey !== id)
          next[sourceKey] = freshDraft();
        return next;
      });
      if (currentRef.current === id) {
        setMessages((old) => mergeMessages(old, result.messages));
        setError("");
      }
    } catch (cause) {
      if (viewVersion.current === version) handleError(cause);
    } finally {
      sendingRef.current = false;
      setSending(false);
    }
  }
  async function updateConversation(
    item: Conversation,
    changes: { title: string } | { pinned: boolean },
  ) {
    if (actionsBusy) return;
    setUpdating(true);
    setError("");
    setRenameError("");
    try {
      const updated = await request<Conversation>(
        `/conversations/${item.id}`,
        "PATCH",
        changes,
      );
      if (currentRef.current === item.id) setSelectedSnapshot(updated);
      setConversations((old) => upsertConversation(old, updated));
      setActionsFor(null);
      setRenameTarget(null);
      if ("pinned" in changes && listNext !== null) await loadList();
    } catch (cause) {
      if (
        "title" in changes &&
        !(cause instanceof ApiError && cause.status === 401)
      )
        setRenameError((cause as Error).message);
      else handleError(cause);
    } finally {
      setUpdating(false);
    }
  }
  async function removeConversation() {
    if (!deleteTarget) return;
    setDeleting(true);
    setError("");
    try {
      await request(`/conversations/${deleteTarget.id}`, "DELETE");
      setConversations((old) =>
        old.filter((item) => item.id !== deleteTarget.id),
      );
      setDrafts((old) => {
        const next = { ...old };
        delete next[deleteTarget.id];
        return next;
      });
      if (currentRef.current === deleteTarget.id) void selectConversation(null);
      setDeleteTarget(null);
    } catch (cause) {
      handleError(cause);
    } finally {
      setDeleting(false);
    }
  }
  async function logout() {
    try {
      await request("/auth/logout", "POST");
      onLogout();
    } catch (cause) {
      handleError(cause);
    }
  }
  return (
    <div className="creative-app">
      {sidebarOpen && (
        <button
          className="sidebar-shade"
          aria-label="关闭会话列表"
          onClick={() => setSidebarOpen(false)}
        />
      )}
      <aside className={`creative-sidebar ${sidebarOpen ? "is-open" : ""}`}>
        <div className="chat-brand-row">
          <span className="brand brand-light">
            <span className="brand-mark">b</span>BinAgent
            <span className="brand-dot">.</span>
          </span>
          <button
            className="mobile-close"
            aria-label="关闭导航"
            onClick={() => setSidebarOpen(false)}
          >
            <X size={18} />
          </button>
        </div>
        <button
          className="new-chat-button"
          onClick={() => void selectConversation(null)}
        >
          <Plus size={18} />
          新建对话
        </button>
        <div className="chat-history-heading">
          <span>最近的创作</span>
          <button
            aria-label="刷新会话列表"
            onClick={() => void loadList()}
            disabled={listLoading || updating}
          >
            <RefreshCw size={13} />
          </button>
        </div>
        <nav
          className="conversation-nav"
          aria-label="历史会话"
          onKeyDown={(event) => {
            if (event.key === "Escape" && actionsFor) {
              document
                .getElementById(`conversation-actions-${actionsFor}`)
                ?.focus();
              setActionsFor(null);
            }
          }}
        >
          {listLoading && !conversations.length ? (
            <p className="sidebar-empty">正在读取历史…</p>
          ) : !conversations.length ? (
            <p className="sidebar-empty">你的第一段灵感，从这里开始。</p>
          ) : (
            conversations.map((item) => (
              <div className="conversation-entry" key={item.id}>
                <div
                  className={`conversation-item ${item.id === current && section === "chat" ? "is-active" : ""}`}
                >
                  <button
                    className="conversation-select"
                    onClick={() => void selectConversation(item.id)}
                    title={item.title}
                    aria-current={
                      item.id === current && section === "chat"
                        ? true
                        : undefined
                    }
                  >
                    {item.pinned ? (
                      <Pin size={15} aria-hidden="true" />
                    ) : (
                      <MessageSquare size={15} />
                    )}
                    <span>{item.title}</span>
                  </button>
                  <button
                    id={`conversation-actions-${item.id}`}
                    className="conversation-actions-toggle"
                    aria-label={`对话操作 ${item.title}`}
                    aria-expanded={actionsFor === item.id}
                    onClick={() =>
                      setActionsFor((open) =>
                        open === item.id ? null : item.id,
                      )
                    }
                    disabled={actionsBusy}
                  >
                    <MoreHorizontal size={17} />
                  </button>
                </div>
                {actionsFor === item.id && (
                  <div className="conversation-actions">
                    <button
                      type="button"
                      disabled={actionsBusy}
                      onClick={() =>
                        void updateConversation(item, { pinned: !item.pinned })
                      }
                    >
                      {item.pinned ? <PinOff size={13} /> : <Pin size={13} />}
                      {item.pinned ? "取消置顶" : "置顶"}
                    </button>
                    <button
                      type="button"
                      disabled={actionsBusy}
                      onClick={() => {
                        setRenameError("");
                        setRenameTitle(item.title);
                        setRenameTarget(item);
                        setActionsFor(null);
                      }}
                    >
                      <Pencil size={13} />
                      重命名
                    </button>
                    <button
                      type="button"
                      className="conversation-delete-action"
                      disabled={actionsBusy}
                      onClick={() => {
                        setDeleteTarget(item);
                        setActionsFor(null);
                      }}
                    >
                      <Trash2 size={13} />
                      删除
                    </button>
                  </div>
                )}
              </div>
            ))
          )}
          {listNext !== null && (
            <button
              className="history-more"
              disabled={listLoading || updating}
              onClick={() => void loadList(listNext)}
            >
              {listLoading ? "加载中…" : "更多会话"}
            </button>
          )}
        </nav>
        <div className="chat-sidebar-bottom">
          <button
            className={`account-nav ${section === "account" ? "is-active" : ""}`}
            onClick={() => {
              interacted.current = true;
              setSection("account");
              setSidebarOpen(false);
            }}
          >
            <Settings2 size={17} />
            账号设置
          </button>
          <div className="chat-user">
            <span className="avatar">{user.nickname.slice(0, 1)}</span>
            <div>
              <strong>{user.nickname}</strong>
              <small>{user.email}</small>
            </div>
            <button aria-label="退出登录" title="退出登录" onClick={logout}>
              <LogOut size={16} />
            </button>
          </div>
        </div>
      </aside>
      <div className="creative-main">
        <header className="chat-header">
          <div>
            <button
              className="mobile-menu"
              aria-label="打开会话列表"
              onClick={() => setSidebarOpen(true)}
            >
              <Menu size={20} />
            </button>
            {section === "account" ? (
              <button className="back-chat" onClick={() => setSection("chat")}>
                <ChevronLeft size={15} />
                返回对话
              </button>
            ) : (
              <span className="chat-header-title">
                {selected?.title || "新的创作"}
              </span>
            )}
          </div>
          <div className="chat-header-right">
            <span className="service-indicator">
              <span />
              创作空间
            </span>
            {section === "chat" && current && (
              <button
                aria-label="刷新对话"
                title="刷新对话和结果"
                disabled={loading}
                onClick={() => void refresh()}
              >
                <RefreshCw size={16} />
              </button>
            )}
          </div>
        </header>
        {section === "account" ? (
          <AccountPanel user={user} onUser={onUser} onExpired={onExpired} />
        ) : (
          <>
            <div className="chat-scroll" ref={scrollArea}>
              {loading ? (
                <div className="chat-loading" role="status">
                  <LoaderCircle size={22} className="spin" />
                  正在读取这段灵感…
                </div>
              ) : messages.length ? (
                <MessageList
                  messages={messages}
                  hasEarlier={before !== null}
                  loadingEarlier={earlierLoading}
                  onEarlier={() => void loadEarlier()}
                  onEditImage={
                    capabilities?.image_context && !sending && !updating
                      ? (image) => {
                          if (draft.files.length >= 4) {
                            setError("请先移除一张参考图，再选择底图");
                            return;
                          }
                          setError("");
                          changeDraft({
                            ...draft,
                            baseImage: image,
                            clientId: crypto.randomUUID(),
                          });
                          document.getElementById("creation-text")?.focus();
                        }
                      : undefined
                  }
                />
              ) : (
                <section className="chat-welcome">
                  <span className="welcome-spark">
                    <Sparkles size={31} strokeWidth={1.4} />
                  </span>
                  <span className="eyebrow muted">
                    LET YOUR IMAGINATION TAKE SHAPE
                  </span>
                  <h1>
                    你好，{user.nickname}
                    <span>。</span>
                    <br />
                    今天想画点什么？
                  </h1>
                  <p>
                    {!capabilities?.reference_images
                      ? "写下一句话，描述你想看到的画面。"
                      : "写下一句话，或放上一张参考图。"}
                    <br />
                    让每个小小的念头，都有成为作品的可能。
                  </p>
                  <div className="inspiration-cards">
                    {[
                      {
                        icon: <Sparkles size={17} />,
                        title: "从一句话开始",
                        text: "雨后森林中的小木屋，窗边透出温暖的灯光",
                      },
                      {
                        icon: <ImagePlus size={17} />,
                        title: !capabilities?.reference_images
                          ? "试试光影与构图"
                          : "带上一张参考图",
                        text: !capabilities?.reference_images
                          ? "一个安静的午后，窗边的猫，柔和的暖色调和电影构图"
                          : "参考这张图片的色调和构图，画一个安静的午后",
                      },
                      {
                        icon: <MessageSquare size={17} />,
                        title: "慢慢完善你的想法",
                        text: "我想创作一幅治愈的风景画，使用柔和的暖色调",
                      },
                    ].map((item) => (
                      <button
                        key={item.title}
                        onClick={() =>
                          changeDraft({
                            ...draft,
                            text: item.text,
                            clientId: crypto.randomUUID(),
                          })
                        }
                      >
                        {item.icon}
                        <strong>{item.title}</strong>
                        <span>{item.text}</span>
                        <ArrowRight size={14} />
                      </button>
                    ))}
                  </div>
                  <p className="welcome-service-note">
                    {!capabilities?.enabled &&
                      (capabilities?.note || "正在读取模型能力…")}
                  </p>
                </section>
              )}
              {sending && (
                <div className="sending-hint">
                  <LoaderCircle size={15} className="spin" />
                  正在保存创作请求…
                </div>
              )}
              <div ref={bottom} />
            </div>
            <div className="chat-bottom">
              {error && (
                <div role="alert" className="feedback error chat-error">
                  {error}
                  <button
                    aria-label="关闭错误提示"
                    onClick={() => setError("")}
                  >
                    <X size={13} />
                  </button>
                </div>
              )}
              <Composer
                capabilities={capabilities}
                draft={draft}
                busy={sending || loading || updating}
                onChange={changeDraft}
                onSend={() => void submit()}
              />
            </div>
          </>
        )}
        {section === "account" && error && (
          <p className="feedback error" role="alert">
            {error}
          </p>
        )}
      </div>
      {renameTarget && (
        <div className="dialog-shade">
          <form
            className="delete-dialog rename-dialog"
            role="dialog"
            aria-modal="true"
            aria-labelledby="rename-heading"
            onSubmit={(event) => {
              event.preventDefault();
              if (renameTitle.trim())
                void updateConversation(renameTarget, {
                  title: renameTitle.trim(),
                });
            }}
            onKeyDown={(event) => {
              if (event.key === "Escape" && !updating) setRenameTarget(null);
            }}
          >
            <h2 id="rename-heading">重命名对话</h2>
            <label className="sr-only" htmlFor="conversation-title-input">
              对话名称
            </label>
            <input
              id="conversation-title-input"
              autoFocus
              value={renameTitle}
              maxLength={80}
              onChange={(event) => setRenameTitle(event.target.value)}
              disabled={updating}
            />
            {renameError && <p role="alert">{renameError}</p>}
            <div>
              <button
                type="button"
                disabled={updating}
                onClick={() => setRenameTarget(null)}
              >
                取消
              </button>
              <button
                type="submit"
                className="rename-save"
                disabled={actionsBusy || !renameTitle.trim()}
              >
                {updating ? "保存中…" : "保存"}
              </button>
            </div>
          </form>
        </div>
      )}
      {deleteTarget && (
        <div className="dialog-shade">
          <section
            role="dialog"
            aria-modal="true"
            aria-labelledby="delete-title"
            className="delete-dialog"
          >
            <h2 id="delete-title">删除这段对话？</h2>
            <p>“{deleteTarget.title}”中的消息与图片会一同删除，无法恢复。</p>
            <div>
              <button onClick={() => setDeleteTarget(null)} disabled={deleting}>
                保留对话
              </button>
              <button
                className="danger-button"
                onClick={() => void removeConversation()}
                disabled={deleting}
              >
                {deleting ? "删除中…" : "确认删除"}
              </button>
            </div>
          </section>
        </div>
      )}
    </div>
  );
}
