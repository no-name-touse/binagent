import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import ChatWorkspace from "./ChatWorkspace";
import type { GenerationCapabilities, Message } from "./types";

const user = {
  id: "u",
  email: "123@qq.com",
  nickname: "小画家",
  has_password: true,
  created_at: "2026-11-16T00:00:00Z",
  updated_at: "2026-11-16T00:00:00Z",
  last_login_at: "2026-11-16T00:00:00Z",
};
const conversation = {
  id: "c1",
  title: "森林小屋",
  created_at: user.created_at,
  updated_at: user.updated_at,
};
let turns: unknown[] = [];
let saved = false;
let fail = false;
let uploaded = false;
let h3Active = false;
beforeEach(() => {
  turns = [];
  saved = false;
  fail = false;
  uploaded = false;
  h3Active = false;
  vi.stubGlobal(
    "URL",
    Object.assign(URL, {
      createObjectURL: vi.fn(() => "blob:reference-preview"),
      revokeObjectURL: vi.fn(),
    }),
  );
  vi.stubGlobal(
    "fetch",
    vi.fn(async (path: string, init?: RequestInit) => {
      if (path === "/api/conversations" && init?.method === "POST") {
        saved = true;
        return Response.json(conversation);
      }
      if (path.startsWith("/api/conversations?"))
        return Response.json({
          items: saved ? [conversation] : [],
          next_offset: null,
        });
      if (path.includes("/messages") && init?.method === "POST") {
        if (fail) throw new TypeError("offline");
        const form = init.body as FormData;
        uploaded = form.getAll("files").length > 0;
        turns = [
          {
            id: "m1",
            sequence: 1,
            role: "user",
            text: form.get("text"),
            attachments: [],
            created_at: user.created_at,
            job: null,
          },
          {
            id: "m2",
            sequence: 2,
            role: "system",
            text: "创作请求已保存，等待模型服务接入。",
            attachments: [],
            created_at: user.created_at,
            job: {
              id: "j1",
              status: "awaiting_service",
              aspect_ratio: String(form.get("aspect_ratio") || "1:1"),
              enhanced_prompt: null,
              error_message: null,
            },
          },
        ];
        return Response.json({ conversation, messages: turns });
      }
      if (path.includes("/messages"))
        return Response.json({ messages: turns, next_before: null });
      throw new Error(`unexpected ${path}`);
    }),
  );
});
afterEach(() => vi.unstubAllGlobals());
function message(sequence: number, text: string): Message {
  return {
    id: `m${sequence}`,
    sequence,
    text,
    role: "user",
    attachments: [],
    job: null,
    created_at: user.created_at,
  };
}
function deferredResponse() {
  let resolve!: (value: Response) => void;
  const promise = new Promise<Response>((done) => {
    resolve = done;
  });
  return { promise, resolve };
}
function mount(capabilities?: GenerationCapabilities) {
  const existing = vi.mocked(fetch).getMockImplementation()!;
  vi.mocked(fetch).mockImplementation(async (input, init) => {
    if (String(input) === "/api/generation/capabilities")
      return Response.json(
        capabilities || {
          enabled: h3Active,
          model: h3Active ? "MiniMax-H3-Image" : null,
          reference_images: !h3Active,
          aspect_ratios: h3Active
            ? ["1:1"]
            : ["1:1", "16:9", "9:16", "4:3", "3:4"],
          note: h3Active
            ? "MiniMax H3 · 4096×4096 · 仅支持文字"
            : "对话与参考图已支持保存；生图服务正在接入中。",
        },
      );
    return existing(input, init);
  });
  return render(
    <ChatWorkspace
      user={user}
      onUser={vi.fn()}
      onLogout={vi.fn()}
      onExpired={vi.fn()}
    />,
  );
}

