import { useState, type FormEvent } from "react";
import { Check, Mail, ShieldCheck, UserRound } from "lucide-react";
import { ApiError, request, type User } from "../api";

export default function AccountPanel({
  user,
  onUser,
  onExpired,
}: {
  user: User;
  onUser: (user: User) => void;
  onExpired: (message: string) => void;
}) {
  const [nickname, setNickname] = useState(user.nickname);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);
  async function save(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setSaved(false);
    try {
      const result = await request<User>("/users/me", "PATCH", {
        nickname: nickname.trim(),
      });
      onUser(result);
      setNickname(result.nickname);
      setSaved(true);
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 401)
        onExpired(cause.message);
      else setError((cause as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <main className="workspace-content account-view">
      <div className="workspace-heading">
        <span className="eyebrow muted">YOUR PERSONAL SPACE</span>
        <h1>
          你好，{user.nickname}
          <span>。</span>
        </h1>
        <p>管理你的个人资料，随时回到创作。</p>
      </div>
      <div className="account-grid">
        <section className="profile-card">
          <div className="section-title">
            <span className="section-icon">
              <UserRound size={19} />
            </span>
            <div>
              <h2>个人资料</h2>
              <p>让这里更像你的空间。</p>
            </div>
          </div>
          <form onSubmit={save}>
            <label htmlFor="nickname">昵称</label>
            <input
              id="nickname"
              value={nickname}
              maxLength={40}
              required
              disabled={busy}
              onChange={(e) => {
                setNickname(e.target.value);
                setSaved(false);
              }}
            />
            <label htmlFor="account-email">登录邮箱</label>
            <div className="input-wrap read-only">
              <Mail size={17} />
              <input id="account-email" readOnly value={user.email} />
              <ShieldCheck size={17} />
            </div>
            {error && (
              <p role="alert" className="feedback error">
                {error}
              </p>
            )}
            {saved && (
              <p role="status" className="feedback success">
                <Check size={15} />
                资料已保存
              </p>
            )}
            <button
              type="submit"
              className="primary-button save-button"
              disabled={busy || !nickname.trim()}
            >
              {busy ? "保存中…" : "保存修改"}
            </button>
          </form>
        </section>
        <section className="account-card">
          <span className="section-icon">
            <ShieldCheck size={20} />
          </span>
          <h2>你的创作，随账号保存</h2>
          <p>
            对话、参考图与后续生成的作品都会保存在你的账号中，只有你能访问。
          </p>
          <dl>
            <div>
              <dt>登录方式</dt>
              <dd>QQ 邮箱 + 密码</dd>
            </div>
            <div>
              <dt>加入时间</dt>
              <dd>{new Date(user.created_at).toLocaleDateString("zh-CN")}</dd>
            </div>
          </dl>
        </section>
      </div>
    </main>
  );
}
