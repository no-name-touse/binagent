import { render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import MessageList from "./MessageList";

it("keeps previews and downloads available without showing internal processing details", () => {
  render(
    <MessageList
      messages={[
        {
          id: "status",
          sequence: 2,
          role: "system",
          text: "",
          created_at: "2026-11-17T00:00:00Z",
          attachments: [],
          job: {
            id: "job",
            status: "succeeded",
            aspect_ratio: "1:1",
            enhanced_prompt: "Internal expanded caption",
            output_message_id: "reply",
            error_message: null,
          },
        },
        {
          id: "reply",
          sequence: 3,
          role: "assistant",
          text: "图片已生成",
          created_at: "2026-11-17T00:00:00Z",
          job: null,
          attachments: [
            {
              id: "old",
              kind: "output",
              mime_type: "image/png",
              width: 4096,
              height: 4096,
              size_bytes: 10,
              url: "/api/attachments/old",
            },
            {
              id: "new",
              kind: "output",
              mime_type: "image/png",
              width: 4096,
              height: 4096,
              size_bytes: 10,
              url: "/api/attachments/new",
              preview_url: "/api/attachments/new/preview",
              watermark_verified: true,
              watermark_id: "2305843009213693951",
              output_sha256: "a".repeat(64),
            },
          ],
        },
      ]}
      hasEarlier={false}
      loadingEarlier={false}
      onEarlier={vi.fn()}
    />,
  );
  expect(screen.queryByText("隐形水印已验证")).not.toBeInTheDocument();
  expect(
    screen.queryByTitle("水印 ID：2305843009213693951"),
  ).not.toBeInTheDocument();
  expect(screen.queryByText("查看增强后的提示词")).not.toBeInTheDocument();
  expect(
    screen.queryByText("Internal expanded caption"),
  ).not.toBeInTheDocument();
  expect(screen.getAllByRole("link", { name: "下载图片" })).toHaveLength(2);
  expect(screen.getByAltText("生成结果 2")).toHaveAttribute(
    "src",
    "/api/attachments/new/preview",
  );
  expect(screen.getByAltText("生成结果 2").closest("a")).toHaveAttribute(
    "href",
    "/api/attachments/new",
  );
  expect(screen.getByAltText("生成结果 1")).toHaveAttribute(
    "src",
    "/api/attachments/old",
  );
});
