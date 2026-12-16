package com.binagent.chat;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.binagent.chat.ChatEntities.*;
import lombok.Data;
import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;
import org.apache.ibatis.annotations.Select;
import org.apache.ibatis.annotations.Update;

import java.util.List;

public final class ChatMappers {

    private ChatMappers() {}

    @Data
    public static class JobWithPosition {
        private String id;
        private String conversationId;
        private String statusMessageId;
        private String outputMessageId;
        private String status;
        private String originalPrompt;
        private String aspectRatio;
        private String resolution;
        private String generationMode;
        private String enhancedPrompt;
        private String errorMessage;
        private Long updatedAt;
        private Integer queuePosition;
        private Integer jobsAhead;
    }

    @Data
    public static class OutputSnapshotRow {
        private String attachmentId;
        private String originalPrompt;
        private String requirementsJson;
    }

    @Mapper
    public interface ConversationMapper extends BaseMapper<Conversation> {
        @Select("SELECT * FROM conversations WHERE id = #{id} AND user_id = #{userId} FOR UPDATE")
        Conversation lockOwned(@Param("id") String id, @Param("userId") String userId);
    }

    @Mapper
    public interface ChatMessageMapper extends BaseMapper<ChatMessage> {}

    @Mapper
    public interface ChatAttachmentMapper extends BaseMapper<ChatAttachment> {
        @Select("""
                <script>
                SELECT a.id, a.message_id, a.kind, a.position, a.mime_type, a.width, a.height,
                       a.size_bytes, a.object_key, a.preview_object_key, a.watermark_id,
                       a.watermark_verified, a.output_sha256
                FROM chat_attachments a
                WHERE a.message_id IN
                <foreach collection="messageIds" item="id" open="(" separator="," close=")">#{id}</foreach>
                ORDER BY a.position ASC, a.id ASC
                </script>
                """)
        List<ChatAttachment> selectMetadataByMessageIds(@Param("messageIds") List<String> messageIds);

        @Select("""
                SELECT a.* FROM chat_attachments a
                JOIN chat_messages m ON a.message_id = m.id
                JOIN conversations c ON m.conversation_id = c.id
                WHERE a.id = #{attachmentId} AND c.user_id = #{userId}
                """)
        ChatAttachment findOwnedAttachment(@Param("attachmentId") String attachmentId, @Param("userId") String userId);

        @Select("""
                SELECT a.* FROM chat_attachments a
                JOIN chat_messages m ON a.message_id = m.id
                WHERE a.id = #{attachmentId} AND m.conversation_id = #{conversationId}
                  AND m.sequence < #{beforeSeq}
                  AND (#{baseOnly} = FALSE OR a.kind = 'output')
                """)
        ChatAttachment findOwnedInConversation(
                @Param("conversationId") String conversationId,
                @Param("attachmentId") String attachmentId,
                @Param("beforeSeq") int beforeSeq,
                @Param("baseOnly") boolean baseOnly);
    }

    @Mapper
    public interface GenerationJobMapper extends BaseMapper<GenerationJob> {
        // Implemented in mapper/ChatJobMapper.xml with literal 'queued'/'processing' predicates
        // so pgjdbc generic plans always hit the partial indexes.
        List<JobWithPosition> selectByMessageIds(@Param("messageIds") List<String> messageIds);

        JobWithPosition selectOwnedJobWithPosition(@Param("jobId") String jobId, @Param("userId") String userId);

        @Select("""
                SELECT COUNT(*) FROM generation_jobs j
                JOIN conversations c ON j.conversation_id = c.id
                WHERE c.user_id = #{userId} AND j.status IN ('queued', 'processing')
                """)
        int countActiveByUser(@Param("userId") String userId);

        @Select("""
                SELECT a.id AS attachment_id, j.original_prompt, j.requirements::text AS requirements_json
                FROM chat_attachments a
                JOIN chat_messages m ON m.id = a.message_id
                JOIN generation_jobs j ON j.output_message_id = m.id
                WHERE a.kind = 'output' AND m.conversation_id = #{conversationId} AND j.conversation_id = #{conversationId}
                ORDER BY m.sequence DESC, a.position ASC
                LIMIT 6
                """)
        List<OutputSnapshotRow> selectRecentOutputs(@Param("conversationId") String conversationId);

        @Select("""
                SELECT a.id AS attachment_id, j.original_prompt, j.requirements::text AS requirements_json
                FROM chat_attachments a
                JOIN generation_jobs j ON j.output_message_id = a.message_id
                WHERE a.id = #{attachmentId} AND a.kind = 'output' AND j.conversation_id = #{conversationId}
                """)
        OutputSnapshotRow selectOutputSnapshot(@Param("conversationId") String conversationId, @Param("attachmentId") String attachmentId);
    }

    @Mapper
    public interface GenerationJobInputMapper extends BaseMapper<GenerationJobInput> {}

    @Mapper
    public interface OutboxEventMapper extends BaseMapper<OutboxEvent> {
        @Select("SELECT * FROM outbox_events WHERE status = 'PENDING' ORDER BY attempts, created_at, id LIMIT #{limit} FOR UPDATE SKIP LOCKED")
        @org.apache.ibatis.annotations.Results(@org.apache.ibatis.annotations.Result(column="payload", property="payload", javaType=java.util.Map.class, typeHandler=com.baomidou.mybatisplus.extension.handlers.JacksonTypeHandler.class))
        List<OutboxEvent> selectPending(@Param("limit") int limit);

        @Update("UPDATE outbox_events SET status = 'SENT', sent_at = #{sentAt} WHERE id = #{id} AND status = 'PENDING'")
        int markSent(@Param("id") String id, @Param("sentAt") long sentAt);

        @Update("UPDATE outbox_events SET attempts = attempts + 1 WHERE id = #{id}")
        void incrementAttempts(@Param("id") String id);
    }
}
