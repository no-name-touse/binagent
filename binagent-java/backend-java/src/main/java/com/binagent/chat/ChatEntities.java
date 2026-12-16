package com.binagent.chat;

import com.baomidou.mybatisplus.annotation.TableField;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;
import com.baomidou.mybatisplus.extension.handlers.JacksonTypeHandler;
import com.binagent.intent.IntentModels.RequirementItem;
import lombok.AllArgsConstructor;
import lombok.Builder;
import lombok.Data;
import lombok.NoArgsConstructor;

import java.util.List;
import java.util.Map;

public final class ChatEntities {

    private ChatEntities() {}

    @Data @Builder @NoArgsConstructor @AllArgsConstructor
    @TableName("conversations")
    public static class Conversation {
        @TableId
        private String id;
        private String userId;
        private String title;
        private Boolean pinned;
        private Boolean titleCustomized;
        private Integer nextSequence;
        private Long createdAt;
        private Long updatedAt;
    }

    @Data @Builder @NoArgsConstructor @AllArgsConstructor
    @TableName(value = "chat_messages", autoResultMap = true)
    public static class ChatMessage {
        @TableId
        private String id;
        private String conversationId;
        private Integer sequence;
        private String role;
        private String text;
        private String clientMessageId;
        @TableField(typeHandler = JacksonTypeHandler.class)
        private Map<String, Object> analysis;
        private Long createdAt;
    }

    @Data @Builder @NoArgsConstructor @AllArgsConstructor
    @TableName("chat_attachments")
    public static class ChatAttachment {
        @TableId
        private String id;
        private String messageId;
        private String kind;
        private Integer position;
        private String mimeType;
        private Integer width;
        private Integer height;
        private Integer sizeBytes;
        private byte[] data;
        private byte[] previewData;
        private String objectKey;
        private String previewObjectKey;
        private String watermarkId;
        private Boolean watermarkVerified;
        private String outputSha256;
    }

    @Data @Builder @NoArgsConstructor @AllArgsConstructor
    @TableName(value = "generation_jobs", autoResultMap = true)
    public static class GenerationJob {
        @TableId
        private String id;
        private String conversationId;
        private String userMessageId;
        private String statusMessageId;
        private String outputMessageId;
        private String status;
        private String originalPrompt;
        private String aspectRatio;
        private String resolution;
        private String generationMode;
        private String enhancedPrompt;
        @TableField(typeHandler = JacksonTypeHandler.class)
        private List<RequirementItem> requirements;
        private String errorMessage;
        private Long createdAt;
        private Long updatedAt;
        private String watermarkId;
    }

    @Data @Builder @NoArgsConstructor @AllArgsConstructor
    @TableName("generation_job_inputs")
    public static class GenerationJobInput {
        private String jobId;
        private Integer position;
        private String attachmentId;
        private String role;
    }

    @Data @Builder @NoArgsConstructor @AllArgsConstructor
    @TableName(value = "outbox_events", autoResultMap = true)
    public static class OutboxEvent {
        @TableId
        private String id;
        private String eventType;
        @TableField(typeHandler = JacksonTypeHandler.class)
        private Map<String, Object> payload;
        private String status;
        private Integer attempts;
        private Long createdAt;
        private Long sentAt;
    }
}
