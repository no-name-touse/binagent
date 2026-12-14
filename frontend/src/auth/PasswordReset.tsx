import { useEffect, useRef, useState, type FormEvent } from "react";
import { LoaderCircle, Mail, ShieldCheck } from "lucide-react";
import { ApiError, request } from "../api";
import PasswordField from "./PasswordField";

export default function PasswordReset({
  initialEmail,
  onBack,
}: {
  initialEmail: string;
  onBack: (email: string, message?: string) => void;
}) {
  const [email, setEmail] = useState(initialEmail);
  const [code, setCode] = useState("");
  const [password, setPassword] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [busy, setBusy] = useState<"send" | "reset" | null>(null);
  const [cooldown, setCooldown] = useState(0);
  const [sentEmail, setSentEmail] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const emailRef = useRef<HTMLInputElement>(null);
  const codeRef = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (!cooldown) return;
    const timer = window.setTimeout(
      () => setCooldown((value) => Math.max(0, value - 1)),
      1000,
    );
    return () => window.clearTimeout(timer);
  }, [cooldown]);

  async function sendCode() {
    if (!emailRef.current?.reportValidity()) return;
    setBusy("send");
    setError("");
    setNotice("");
    try {
      const result = await request<{
        message: string;
        retry_after_seconds: number;
      }>("/auth/password/reset-code", "POST", { email });
      setCooldown(result.retry_after_seconds);
      setSentEmail(email.trim().toLowerCase());
      setNotice(result.message);
      codeRef.current?.focus();
    } catch (cause) {
      setError((cause as Error).message);
      if (cause instanceof ApiError && cause.retryAfter)
        setCooldown(cause.retryAfter);
    } finally {
      setBusy(null);
    }
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    setError("");
    setNotice("");
    if (password !== confirmation) {
      setError("两次输入的密码不一致，请重新确认");
      return;
    }
    setBusy("reset");
    try {
      const result = await request<{ message: string }>(
        "/auth/password/reset",
        "POST",
        { email, code, password },
      );
      onBack(email, result.message);
    } catch (cause) {
      setError((cause as Error).message);
    } finally {
      setBusy(null);
    }
  }

  return (
    <main className="password-setup-page">
      <div className="login-card password-setup-card">
        <span className="welcome-icon">
          <ShieldCheck size={26} />
        </span>
        <span className="eyebrow muted">BACK TO YOUR CREATIVE SPACE</span>
        <h1>找回登录密码</h1>
        <p className="card-intro">
          验证注册邮箱后，设置你的新密码。原有对话和图片都会保留。
        </p>
        <form onSubmit={submit}>
          <label htmlFor="reset-email">QQ 邮箱</label>
          <div className="input-wrap">
            <Mail size={18} />
            <input
              ref={emailRef}
              id="reset-email"
              type="email"
              autoComplete="username"
              placeholder="你的邮箱地址@qq.com"
              maxLength={254}
              pattern="[a-zA-Z0-9][a-zA-Z0-9._+\-]{0,63}@[qQ][qQ]\.[cC][oO][mM]"
              required
              value={email}
              disabled={busy !== null}
              onChange={(event) => {
                setEmail(event.target.value);
                setCode("");
                setNotice("");
              }}
            />
          </div>
          <label htmlFor="reset-code">邮箱验证码</label>
          <div className="code-row">
            <input
              ref={codeRef}
              id="reset-code"
              inputMode="numeric"
              autoComplete="one-time-code"
              pattern="[0-9]{6}"
              maxLength={6}
              placeholder="输入 6 位验证码"
              required
              value={code}
              onChange={(event) =>
                setCode(event.target.value.replace(/\D/g, ""))
              }
              disabled={busy !== null}
            />
            <button
              type="button"
              className="send-code"
              disabled={busy !== null || cooldown > 0}
              onClick={sendCode}
            >
              {busy === "send"
                ? "发送中…"
                : cooldown
                  ? `${cooldown} 秒后重发`
                  : "获取验证码"}
            </button>
          </div>
          {sentEmail && sentEmail !== email.trim().toLowerCase() && (
            <p className="field-hint">邮箱已更改，请为新邮箱重新获取验证码。</p>
          )}
          <PasswordField
            id="reset-password"
            label="新密码"
            value={password}
            onChange={setPassword}
            disabled={busy !== null}
          />
          <PasswordField
            id="reset-confirmation"
            label="确认密码"
            value={confirmation}
            onChange={setConfirmation}
            disabled={busy !== null}
          />
          {error && (
            <p role="alert" className="feedback error">
              {error}
            </p>
          )}
          {notice && (
            <p role="status" className="feedback success">
              {notice}
            </p>
          )}
          <button
            type="submit"
            className="primary-button"
            disabled={busy !== null}
          >
            {busy === "reset" ? (
              <>
                <LoaderCircle size={18} className="spin" /> 正在重置…
              </>
            ) : (
              "重置密码"
            )}
          </button>
        </form>
        <p className="login-note">重置后需要用新密码重新登录。</p>
        <button
          type="button"
          className="auth-switch-link"
          disabled={busy !== null}
          onClick={() => onBack(email)}
        >
          返回密码登录
        </button>
      </div>
    </main>
  );
}
