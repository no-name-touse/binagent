import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { ArrowUp, ImagePlus, LoaderCircle, X } from "lucide-react";
import type {
  Draft,
  GenerationCapabilities,
  GenerationMode,
  Resolution,
} from "./types";
import RatioPicker from "./RatioPicker";
import { effectiveGenerationMode } from "./generationMode";

function Preview({
  file,
  index,
  onRemove,
}: {
  file: File;
  index: number;
  onRemove: () => void;
}) {
  const [url, setUrl] = useState("");
  useEffect(() => {
    const value = URL.createObjectURL(file);
    setUrl(value);
    return () => URL.revokeObjectURL(value);
  }, [file]);
  return (
    <div className="draft-image">
      <img src={url || undefined} alt={`待发送参考图 ${index + 1}`} />
      <button
        type="button"
        aria-label={`移除参考图 ${index + 1}`}
        onClick={onRemove}
      >
        <X size={13} />
      </button>
      <small>{file.name}</small>
    </div>
  );
}

export default function Composer({
  draft,
  busy,
  onChange,
  onSend,
  capabilities,
}: {
  draft: Draft;
  busy: boolean;
  onChange: (draft: Draft) => void;
  onSend: () => void;
  capabilities: GenerationCapabilities | null;
}) {
  const fileInput = useRef<HTMLInputElement>(null);
  const composing = useRef(false);
  const [error, setError] = useState("");
  const showMode = capabilities?.generation_modes?.includes("fast");
  const canUseFast = showMode;
  const edge = { "1K": 1024, "2K": 2048, "4K": 4096 }[draft.resolution || "4K"];
  const [ratioX, ratioY] = draft.aspectRatio.split(":").map(Number);
  const dimensions = `${Math.floor((edge * ratioX) / Math.max(ratioX, ratioY))} × ${Math.floor((edge * ratioY) / Math.max(ratioX, ratioY))}`;
  const canSend =
    capabilities !== null &&
    (!!draft.text.trim() || (!capabilities.enabled && draft.files.length > 0));
  function choose(files: File[]) {
    setError("");
    if (!capabilities?.reference_images) {
      setError("当前模型仅支持文字生图，暂不支持参考图片");
      return;
    }
    if (
      files.length + draft.files.length + Number(Boolean(draft.baseImage)) >
      4
    ) {
      setError("含底图最多使用 4 张参考图片");
      return;
    }
    if (
      files.some(
        (file) =>
          !["image/png", "image/jpeg", "image/webp"].includes(file.type),
      )
    ) {
      setError("仅支持 PNG、JPEG、WebP 图片");
      return;
    }
    if (files.some((file) => file.size > 8 * 1024 * 1024)) {
      setError("每张图片不能超过 8 MB");
      return;
    }
    onChange({
      ...draft,
      files: [...draft.files, ...files],
      clientId: crypto.randomUUID(),
    });
  }
  function keyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (
      event.key === "Enter" &&
      !event.shiftKey &&
      !event.nativeEvent.isComposing &&
      !composing.current
    ) {
      event.preventDefault();
      if (canSend && !busy) onSend();
    }
  }
  return (
    <div className="composer-area">
      <form
        className={`composer ${busy ? "composer-busy" : ""}`}
        onSubmit={(e) => {
          e.preventDefault();
          if (canSend && !busy) onSend();
        }}
        onDragOver={(e) => e.preventDefault()}
        onDrop={(e) => {
          e.preventDefault();
          if (!busy) choose(Array.from(e.dataTransfer.files));
        }}
      >
        {(draft.baseImage || draft.files.length > 0) && (
          <div className="draft-images">
            {draft.baseImage && (
              <div className="draft-image">
                <img
                  src={draft.baseImage.preview_url || draft.baseImage.url}
                  alt="待编辑底图"
                />
                <button
                  type="button"
                  aria-label="移除底图"
                  disabled={busy}
                  onClick={() =>
                    onChange({
                      ...draft,
                      baseImage: undefined,
                      clientId: crypto.randomUUID(),
                    })
                  }
                >
                  <X size={13} />
                </button>
                <small>底图</small>
              </div>
            )}
            {draft.files.map((file, index) => (
              <Preview
                key={`${file.name}-${index}`}
                file={file}
                index={index}
                onRemove={() =>
                  onChange({
                    ...draft,
                    files: draft.files.filter((_, i) => i !== index),
                    clientId: crypto.randomUUID(),
                  })
                }
              />
            ))}
          </div>
        )}
        <label className="sr-only" htmlFor="creation-text">
          创作描述
        </label>
        <textarea
          id="creation-text"
          rows={3}
          placeholder={
            capabilities?.enabled
              ? "描述你想创作的画面…"
              : "描述你想创作的画面，或上传图片作为参考…"
          }
          value={draft.text}
          maxLength={6000}
          disabled={busy}
          onChange={(e) =>
            onChange({
              ...draft,
              text: e.target.value,
              clientId: crypto.randomUUID(),
            })
          }
          onKeyDown={keyDown}
          onCompositionStart={() => {
            composing.current = true;
          }}
          onCompositionEnd={() => {
            composing.current = false;
          }}
        />
        <div className="composer-toolbar">
          {showMode && (
            <select
              className="resolution-picker"
              aria-label="生图模式"
              value={effectiveGenerationMode(draft, capabilities)}
              disabled={busy || !canUseFast}
              title="选择生图模式"
              onChange={(event) =>
                onChange({
                  ...draft,
                  generationMode: event.target.value as GenerationMode,
                  clientId: crypto.randomUUID(),
                })
              }
            >
              <option value="normal">正常</option>
              <option value="fast">Fast</option>
            </select>
          )}
          <RatioPicker
            value={draft.aspectRatio}
            disabled={busy || !capabilities}
            allowed={capabilities?.aspect_ratios}
            onChange={(aspectRatio) =>
              onChange({
                ...draft,
                aspectRatio,
                clientId: crypto.randomUUID(),
              })
            }
          />
          <select
            className="resolution-picker"
            aria-label="图片分辨率"
            value={draft.resolution || "4K"}
            disabled={busy || !capabilities}
            onChange={(e) =>
              onChange({
                ...draft,
                resolution: e.target.value as Resolution,
                clientId: crypto.randomUUID(),
              })
            }
          >
            {(capabilities?.resolutions || ["4K"]).map((size) => (
              <option key={size} value={size}>
                {size}
              </option>
            ))}
          </select>
          <input
            ref={fileInput}
            className="sr-only"
            id="reference-files"
            aria-label="选择参考图片"
            type="file"
            multiple
            accept="image/png,image/jpeg,image/webp"
            disabled={busy || !capabilities?.reference_images}
            onChange={(e) => {
              choose(Array.from(e.target.files || []));
              e.target.value = "";
            }}
          />
          <button
            className="attach-button"
            aria-label="上传参考图"
            title={
              capabilities?.reference_images
                ? "上传参考图（每张最多 8 MB，最多 4 张）"
                : "当前模型仅支持文字生图"
            }
            type="button"
            disabled={busy || !capabilities?.reference_images}
            onClick={() => fileInput.current?.click()}
          >
            <ImagePlus size={19} />
            <span>参考图</span>
          </button>
          <span className="composer-limit">
            {draft.text.length > 5000
              ? `${draft.text.length}/6000`
              : capabilities?.enabled
                ? dimensions
                : "PNG / JPG / WebP"}
          </span>
          <button
            className="send-message"
            aria-label="发送"
            type="submit"
            disabled={busy || !canSend}
          >
            {busy ? (
              <LoaderCircle className="spin" size={18} />
            ) : (
              <ArrowUp size={20} />
            )}
          </button>
        </div>
      </form>
      {error && (
        <p role="alert" className="feedback error">
          {error}
        </p>
      )}
      <p className="composer-note">
        Enter 发送 · Shift + Enter 换行 <span>创作内容仅对你可见</span>
      </p>
      {capabilities?.enabled && (
        <p className="composer-note">{capabilities.note}</p>
      )}
    </div>
  );
}
