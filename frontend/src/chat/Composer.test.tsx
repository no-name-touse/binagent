import { useState } from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import Composer from "./Composer";
import type { Draft } from "./types";

it("selects output resolution and shows dimensions for the current ratio", () => {
  function Harness() {
    const [draft, setDraft] = useState<Draft>({
      text: "edit the sky",
      files: [],
      clientId: "test",
      aspectRatio: "16:9",
      resolution: "4K",
    });
    return (
      <Composer
        draft={draft}
        onChange={setDraft}
        onSend={vi.fn()}
        busy={false}
        capabilities={{
          enabled: true,
          model: "H3",
          reference_images: true,
          aspect_ratios: ["1:1", "16:9"],
          resolutions: ["1K", "2K", "4K"],
          note: "GPU 暂不可用",
        }}
      />
    );
  }
  render(<Harness />);
  fireEvent.change(screen.getByLabelText("图片分辨率"), {
    target: { value: "1K" },
  });
  expect(screen.getByText("1024 × 576")).toBeInTheDocument();
  expect(screen.getByLabelText("上传参考图")).toBeEnabled();
  expect(screen.getByText("GPU 暂不可用")).toBeInTheDocument();
});