it("pins, renames and unpins a sidebar conversation without opening it", async () => {
  const actor = userEvent.setup();
  const recent = {
    ...conversation,
    id: "c2",
    title: "最新的对话",
    updated_at: "2026-11-17T00:00:00Z",
  };
  let older = { ...conversation, pinned: false };
  const changes: unknown[] = [];
  const original = vi.mocked(fetch).getMockImplementation()!;
  vi.mocked(fetch).mockImplementation(async (input, init) => {
    const path = String(input);
    if (path.startsWith("/api/conversations?"))
      return Response.json({
        items: older.pinned ? [older, recent] : [recent, older],
        next_offset: null,
      });
    if (path === "/api/conversations/c1" && init?.method === "PATCH") {
      const change = JSON.parse(String(init.body));
      changes.push(change);
      older = { ...older, ...change };
      return Response.json(older);
    }
    return original(input, init);
  });
  mount();
  const list = await screen.findByRole("navigation", { name: "历史会话" });
  const order = () =>
    within(list)
      .getAllByRole("button", { name: /^(森林小屋|雪地狐狸|最新的对话)$/ })
      .map((button) => button.textContent);
  await actor.click(
    await within(list).findByRole("button", { name: "对话操作 森林小屋" }),
  );
  await actor.click(within(list).getByRole("button", { name: "置顶" }));
  await waitFor(() => expect(order()).toEqual(["森林小屋", "最新的对话"]));
  expect(
    within(list).getByRole("button", { name: "最新的对话" }),
  ).toHaveAttribute("aria-current", "true");
  await actor.click(
    within(list).getByRole("button", { name: "对话操作 森林小屋" }),
  );
  await actor.click(within(list).getByRole("button", { name: "重命名" }));
  const dialog = screen.getByRole("dialog", { name: "重命名对话" });
  const input = within(dialog).getByRole("textbox", { name: "对话名称" });
  expect(input).toHaveValue("森林小屋");
  await actor.clear(input);
  expect(within(dialog).getByRole("button", { name: "保存" })).toBeDisabled();
  await actor.type(input, " 雪地狐狸 ");
  await actor.click(within(dialog).getByRole("button", { name: "保存" }));
  await actor.click(
    await within(list).findByRole("button", { name: "对话操作 雪地狐狸" }),
  );
  await actor.click(within(list).getByRole("button", { name: "取消置顶" }));
  await waitFor(() => expect(order()).toEqual(["最新的对话", "雪地狐狸"]));
  expect(changes).toEqual([
    { pinned: true },
    { title: "雪地狐狸" },
    { pinned: false },
  ]);
});

it("preserves Fast mode and dimensions when references are uploaded", async () => {
  const actor = userEvent.setup();
  mount({
    enabled: true,
    model: "H3",
    reference_images: true,
    aspect_ratios: ["1:1", "16:9"],
    resolutions: ["1K", "2K", "4K"],
    generation_modes: ["normal", "fast"],
    paused: true,
    note: "GPU 暂不可用",
  });
  await actor.type(await screen.findByLabelText("创作描述"), "把天空改成晚霞");
  await actor.selectOptions(screen.getByLabelText("生图模式"), "fast");
  await actor.click(screen.getByRole("button", { name: /画面比例/ }));
  await actor.click(screen.getByRole("radio", { name: /16:9/ }));
  await actor.selectOptions(screen.getByLabelText("图片分辨率"), "2K");
  expect(screen.getByLabelText("生图模式")).toHaveValue("fast");
  expect(screen.getByText("2048 × 1152")).toBeInTheDocument();
  await actor.upload(
    screen.getByLabelText("选择参考图片"),
    new File(["pixels"], "sky.png", { type: "image/png" }),
  );
  expect(screen.getByLabelText("生图模式")).toBeEnabled();
  expect(screen.getByLabelText("生图模式")).toHaveValue("fast");
  expect(screen.getByLabelText("图片分辨率")).toHaveValue("2K");
  expect(
    screen.getByRole("button", { name: /画面比例.*16:9/ }),
  ).toBeInTheDocument();
  expect(screen.getByText("2048 × 1152")).toBeInTheDocument();
  await actor.click(screen.getByRole("button", { name: "发送" }));
  await screen.findByText("把天空改成晚霞");
  const call = vi
    .mocked(fetch)
    .mock.calls.find(
      ([path, init]) =>
        String(path).includes("/messages") && init?.method === "POST",
    );
  const form = call![1]!.body as FormData;
  expect(form.get("resolution")).toBe("2K");
  expect(form.get("aspect_ratio")).toBe("16:9");
  expect(form.getAll("files")).toHaveLength(1);
  expect(form.get("generation_mode")).toBe("fast");
});

