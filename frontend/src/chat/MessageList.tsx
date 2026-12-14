import {
  CircleAlert,
  Clock3,
  Download,
  LoaderCircle,
  Sparkles,
  UserRound,
} from "lucide-react";
import type { Attachment, Message } from "./types";

export default function MessageList({
  messages,
  hasEarlier,
  loadingEarlier,
  onEarlier,
  onEditImage,
}: {
  messages: Message[];
  hasEarlier: boolean;
  loadingEarlier: boolean;
  onEarlier: () => void;
  onEditImage?: (image: Attachment) => void;
}) {
  return (
    <div className="message-list" aria-label="对话消息">
      {hasEarlier && (
        <button
          className="earlier-button"
          disabled={loadingEarlier}
          onClick={onEarlier}
        >
          {loadingEarlier ? "加载中…" : "加载更早的消息"}
        </button>
      )}
      {messages.map((message) => {
        const job = message.job;
        if (message.role === "system") {
          const pending = job?.status === "awaiting_service";
          const failed = job?.status === "failed";
          const queued = job?.status === "queued";
          const working = job?.status === "processing" || queued;
          return (
            <div
              className={`job-card ${failed ? "job-failed" : ""}`}
              key={message.id}
            >
              {working ? (
                <LoaderCircle size={17} className="spin" />
              ) : failed ? (
                <CircleAlert size={17} />
              ) : (
                <Clock3 size={17} />
              )}
              <div>
                <strong aria-live="polite">
                  {pending
                    ? "等待模型服务接入"
                    : working
                      ? queued
                        ? job.queue_position != null
                          ? `排队中 · 第 ${job.queue_position} 位`
                          : "请求已排队"
                        : "正在创作…"
                      : failed
                        ? "本次生成未完成"
                        : "创作已完成"}
                </strong>
                {job?.aspect_ratio && (
                  <span className="job-ratio">
                    {job.generation_mode === "fast" ? "Fast · " : ""}
                    {job.aspect_ratio}
                    {job.resolution ? ` · ${job.resolution}` : ""}
                  </span>
                )}
                <p>
                  {pending
                    ? message.text
                    : failed
                      ? job?.error_message
                      : queued && job.jobs_ahead != null
                        ? job.jobs_ahead > 0
                          ? `前面还有 ${job.jobs_ahead} 个任务，含正在创作的任务。`
                          : "轮到后会自动开始创作。"
                        : working
                          ? "完成后，图片会出现在这段对话中。"
                          : "生成结果已保存到下方对话。"}
                </p>
              </div>
            </div>
          );
        }
        return (
          <article
            key={message.id}
            className={`chat-message message-${message.role}`}
          >
            <span className="message-avatar">
              {message.role === "user" ? (
                <UserRound size={17} />
              ) : (
                <Sparkles size={17} />
              )}
            </span>
            <div className="message-body">
              <div className="message-byline">
                <strong>{message.role === "user" ? "你" : "BinAgent"}</strong>
                <time dateTime={message.created_at}>
                  {new Date(message.created_at).toLocaleTimeString("zh-CN", {
                    hour: "2-digit",
                    minute: "2-digit",
                  })}
                </time>
              </div>
              {message.text && <p className="message-text">{message.text}</p>}
              {message.attachments.length > 0 && (
                <div
                  className={`message-images ${message.role === "assistant" ? "output-images" : ""}`}
                >
                  {message.attachments.map((image, index) => (
                    <div key={image.id}>
                      <a href={image.url} target="_blank" rel="noreferrer">
                        <img
                          loading="lazy"
                          decoding="async"
                          width={image.width}
                          height={image.height}
                          src={image.preview_url || image.url}
                          alt={`${image.kind === "output" ? "生成结果" : "参考图"} ${index + 1}`}
                        />
                      </a>
                      {image.kind === "output" && (
                        <div className="image-actions">
                          <a
                            className="download-image"
                            href={image.url}
                            download={`binagent-${image.id}.png`}
                          >
                            <Download size={13} />
                            下载图片
                          </a>
                          {onEditImage && (
                            <button
                              type="button"
                              className="edit-image"
                              onClick={() => onEditImage(image)}
                            >
                              继续编辑
                            </button>
                          )}
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>
          </article>
        );
      })}
    </div>
  );
}
