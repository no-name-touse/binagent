import { useState, type FormEvent } from "react";
import { ArrowRight, LoaderCircle, ShieldCheck } from "lucide-react";
import { ApiError, request, type User } from "../api";
import PasswordField from "./PasswordField";

export default function PasswordSetup({
  user,
  onUser,
  onExit,
}: {
  user: User;
  onUser: (user: User) => void;
  onExit: (error?: string) => void;
}) {
  const [password, setPassword] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function submit(event: FormEvent) {
    event.preventDefault();
    setError("");
    if (password !== confirmation) {
      setError("两次输入的密码不一致，请重新确认");
      return;
    }
    setBusy(true);
    try {
      onUser(await request<User>("/auth/password/setup", "POST", { password }));
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 401)
        onExit(cause.message);
      else if (cause instanceof ApiError && cause.status === 409) {
        onExit("密码已在其他页面设置，请使用新密码登录");
      } else setError((cause as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function exit() {
    setBusy(true);
    setError("");
    try {
      await request("/auth/logout", "POST");
      onExit();
    } catch (cause) {
      setError((cause as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <main className="password-setup-page">
      <div className="login-card password-setup-card">
        <span className="welcome-icon">
          <ShieldCheck size={26} />
        </span>
        <span className="eyebrow muted">ONE LAST STEP</span>
        <h1>设置你的登录密码</h1>
        <p className="card-intro">
          邮箱已验证：<strong>{user.email}</strong>
          <br />
          以后用邮箱和密码登录，无需重复收验证码。
        </p>
        <form onSubmit={submit}>
          <PasswordField
            id="setup-password"
            label="登录密码"
            value={password}
            onChange={setPassword}
            disabled={busy}
          />
          <PasswordField
            id="confirm-password"
            label="确认密码"
            value={confirmation}
            onChange={setConfirmation}
            disabled={busy}
          />
          {error && (
            <p role="alert" className="feedback error">
              {error}
            </p>
          )}
          <button className="primary-button" disabled={busy} type="submit">
            {busy ? (
              <>
                <LoaderCircle className="spin" size={18} /> 正在保存…
              </>
            ) : (
              <>
                保存密码，进入画室 <ArrowRight size={18} />
              </>
            )}
          </button>
        </form>
        <p className="login-note">
          <ShieldCheck size={15} /> 原有资料、对话和图片都会保留。
        </p>
        <button
          className="auth-switch-link"
          disabled={busy}
          onClick={() => void exit()}
        >
          切换账号
        </button>
      </div>
    </main>
  );
}