it.each(["fast", "normal"] as const)(
  "preserves explicit normal mode on upload and submits %s with a reference",
  async (selected) => {
    const actor = userEvent.setup();
    mount({
      enabled: true,
      model: "H3",
      reference_images: true,
      aspect_ratios: ["1:1", "16:9"],
      resolutions: ["1K", "2K", "4K"],
      generation_modes: ["normal", "fast"],
      note: "",
    });
    await actor.type(
      await screen.findByLabelText("创作描述"),
      "给狐狸加一条围巾",
    );
    const mode = screen.getByLabelText("生图模式");
    expect(mode).toHaveValue("fast");
    await actor.selectOptions(mode, "normal");
    await actor.click(screen.getByRole("button", { name: /画面比例/ }));
    await actor.click(screen.getByRole("radio", { name: /16:9/ }));
    await actor.selectOptions(screen.getByLabelText("图片分辨率"), "1K");
    await actor.upload(
      screen.getByLabelText("选择参考图片"),
      new File(["pixels"], "fox.png", { type: "image/png" }),
    );
    expect(mode).toHaveValue("normal");
    expect(mode).toBeEnabled();
    if (selected === "fast") await actor.selectOptions(mode, "fast");
    expect(mode).toHaveValue(selected);
    expect(screen.getByLabelText("图片分辨率")).toHaveValue("1K");
    expect(
      screen.getByRole("button", { name: /画面比例.*16:9/ }),
    ).toBeInTheDocument();
    expect(screen.getByText("1024 × 576")).toBeInTheDocument();
    await actor.click(screen.getByRole("button", { name: "发送" }));
    await screen.findByText("给狐狸加一条围巾");
    const request = vi
      .mocked(fetch)
      .mock.calls.find(
        ([path, init]) =>
          String(path).endsWith("/messages") && init?.method === "POST",
      );
    const form = request![1]!.body as FormData;
    expect(form.get("generation_mode")).toBe(
      selected === "fast" ? "fast" : null,
    );
    expect(form.get("resolution")).toBe("1K");
    expect(form.get("aspect_ratio")).toBe("16:9");
    expect(form.getAll("files")).toHaveLength(1);
  },
);

it.each(["fast", "normal"] as const)(
  "defaults to Fast and submits %s for text-only requests",
  async (selected) => {
    const actor = userEvent.setup();
    mount({
      enabled: true,
      model: "H3",
      reference_images: true,
      aspect_ratios: ["1:1"],
      generation_modes: ["normal", "fast"],
      note: "",
    });
    await actor.type(await screen.findByLabelText("创作描述"), "生成一座雪山");
    const mode = screen.getByLabelText("生图模式");
    expect(mode).toHaveValue("fast");
    if (selected === "normal") await actor.selectOptions(mode, "normal");
    await actor.click(screen.getByRole("button", { name: "发送" }));
    await screen.findByText("生成一座雪山");
    const request = vi
      .mocked(fetch)
      .mock.calls.find(
        ([path, init]) =>
          String(path).endsWith("/messages") && init?.method === "POST",
      );
    expect((request?.[1]?.body as FormData).get("generation_mode")).toBe(
      selected === "fast" ? "fast" : null,
    );
  },
);

it("opens the composer immediately and saves a turn with an honest service status", async () => {
  const actor = userEvent.setup();
  mount();
  await actor.type(await screen.findByLabelText("创作描述"), "画一座森林小屋");
  await actor.click(screen.getByRole("button", { name: "发送" }));
  expect(await screen.findByText("画一座森林小屋")).toBeInTheDocument();
  expect(await screen.findByText(/创作请求已保存/)).toBeInTheDocument();
  expect(screen.getByLabelText("创作描述")).toHaveValue("");
});

it("uses model capabilities to prevent unsupported reference and aspect ratio inputs", async () => {
  h3Active = true;
  const actor = userEvent.setup();
  mount();
  expect(await screen.findByText(/MiniMax H3 · 4096×4096/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "上传参考图" })).toBeDisabled();
  await actor.click(screen.getByRole("button", { name: /画面比例/ }));
  expect(screen.getAllByRole("radio")).toHaveLength(1);
  expect(screen.getByRole("radio", { name: /1:1/ })).toBeChecked();
  fireEvent.drop(screen.getByLabelText("创作描述").closest("form")!, {
    dataTransfer: {
      files: [new File(["pixels"], "ref.png", { type: "image/png" })],
    },
  });
  expect(screen.queryByAltText("待发送参考图 1")).not.toBeInTheDocument();
});

