import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import App from "./App";

const user = {
  id: "user-1",
  email: "123456@qq.com",
  nickname: "小画家",
  has_password: true,
  created_at: "2026-11-16T00:00:00Z",
  updated_at: "2026-11-16T00:00:00Z",
  last_login_at: "2026-11-16T00:00:00Z",
};
let loggedIn = false;
let failSend = false;
let existingEmail = false;
beforeEach(() => {
  loggedIn = false;
  failSend = false;
  existingEmail = false;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (path: string, init?: RequestInit) => {
      if (path.startsWith("/api/conversations"))
        return Response.json({ items: [], next_offset: null });
      if (path.endsWith("/me") && (!init?.method || init.method === "GET"))
        return Response.json(loggedIn ? user : { detail: "请先登录" }, {
          status: loggedIn ? 200 : 401,
        });
      if (path.endsWith("/email-code")) {
        if (failSend) throw new TypeError("network unavailable");
        if (existingEmail)
          return Response.json(
            { detail: "该邮箱已有账号，请使用密码登录" },
            { status: 409 },
          );
        return Response.json({
          message: "验证码已发送",
          retry_after_seconds: 60,
        });
      }
      if (path.endsWith("/password/reset-code")) {
        if (failSend) throw new TypeError("network unavailable");
        return Response.json({
          message: "重置密码验证码已发送",
          retry_after_seconds: 60,
        });
      }
      if (path.endsWith("/password/reset")) {
        loggedIn = false;
        return Response.json({ message: "密码已重置，请使用新密码登录" });
      }
      if (path.endsWith("/login")) {
        loggedIn = true;
        return Response.json({ ...user, has_password: false });
      }
      if (
        path.endsWith("/password-login") ||
        path.endsWith("/password/setup")
      ) {
        loggedIn = true;
        return Response.json(user);
      }
      if (path.endsWith("/logout")) {
        loggedIn = false;
        return Response.json({ message: "已退出" });
      }
      if (init?.method === "PATCH")
        return Response.json({
          ...user,
          nickname: JSON.parse(init.body as string).nickname,
        });
      throw new Error(`Unexpected request ${path}`);
    }),
  );
});
afterEach(() => vi.unstubAllGlobals());

it("logs in with a password without sending mail, updates profile and logs out", async () => {
  const actor = userEvent.setup();
  render(<App />);
  await actor.type(await screen.findByLabelText("QQ 邮箱"), "123456@qq.com");
  expect(screen.queryByLabelText("邮箱验证码")).not.toBeInTheDocument();
  await actor.type(screen.getByLabelText("登录密码"), "Canvas-password-2026");
  await actor.click(screen.getByRole("button", { name: "登录画室" }));
  expect(
    vi
      .mocked(fetch)
      .mock.calls.some(([path]) => String(path).endsWith("/email-code")),
  ).toBe(false);
  expect(
    await screen.findByRole("heading", { name: /小画家/ }),
  ).toBeInTheDocument();
  expect(screen.getByLabelText("创作描述")).toBeInTheDocument();
  await actor.click(screen.getByRole("button", { name: "账号设置" }));
  const nickname = screen.getByLabelText("昵称");
  await actor.clear(nickname);
  await actor.type(nickname, "新的名字");
  await actor.click(screen.getByRole("button", { name: "保存修改" }));
  expect(
    await screen.findByRole("heading", { name: /新的名字/ }),
  ).toBeInTheDocument();
  await actor.click(screen.getByRole("button", { name: "退出登录" }));
  expect(await screen.findByLabelText("QQ 邮箱")).toBeInTheDocument();
});

it("restores identity without displaying a login form", async () => {
  loggedIn = true;
  render(<App />);
  expect(
    await screen.findByRole("heading", { name: /小画家/ }),
  ).toBeInTheDocument();
  expect(screen.queryByLabelText("QQ 邮箱")).not.toBeInTheDocument();
});

