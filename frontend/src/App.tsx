import { useEffect, useRef, useState, type FormEvent } from "react";
import {
  ArrowRight,
  CircleHelp,
  LoaderCircle,
  Mail,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import { ApiError, request, type User } from "./api";
import ChatWorkspace from "./chat/ChatWorkspace";
import "./chat/chat.css";
import PasswordField from "./auth/PasswordField";
import PasswordSetup from "./auth/PasswordSetup";
import PasswordReset from "./auth/PasswordReset";
import "./auth/auth.css";

function Brand({ light = false }: { light?: boolean }) {
  return (
    <span className={`brand ${light ? "brand-light" : ""}`}>
      <span className="brand-mark">b</span>BinAgent
      <span className="brand-dot">.</span>
    </span>
  );
}

function Artwork() {
  return (
    <div className="artwork" aria-hidden="true">
      <div className="art-caption">
        <Sparkles size={15} /> A LITTLE IMAGINATION, ENDLESS POSSIBILITIES
      </div>
      <div className="art-tile art-tile-back">
        <div className="art-orbit" />
      </div>
      <div className="art-tile art-tile-main">
        <span className="art-sun" />
        <span className="art-hill art-hill-one" />
        <span className="art-hill art-hill-two" />
        <span className="art-hill art-hill-three" />
        <span className="art-grain" />
      </div>
      <div className="art-note">
        <span className="tiny-spark">✳</span>
        <span>
          从脑海里，到画面中。<small>MAKE ROOM FOR YOUR IDEAS</small>
        </span>
      </div>
      <div className="art-label">
        YOUR NEXT IDEA STARTS HERE <ArrowRight size={14} />
      </div>
    </div>
  );
}

function Login({
  onLogin,
  initialError = "",
}: {
  onLogin: (user: User) => void;
  initialError?: string;
}) {
  const [email, setEmail] = useState("");
  const [mode, setMode] = useState<"login" | "register" | "reset">("login");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [cooldown, setCooldown] = useState(0);
  const [busy, setBusy] = useState<"send" | "login" | null>(null);
  const [error, setError] = useState(initialError);
  const [notice, setNotice] = useState("");
  const [sentEmail, setSentEmail] = useState("");
  const emailRef = useRef<HTMLInputElement>(null);
  const codeRef = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (!cooldown) return;
    const timeout = window.setTimeout(
      () => setCooldown((value) => Math.max(0, value - 1)),
      1000,
    );
    return () => window.clearTimeout(timeout);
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
      }>("/auth/email-code", "POST", { email });
      setCooldown(result.retry_after_seconds);
      setSentEmail(email.trim().toLowerCase());
      setNotice(result.message);
      codeRef.current?.focus();
    } catch (cause) {
      setError((cause as Error).message);
      if (cause instanceof ApiError && cause.status === 409) {
        setMode("login");
        setCode("");
        setSentEmail("");
        setCooldown(0);
      }
      if (cause instanceof ApiError && cause.retryAfter)
        setCooldown(cause.retryAfter);
    } finally {
      setBusy(null);
    }
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy("login");
    setError("");
    setNotice("");
    try {
      onLogin(
        await request<User>(
          mode === "login" ? "/auth/password-login" : "/auth/login",
          "POST",
          mode === "login" ? { email, password } : { email, code },
        ),
      );
    } catch (cause) {
      setError((cause as Error).message);
    } finally {
      setBusy(null);
    }
  }

  if (mode === "reset")
    return (
      <PasswordReset
        initialEmail={email}
        onBack={(value, message = "") => {
          setEmail(value);
          setMode("login");
          setPassword("");
          setCode("");
          setSentEmail("");
          setCooldown(0);
          setError("");
          setNotice(message);
        }}
      />
    );

  return (
    <div className="login-page">
      <section className="story-pane">
        <Brand />
        <div className="story-body">
          <span className="eyebrow">
            <span /> YOUR PERSONAL CREATIVE SPACE
          </span>
          <h1>
            让灵感，
            <br />
            有迹可循<span>。</span>
          </h1>
          <p>
            每个好画面，都从一个小小的念头开始。
            <br />
            把你的想象留在这里，慢慢变成作品。
          </p>
          <Artwork />
        </div>
        <div className="story-footer">
          <span>为每一个有想象力的人而造</span>
          <span>EST. 2026</span>
        </div>
      </section>
      <main className="login-pane">
        <div className="login-top">
          <span>灵感不必等待，先来坐坐。</span>
          <span className="help-label">
            <CircleHelp size={16} />{" "}
            {mode === "login" ? "密码登录" : "邮箱验证注册"}
          </span>
        </div>
        <div className="login-card">
          <span className="welcome-icon">
            <Mail size={25} strokeWidth={1.6} />
          </span>
          <span className="eyebrow muted">WELCOME TO BINAGENT</span>
          <h2>欢迎来到你的灵感画室</h2>
          <p className="card-intro">
            {mode === "login"
              ? "用邮箱和密码，回到你的创作空间。"
              : "先验证 QQ 邮箱，再设置你的登录密码。"}
          </p>
          <div className="auth-mode-tabs" aria-label="账号入口">
            <button
              type="button"
              aria-pressed={mode === "login"}
              disabled={busy !== null}
              onClick={() => {
                setMode("login");
                setError("");
                setNotice("");
                setCode("");
              }}
            >
              密码登录
            </button>
            <button
              type="button"
              aria-pressed={mode === "register"}
              disabled={busy !== null}
              onClick={() => {
                setMode("register");
                setError("");
                setNotice("");
                setPassword("");
              }}
            >
              注册 / 首次设置密码
            </button>
          </div>
          <form onSubmit={submit}>
            <label htmlFor="email">QQ 邮箱</label>
            <div className="input-wrap">
              <Mail size={18} />
              <input
                ref={emailRef}
                id="email"
                type="email"
                autoComplete="username"
                placeholder="你的邮箱地址@qq.com"
                maxLength={254}
                pattern="[a-zA-Z0-9][a-zA-Z0-9._+\-]{0,63}@[qQ][qQ]\.[cC][oO][mM]"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                disabled={busy !== null}
              />
            </div>
            {mode === "login" ? (
              <PasswordField
                id="login-password"
                label="登录密码"
                value={password}
                onChange={setPassword}
                disabled={busy !== null}
                autoComplete="current-password"
                minLength={1}
              />
            ) : (
              <>
                <label htmlFor="code">邮箱验证码</label>
                <div className="code-row">
                  <input
                    ref={codeRef}
                    id="code"
                    inputMode="numeric"
                    autoComplete="one-time-code"
                    pattern="[0-9]{6}"
                    maxLength={6}
                    placeholder="输入 6 位验证码"
                    required
                    value={code}
                    onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))}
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
                  <p className="field-hint">
                    邮箱已更改，请为新邮箱重新获取验证码。
                  </p>
                )}
              </>
            )}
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
              className="primary-button"
              type="submit"
              disabled={busy !== null}
            >
              {busy === "login" ? (
                <>
                  <LoaderCircle size={18} className="spin" />{" "}
                  {mode === "login" ? "正在登录…" : "正在验证…"}
                </>
              ) : (
                <>
                  {mode === "login" ? "登录画室" : "验证邮箱"}{" "}
                  <ArrowRight size={18} />
                </>
              )}
            </button>
          </form>
          {mode === "login" && (
            <button
              type="button"
              className="auth-switch-link"
              disabled={busy !== null}
              onClick={() => {
                setPassword("");
                setMode("reset");
              }}
            >
              忘记密码？
            </button>
          )}
          <p className="login-note">
            <ShieldCheck size={15} />{" "}
            {mode === "login"
              ? "首次使用？请先验证邮箱并设置密码。"
              : "验证码仅用于首次注册；已设置密码的账号请直接登录。"}
          </p>
          <div className="card-rule" />
          <div className="privacy-note">
            <span className="privacy-dot" /> 你的邮箱仅用于账号验证与登录
          </div>
        </div>
        <footer className="login-bottom">
          <span>© 2026 BinAgent</span>
          <span>把想象力，交还给你。</span>
        </footer>
      </main>
    </div>
  );
}

export default function App() {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);
  const [initialError, setInitialError] = useState("");
  useEffect(() => {
    let active = true;
    request<User>("/auth/me")
      .then((value) => {
        if (active) setUser(value);
      })
      .catch((cause) => {
        if (active && !(cause instanceof ApiError && cause.status === 401))
          setInitialError((cause as Error).message);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);
  if (loading)
    return (
      <div className="loading-screen" role="status">
        <Brand />
        <LoaderCircle className="spin" size={24} />
        <p>正在打开你的画室…</p>
      </div>
    );
  if (user && !user.has_password)
    return (
      <PasswordSetup
        user={user}
        onUser={setUser}
        onExit={(message = "") => {
          setUser(null);
          setInitialError(message);
        }}
      />
    );
  if (user)
    return (
      <ChatWorkspace
        user={user}
        onUser={setUser}
        onLogout={() => {
          setUser(null);
          setInitialError("");
        }}
        onExpired={(message) => {
          setUser(null);
          setInitialError(message);
        }}
      />
    );
  return (
    <Login
      initialError={initialError}
      onLogin={(value) => {
        setUser(value);
        setInitialError("");
      }}
    />
  );
}