it("previews and removes reference images before sending a mixed message", async () => {
  const actor = userEvent.setup();
  mount();
  const input = await screen.findByLabelText("选择参考图片");
  const image = new File(["image"], "cat.png", { type: "image/png" });
  await actor.upload(input, image);
  expect(screen.getByAltText("待发送参考图 1")).toBeInTheDocument();
  await actor.click(screen.getByRole("button", { name: "移除参考图 1" }));
  expect(screen.queryByAltText("待发送参考图 1")).not.toBeInTheDocument();
  await actor.upload(input, image);
  await actor.type(screen.getByLabelText("创作描述"), "参考这张图");
  await actor.click(screen.getByRole("button", { name: "发送" }));
  await screen.findByText("参考这张图");
  expect(uploaded).toBe(true);
});

it("keeps the draft and allows retry after a failed submission", async () => {
  const actor = userEvent.setup();
  fail = true;
  mount();
  await actor.type(
    await screen.findByLabelText("创作描述"),
    "不要丢失这段描述",
  );
  await actor.click(screen.getByRole("button", { name: "发送" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("网络连接失败");
  expect(screen.getByLabelText("创作描述")).toHaveValue("不要丢失这段描述");
  fail = false;
  await actor.click(screen.getByRole("button", { name: "发送" }));
  await waitFor(() =>
    expect(screen.getByLabelText("创作描述")).toHaveValue(""),
  );
});

it("continues editing a saved output by sending its attachment ID", async () => {
  const actor = userEvent.setup();
  saved = true;
  turns = [
    {
      id: "m3",
      sequence: 3,
      role: "assistant",
      text: "生成完成",
      created_at: user.created_at,
      job: {
        id: "j1",
        status: "succeeded",
        enhanced_prompt: "forest cabin",
        error_message: null,
      },
      attachments: [
        {
          id: "a1",
          kind: "output",
          url: "/api/attachments/a1",
          width: 20,
          height: 20,
          mime_type: "image/png",
          size_bytes: 80,
        },
      ],
    },
  ];
  mount({
    enabled: true,
    model: "H3",
    reference_images: true,
    image_context: true,
    aspect_ratios: ["1:1"],
    note: "",
  });
  expect(await screen.findByAltText("生成结果 1")).toHaveAttribute(
    "src",
    "/api/attachments/a1",
  );
  expect(screen.getByText("生成完成")).toBeInTheDocument();
  await actor.click(screen.getByRole("button", { name: "继续编辑" }));
  expect(screen.getByAltText("待编辑底图")).toHaveAttribute(
    "src",
    "/api/attachments/a1",
  );
  await actor.type(screen.getByLabelText("创作描述"), "把窗帘改成蓝色");
  await actor.click(screen.getByRole("button", { name: "发送" }));
  await screen.findByText("把窗帘改成蓝色");
  const call = vi
    .mocked(fetch)
    .mock.calls.find(
      ([path, init]) =>
        String(path).endsWith("/messages") && init?.method === "POST",
    );
  const form = call?.[1]?.body as FormData;
  expect(form.get("base_attachment_id")).toBe("a1");
  expect(form.getAll("files")).toHaveLength(0);
});

it("does not send while the Chinese input method is composing", async () => {
  mount();
  const input = await screen.findByLabelText("创作描述");
  fireEvent.change(input, { target: { value: "输入中的文字" } });
  fireEvent.compositionStart(input);
  fireEvent.keyDown(input, { key: "Enter", code: "Enter" });
  expect(input).toHaveValue("输入中的文字");
  expect(saved).toBe(false);
  fireEvent.compositionEnd(input);
  fireEvent.keyDown(input, { key: "Enter", code: "Enter" });
  expect(await screen.findByText("输入中的文字")).toBeInTheDocument();
});

it("ignores the previous conversation response after switching", async () => {
  let resolveOld!: (response: Response) => void;
  const oldResponse = new Promise<Response>((resolve) => {
    resolveOld = resolve;
  });
  vi.mocked(fetch).mockImplementation(async (input) => {
    const path = String(input);
    if (path.startsWith("/api/conversations?"))
      return Response.json({
        items: [
          conversation,
          { ...conversation, id: "c2", title: "第二段对话" },
        ],
        next_offset: null,
      });
    if (path.includes("/c1/messages")) return oldResponse;
    if (path.includes("/c2/messages"))
      return Response.json({
        messages: [
          {
            id: "second",
            sequence: 1,
            role: "user",
            text: "第二段的消息",
            attachments: [],
            job: null,
            created_at: user.created_at,
          },
        ],
        next_before: null,
      });
    throw new Error(path);
  });
  const actor = userEvent.setup();
  mount();
  await actor.click(await screen.findByRole("button", { name: "第二段对话" }));
  expect(await screen.findByText("第二段的消息")).toBeInTheDocument();
  await act(async () =>
    resolveOld(
      Response.json({
        messages: [
          {
            id: "old",
            sequence: 1,
            role: "user",
            text: "不该混入的旧消息",
            attachments: [],
            job: null,
            created_at: user.created_at,
          },
        ],
        next_before: null,
      }),
    ),
  );
  expect(screen.queryByText("不该混入的旧消息")).not.toBeInTheDocument();
});

it("keeps a new draft when the initial history list arrives late", async () => {
  let resolveList!: (response: Response) => void;
  const delayed = new Promise<Response>((resolve) => {
    resolveList = resolve;
  });
  vi.mocked(fetch).mockImplementation(async (input) => {
    if (String(input).startsWith("/api/conversations?")) return delayed;
    return Response.json({ messages: [], next_before: null });
  });
  const actor = userEvent.setup();
  mount();
  await actor.type(screen.getByLabelText("创作描述"), "正在写的新灵感");
  await act(async () =>
    resolveList(Response.json({ items: [conversation], next_offset: null })),
  );
  expect(screen.getByLabelText("创作描述")).toHaveValue("正在写的新灵感");
  expect(screen.getByText("新的创作")).toBeInTheDocument();
});

it("shows a saved turn after switching away and back during submission", async () => {
  const post = deferredResponse();
  const history = deferredResponse();
  let reads = 0;
  vi.mocked(fetch).mockImplementation(async (input, init) => {
    const path = String(input);
    if (path.startsWith("/api/conversations?"))
      return Response.json({
        items: [
          conversation,
          { ...conversation, id: "c2", title: "另一段创作" },
        ],
        next_offset: null,
      });
    if (init?.method === "POST") return post.promise;
    if (path.includes("/c1/messages") && ++reads > 1) return history.promise;
    return Response.json({ messages: [], next_before: null });
  });
  const actor = userEvent.setup();
  mount();
  await waitFor(() =>
    expect(screen.getByLabelText("创作描述")).not.toBeDisabled(),
  );
  await screen.findByRole("button", { name: "森林小屋" });
  await actor.type(screen.getByLabelText("创作描述"), "正在保存的灵感");
  await actor.click(screen.getByRole("button", { name: "发送" }));
  await actor.click(screen.getByRole("button", { name: "另一段创作" }));
  await actor.click(screen.getByRole("button", { name: "森林小屋" }));
  await act(async () =>
    post.resolve(
      Response.json({ conversation, messages: [message(1, "正在保存的灵感")] }),
    ),
  );
  await act(async () =>
    history.resolve(Response.json({ messages: [], next_before: null })),
  );
  expect(await screen.findByText("正在保存的灵感")).toBeInTheDocument();
  expect(screen.getByLabelText("创作描述")).toHaveValue("");
});

it("refreshes every new page and updates an old pending status independently", async () => {
  const pending = {
    id: "job-old",
    status: "awaiting_service" as const,
    enhanced_prompt: null,
    error_message: null,
    output_message_id: null,
    aspect_ratio: "1:1" as const,
  };
  const initial: Message[] = [
    { ...message(1, ""), role: "system", job: pending },
    message(80, "原来最近的消息"),
  ];
  vi.mocked(fetch).mockImplementation(async (input) => {
    const path = String(input);
    if (path.startsWith("/api/conversations?"))
      return Response.json({ items: [conversation], next_offset: null });
    if (path === "/api/generation/jobs/job-old")
      return Response.json({
        ...pending,
        status: "failed",
        error_message: "模型暂时不可用",
      });
    if (path.includes("after=80"))
      return Response.json({
        messages: [message(81, "新增第一页")],
        next_after: 81,
        next_before: null,
      });
    if (path.includes("after=81"))
      return Response.json({
        messages: [message(82, "新增第二页")],
        next_after: null,
        next_before: null,
      });
    return Response.json({ messages: initial, next_before: 1 });
  });
  const actor = userEvent.setup();
  mount();
  await screen.findByText("原来最近的消息");
  await actor.click(screen.getByRole("button", { name: "刷新对话" }));
  expect(await screen.findByText("新增第一页")).toBeInTheDocument();
  expect(await screen.findByText("新增第二页")).toBeInTheDocument();
  expect(await screen.findByText("模型暂时不可用")).toBeInTheDocument();
  expect(
    screen.getByRole("button", { name: "加载更早的消息" }),
  ).toBeInTheDocument();
});

it("fetches the output when a job completes between message and status reads", async () => {
  const job = {
    id: "j1",
    status: "processing",
    enhanced_prompt: null,
    error_message: null,
  };
  let reads = 0;
  vi.mocked(fetch).mockImplementation(async (input) => {
    const path = String(input);
    if (path.startsWith("/api/conversations?"))
      return Response.json({ items: [conversation], next_offset: null });
    if (path.includes("/generation/jobs/"))
      return Response.json({ ...job, status: "succeeded" });
    if (path.includes("after="))
      return Response.json({
        messages:
          ++reads > 1
            ? [{ ...message(2, "恰好完成的图片"), role: "assistant" }]
            : [],
        next_after: null,
        next_before: null,
      });
    return Response.json({
      messages: [{ ...message(1, ""), role: "system", job }],
      next_before: null,
    });
  });
  const actor = userEvent.setup();
  mount();
  await screen.findByText("正在创作…");
  await actor.click(screen.getByRole("button", { name: "刷新对话" }));
  expect(await screen.findByText("恰好完成的图片")).toBeInTheDocument();
});

it("fills concurrent history gaps before messages returned by a local send", async () => {
  vi.mocked(fetch).mockImplementation(async (input, init) => {
    const path = String(input);
    if (path.startsWith("/api/conversations?"))
      return Response.json({ items: [conversation], next_offset: null });
    if (init?.method === "POST")
      return Response.json({
        conversation,
        messages: [message(5, "自己发送的消息")],
      });
    if (path.includes("after=2"))
      return Response.json({
        messages: [
          message(3, "另一标签页的消息"),
          message(4, "另一标签页的状态"),
          message(5, "自己发送的消息"),
        ],
        next_after: null,
        next_before: null,
      });
    return Response.json({
      messages: [message(2, "原有消息")],
      next_after: null,
      next_before: null,
    });
  });
  const actor = userEvent.setup();
  mount();
  await screen.findByText("原有消息");
  await actor.type(screen.getByLabelText("创作描述"), "自己发送的消息");
  await actor.click(screen.getByRole("button", { name: "发送" }));
  await screen.findByText("自己发送的消息");
  await actor.click(screen.getByRole("button", { name: "刷新对话" }));
  expect(await screen.findByText("另一标签页的消息")).toBeInTheDocument();
});

it("sends the selected aspect ratio", async () => {
  let ratio: FormDataEntryValue | null = null;
  const original = vi.mocked(fetch).getMockImplementation()!;
  vi.mocked(fetch).mockImplementation(async (input, init) => {
    if (init?.body instanceof FormData) ratio = init.body.get("aspect_ratio");
    return original(input, init);
  });
  const actor = userEvent.setup();
  mount();
  await actor.click(await screen.findByRole("button", { name: /画面比例/ }));
  await actor.click(screen.getByRole("radio", { name: /9:16/ }));
  expect(
    screen.getByRole("button", { name: /画面比例.*9:16/ }),
  ).toBeInTheDocument();
  await actor.type(screen.getByLabelText("创作描述"), "竖屏电影海报");
  await actor.click(screen.getByRole("button", { name: "发送" }));
  await screen.findByText("竖屏电影海报");
  expect(ratio).toBe("9:16");
});