it("allows retrying a failed request", async () => {
  const actor = userEvent.setup();
  failSend = true;
  render(<App />);
  await actor.click(
    await screen.findByRole("button", { name: "注册 / 首次设置密码" }),
  );
  await actor.type(await screen.findByLabelText("QQ 邮箱"), "123456@qq.com");
  await actor.click(screen.getByRole("button", { name: "获取验证码" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("网络连接失败");
  failSend = false;
  await actor.click(screen.getByRole("button", { name: "获取验证码" }));
  await waitFor(() =>
    expect(screen.getByRole("button", { name: /秒后重发/ })).toBeDisabled(),
  );
});

it("requires password setup after email registration before opening the composer", async () => {
  const actor = userEvent.setup();
  render(<App />);
  await actor.click(
    await screen.findByRole("button", { name: "注册 / 首次设置密码" }),
  );
  await actor.type(screen.getByLabelText("QQ 邮箱"), "123456@qq.com");
  await actor.click(screen.getByRole("button", { name: "获取验证码" }));
  await actor.type(screen.getByLabelText("邮箱验证码"), "123456");
  await actor.click(screen.getByRole("button", { name: "验证邮箱" }));
  expect(
    await screen.findByRole("heading", { name: "设置你的登录密码" }),
  ).toBeInTheDocument();
  expect(screen.queryByLabelText("创作描述")).not.toBeInTheDocument();
  await actor.type(screen.getByLabelText("登录密码"), "Canvas-password-2026");
  await actor.type(screen.getByLabelText("确认密码"), "Different-password");
  await actor.click(screen.getByRole("button", { name: "保存密码，进入画室" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "两次输入的密码不一致",
  );
  await actor.clear(screen.getByLabelText("确认密码"));
  await actor.type(screen.getByLabelText("确认密码"), "Canvas-password-2026");
  await actor.click(screen.getByRole("button", { name: "保存密码，进入画室" }));
  expect(await screen.findByLabelText("创作描述")).toBeInTheDocument();
});

it("restores the setup screen for existing users who have not set a password", async () => {
  vi.mocked(fetch).mockResolvedValueOnce(
    Response.json({ ...user, has_password: false }),
  );
  render(<App />);
  expect(
    await screen.findByRole("heading", { name: "设置你的登录密码" }),
  ).toBeInTheDocument();
  expect(screen.queryByLabelText("创作描述")).not.toBeInTheDocument();
});

it("returns to login when a profile update finds an expired session", async () => {
  loggedIn = true;
  const actor = userEvent.setup();
  render(<App />);
  await actor.click(await screen.findByRole("button", { name: "账号设置" }));
  await screen.findByLabelText("昵称");
  vi.mocked(fetch).mockResolvedValueOnce(
    Response.json({ detail: "登录已过期，请重新登录" }, { status: 401 }),
  );
  await actor.click(screen.getByRole("button", { name: "保存修改" }));
  expect(await screen.findByLabelText("QQ 邮箱")).toBeInTheDocument();
  expect(screen.getByRole("alert")).toHaveTextContent("登录已过期");
});

it("directs registered emails to password login without claiming mail was sent", async () => {
  existingEmail = true;
  const actor = userEvent.setup();
  render(<App />);
  await actor.click(
    await screen.findByRole("button", { name: "注册 / 首次设置密码" }),
  );
  await actor.type(screen.getByLabelText("QQ 邮箱"), "123456@qq.com");
  await actor.click(screen.getByRole("button", { name: "获取验证码" }));
  expect(await screen.findByLabelText("登录密码")).toBeInTheDocument();
  expect(screen.getByLabelText("QQ 邮箱")).toHaveValue("123456@qq.com");
  expect(screen.getByRole("alert")).toHaveTextContent("已有账号");
  expect(screen.queryByLabelText("邮箱验证码")).not.toBeInTheDocument();
  expect(screen.queryByText(/验证码已发送/)).not.toBeInTheDocument();
});

it("recovers a password with email code and returns to password login", async () => {
  const actor = userEvent.setup();
  render(<App />);
  await actor.type(await screen.findByLabelText("QQ 邮箱"), "123456@qq.com");
  await actor.click(screen.getByRole("button", { name: "忘记密码？" }));
  expect(
    await screen.findByRole("heading", { name: "找回登录密码" }),
  ).toBeInTheDocument();
  expect(screen.getByLabelText("QQ 邮箱")).toHaveValue("123456@qq.com");
  await actor.click(screen.getByRole("button", { name: "获取验证码" }));
  expect(await screen.findByRole("status")).toHaveTextContent("验证码已发送");
  await actor.type(screen.getByLabelText("邮箱验证码"), "123456");
  await actor.type(screen.getByLabelText("新密码"), "New-canvas-password-2026");
  await actor.type(screen.getByLabelText("确认密码"), "Mismatch-password");
  await actor.click(screen.getByRole("button", { name: "重置密码" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "两次输入的密码不一致",
  );
  expect(
    vi
      .mocked(fetch)
      .mock.calls.some(([path]) => String(path).endsWith("/password/reset")),
  ).toBe(false);
  await actor.clear(screen.getByLabelText("确认密码"));
  await actor.type(
    screen.getByLabelText("确认密码"),
    "New-canvas-password-2026",
  );
  await actor.click(screen.getByRole("button", { name: "重置密码" }));
  expect(await screen.findByLabelText("登录密码")).toHaveValue("");
  expect(screen.getByLabelText("QQ 邮箱")).toHaveValue("123456@qq.com");
  expect(screen.getByRole("status")).toHaveTextContent("密码已重置");
  const submission = vi
    .mocked(fetch)
    .mock.calls.find(([path]) => String(path).endsWith("/password/reset"));
  expect(JSON.parse(submission![1]!.body as string)).toEqual({
    email: "123456@qq.com",
    code: "123456",
    password: "New-canvas-password-2026",
  });
  expect(screen.queryByLabelText("创作描述")).not.toBeInTheDocument();
});

it("shows recovery delivery errors and allows retry and back without losing email", async () => {
  failSend = true;
  const actor = userEvent.setup();
  render(<App />);
  await actor.click(await screen.findByRole("button", { name: "忘记密码？" }));
  await actor.type(screen.getByLabelText("QQ 邮箱"), "654321@qq.com");
  await actor.click(screen.getByRole("button", { name: "获取验证码" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("网络连接失败");
  expect(screen.getByRole("button", { name: "获取验证码" })).toBeEnabled();
  expect(screen.queryByRole("status")).not.toBeInTheDocument();
  failSend = false;
  await actor.click(screen.getByRole("button", { name: "获取验证码" }));
  expect(
    await screen.findByRole("button", { name: /秒后重发/ }),
  ).toBeDisabled();
  await actor.click(screen.getByRole("button", { name: "返回密码登录" }));
  expect(await screen.findByLabelText("登录密码")).toBeInTheDocument();
  expect(screen.getByLabelText("QQ 邮箱")).toHaveValue("654321@qq.com");
});
