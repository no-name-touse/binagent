package com.binagent.chat;

import com.fasterxml.jackson.annotation.JsonProperty;

import java.time.Instant;
import java.util.List;
import java.util.Map;

public final class ChatDtos {

    private ChatDtos() {}

    public static final List<String> RATIOS = List.of("1:1", "16:9", "9:16", "4:3", "3:4");
    public static final Map<String, Integer> RESOLUTIONS = Map.of("1K", 1024, "2K", 2048, "4K", 4096);

    public static int[] dimensions(String aspectRatio, String resolution) {
        Integer edge = RESOLUTIONS.get(resolution);
        if (edge == null || !RATIOS.contains(aspectRatio)) {
            throw new IllegalArgumentException("Unsupported image settings");
        }
        String[] parts = aspectRatio.split(":");
        int x = Integer.parseInt(parts[0]);
        int y = Integer.parseInt(parts[1]);
        int max = Math.max(x, y);
        return new int[]{edge * x / max, edge * y / max};
    }

    public record ConversationView(
            String id,
            String title,
            boolean pinned,
            @JsonProperty("created_at") Instant createdAt,
            @JsonProperty("updated_at") Instant updatedAt
    ) {}

    public record ConversationListView(
            List<ConversationView> items,
            @JsonProperty("next_offset") Integer nextOffset
    ) {}

    public record ConversationUpdate(String title, Boolean pinned) {}

    public record AttachmentView(
            String id,
            String kind,
            @JsonProperty("mime_type") String mimeType,
            int width,
            int height,
            @JsonProperty("size_bytes") int sizeBytes,
            String url,
            @JsonProperty("preview_url") String previewUrl,
            @JsonProperty("watermark_id") String watermarkId,
            @JsonProperty("watermark_verified") boolean watermarkVerified,
            @JsonProperty("output_sha256") String outputSha256
    ) {}

    public record JobView(
            String id,
            @JsonProperty("conversation_id") String conversationId,
            String status,
            @JsonProperty("queue_position") Integer queuePosition,
            @JsonProperty("jobs_ahead") Integer jobsAhead,
            @JsonProperty("original_prompt") String originalPrompt,
            @JsonProperty("aspect_ratio") String aspectRatio,
            String resolution,
            @JsonProperty("generation_mode") String generationMode,
            int width,
            int height,
            @JsonProperty("enhanced_prompt") String enhancedPrompt,
            @JsonProperty("error_message") String errorMessage,
            @JsonProperty("output_message_id") String outputMessageId,
            @JsonProperty("updated_at") Instant updatedAt
    ) {}

    public record MessageView(
            String id,
            int sequence,
            String role,
            String text,
            String intent,
            @JsonProperty("intent_status") String intentStatus,
            @JsonProperty("created_at") Instant createdAt,
            List<AttachmentView> attachments,
            JobView job
    ) {}

    public record MessagePageView(
            List<MessageView> messages,
            @JsonProperty("next_before") Integer nextBefore,
            @JsonProperty("next_after") Integer nextAfter
    ) {}

    public record TurnResultView(
            ConversationView conversation,
            List<MessageView> messages
    ) {}

    public record TurnCreationResult(TurnResultView view, boolean created) {}

}
