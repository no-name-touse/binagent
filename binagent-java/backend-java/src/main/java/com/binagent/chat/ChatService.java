package com.binagent.chat;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.binagent.auth.AuthMappers.UserMapper;
import com.binagent.chat.ChatDtos.*;
import com.binagent.chat.ChatEntities.*;
import com.binagent.chat.ChatMappers.*;
import com.binagent.chat.ImageProcessor.ValidatedImage;
import com.binagent.common.ApiException;
import com.binagent.config.BinAgentProperties;
import com.binagent.intent.IntentModels.*;
import com.binagent.storage.AttachmentStorage;
import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import lombok.RequiredArgsConstructor;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.support.TransactionTemplate;

import java.time.Instant;
import java.util.*;

/**
 * Core conversation, idempotency, quota-locked enqueueing, and Transactional Outbox service.
 * External I/O (moderation, DeepSeek intent analysis) is never executed inside DB transactions.
 */
@Service
@RequiredArgsConstructor
public class ChatService {

    private final UserMapper userMapper;
    private final ConversationMapper conversationMapper;
    private final ChatMessageMapper messageMapper;
    private final ChatAttachmentMapper attachmentMapper;
    private final GenerationJobMapper jobMapper;
    private final GenerationJobInputMapper jobInputMapper;
    private final OutboxEventMapper outboxMapper;
    private final ImageProcessor imageProcessor;
    private final AttachmentStorage attachmentStorage;
    private final TransactionTemplate tx;
    private final BinAgentProperties properties;
    private final ObjectMapper objectMapper;

    public Conversation ownedConversation(String conversationId, String userId, boolean lock) {
        Conversation conv = lock
                ? conversationMapper.lockOwned(conversationId, userId)
                : conversationMapper.selectOne(new LambdaQueryWrapper<Conversation>()
                        .eq(Conversation::getId, conversationId)
                        .eq(Conversation::getUserId, userId));
        if (conv == null) {
            throw new ApiException(HttpStatus.NOT_FOUND, "对话不存在");
        }
        return conv;
    }

    public ConversationListView listConversations(String userId, int offset, int limit) {
        List<Conversation> rows = conversationMapper.selectList(
                new LambdaQueryWrapper<Conversation>()
                        .eq(Conversation::getUserId, userId)
                        .orderByDesc(Conversation::getPinned, Conversation::getUpdatedAt, Conversation::getId)
                        .last("OFFSET " + offset + " LIMIT " + (limit + 1)));
        boolean hasMore = rows.size() > limit;
        List<ConversationView> items = rows.stream().limit(limit).map(this::toConversationView).toList();
        return new ConversationListView(items, hasMore ? offset + limit : null);
    }

    public ConversationView createConversation(String userId) {
        long now = Instant.now().getEpochSecond();
        return tx.execute(status -> {
            Conversation c = Conversation.builder()
                    .id(UUID.randomUUID().toString())
                    .userId(userId)
                    .title("新对话")
                    .pinned(false)
                    .titleCustomized(false)
                    .nextSequence(1)
                    .createdAt(now)
                    .updatedAt(now)
                    .build();
            conversationMapper.insert(c);
            return toConversationView(c);
        });
    }

    public ConversationView updateConversation(String conversationId, String userId, ConversationUpdate payload) {
        if (payload.title() == null && payload.pinned() == null) {
            throw new ApiException(HttpStatus.UNPROCESSABLE_ENTITY, "请提供对话名称或置顶状态");
        }
        return tx.execute(status -> {
            Conversation c = ownedConversation(conversationId, userId, true);
            if (payload.title() != null) {
                String t = payload.title().trim();
                if (t.isEmpty() || t.length() > 80 || t.chars().anyMatch(ch -> ch < 32 || (ch >= 127 && ch <= 159))) {
                    throw new ApiException(HttpStatus.UNPROCESSABLE_ENTITY, "请输入 1 到 80 个字符的对话名称");
                }
                c.setTitle(t);
                c.setTitleCustomized(true);
            }
            if (payload.pinned() != null) {
                c.setPinned(payload.pinned());
            }
            conversationMapper.updateById(c);
            return toConversationView(c);
        });
    }

    public void deleteConversation(String conversationId, String userId) {
        tx.executeWithoutResult(status -> {
            ownedConversation(conversationId, userId, true);
            conversationMapper.deleteById(conversationId);
        });
    }

    public MessagePageView getMessages(String conversationId, String userId, Integer before, Integer after, int limit) {
        if (before != null && after != null) {
            throw new ApiException(HttpStatus.UNPROCESSABLE_ENTITY, "不能同时指定 before 和 after");
        }
        ownedConversation(conversationId, userId, false);
        var query = new LambdaQueryWrapper<ChatMessage>().eq(ChatMessage::getConversationId, conversationId);
        if (before != null) query.lt(ChatMessage::getSequence, before);
        if (after != null) query.gt(ChatMessage::getSequence, after);
        if (after != null) query.orderByAsc(ChatMessage::getSequence);
        else query.orderByDesc(ChatMessage::getSequence);
        query.last("LIMIT " + (limit + 1));

        List<ChatMessage> rows = messageMapper.selectList(query);
        boolean hasMore = rows.size() > limit;
        List<ChatMessage> page = new ArrayList<>(rows.subList(0, Math.min(limit, rows.size())));
        if (after == null) Collections.reverse(page);

        Integer nextBefore = (after == null && hasMore && !page.isEmpty()) ? page.get(0).getSequence() : null;
        Integer nextAfter = (after != null && hasMore && !page.isEmpty()) ? page.get(page.size() - 1).getSequence() : null;
        return new MessagePageView(toMessageViews(page), nextBefore, nextAfter);
    }

    public TurnResultView findExistingTurn(String conversationId, String userId, String clientMessageId) {
        Conversation conv = ownedConversation(conversationId, userId, false);
        return existingTurnInTx(conv, clientMessageId);
    }

    public TurnState loadTurnState(String conversationId, String userId, String lockedBaseId) {
        Conversation conv = ownedConversation(conversationId, userId, false);
        if (lockedBaseId != null && attachmentMapper.findOwnedInConversation(
                conv.getId(), lockedBaseId, conv.getNextSequence(), true) == null) {
            throw new ApiException(HttpStatus.NOT_FOUND, "底图或参考图不存在");
        }
        List<ChatMessage> recentRows = messageMapper.selectList(
                new LambdaQueryWrapper<ChatMessage>()
                        .eq(ChatMessage::getConversationId, conv.getId())
                        .orderByDesc(ChatMessage::getSequence)
                        .last("LIMIT 8"));
        Collections.reverse(recentRows);
        List<Map<String, String>> recentMessages = recentRows.stream()
                .map(m -> Map.of("role", m.getRole(), "text", m.getText()))
                .toList();

        ChatMessage lastUser = messageMapper.selectOne(
                new LambdaQueryWrapper<ChatMessage>()
                        .eq(ChatMessage::getConversationId, conv.getId())
                        .eq(ChatMessage::getRole, "user")
                        .orderByDesc(ChatMessage::getSequence)
                        .last("LIMIT 1"));
        PendingClarification pending = buildPending(lastUser);

        List<OutputSnapshotRow> outputRows = new ArrayList<>(jobMapper.selectRecentOutputs(conv.getId()));
        Collections.reverse(outputRows);
        List<OutputSnapshot> outputs = new ArrayList<>(outputRows.stream().map(this::toOutputSnapshot).toList());
        if (lockedBaseId != null && outputs.stream().noneMatch(o -> o.attachmentId().equals(lockedBaseId))) {
            OutputSnapshotRow lockedRow = jobMapper.selectOutputSnapshot(conv.getId(), lockedBaseId);
            if (lockedRow != null) outputs.add(toOutputSnapshot(lockedRow));
        }
        return new TurnState(recentMessages, pending, outputs);
    }

    public TurnCreationResult saveGenerationTurn(
            String conversationId,
            String userId,
            String text,
            List<ValidatedImage> images,
            String clientId,
            String aspectRatio,
            String resolution,
            String generationMode,
            String baseAttachmentId,
            List<Object> referenceOrder,
            String jobPrompt,
            Map<String, Object> analysis,
            List<RequirementItem> requirements,
            List<String> inheritedReferenceIds) {
        long now = Instant.now().getEpochSecond();
        return tx.execute(status -> {
            if (properties.getGeneration().isEnabled()) {
                // Serialize concurrent submissions across conversations for the same account.
                userMapper.lockById(userId);
            }
            Conversation conv = ownedConversation(conversationId, userId, true);
            TurnResultView replay = existingTurnInTx(conv, clientId);
            if (replay != null) {
                return new TurnCreationResult(replay, false);
            }

            boolean active = properties.getGeneration().isEnabled();
            if ("fast".equals(generationMode) && (!active || !properties.getGeneration().isFastModeAvailable())) {
                throw new ApiException(HttpStatus.UNPROCESSABLE_ENTITY, "Fast 模式暂不可用，请选择正常模式");
            }
            String effectivePrompt = (jobPrompt == null || jobPrompt.isEmpty()) ? text : jobPrompt;
            if (active) {
                if (effectivePrompt.isEmpty()) {
                    throw new ApiException(HttpStatus.UNPROCESSABLE_ENTITY, "请描述希望如何创作或修改参考图片");
                }
                int pendingCount = jobMapper.countActiveByUser(userId);
                if (pendingCount >= properties.getGeneration().getMaxPendingPerUser()) {
                    throw new ApiException(HttpStatus.TOO_MANY_REQUESTS, "待生成任务较多，请等待现有任务完成后再发送");
                }
            }

            int seq = conv.getNextSequence();
            ChatMessage userMsg = ChatMessage.builder()
                    .id(UUID.randomUUID().toString())
                    .conversationId(conv.getId())
                    .sequence(seq)
                    .role("user")
                    .text(text)
                    .clientMessageId(clientId)
                    .analysis(analysis)
                    .createdAt(now)
                    .build();
            String statusText = active
                    ? (properties.getGeneration().isPaused()
                        ? "GPU 暂不可用，创作请求已保存并排队，服务恢复后继续生成。"
                        : "创作请求已排队，生成完成后会自动显示。")
                    : "创作请求已保存，等待模型服务接入。你可以继续补充描述或参考图。";
            ChatMessage statusMsg = ChatMessage.builder()
                    .id(UUID.randomUUID().toString())
                    .conversationId(conv.getId())
                    .sequence(seq + 1)
                    .role("system")
                    .text(statusText)
                    .createdAt(now)
                    .build();
            messageMapper.insert(userMsg);
            messageMapper.insert(statusMsg);

            List<ChatAttachment> uploadedRows = attachImages(userMsg.getId(), images, "reference");
            List<RequirementItem> finalReqs = requirements;
            if (finalReqs == null && baseAttachmentId != null) {
                OutputSnapshotRow snap = jobMapper.selectOutputSnapshot(conv.getId(), baseAttachmentId);
                if (snap != null) finalReqs = parseRequirements(snap.getRequirementsJson());
            }

            GenerationJob job = GenerationJob.builder()
                    .id(UUID.randomUUID().toString())
                    .conversationId(conv.getId())
                    .userMessageId(userMsg.getId())
                    .statusMessageId(statusMsg.getId())
                    .status(active ? "queued" : "awaiting_service")
                    .originalPrompt(effectivePrompt)
                    .aspectRatio(aspectRatio)
                    .resolution(resolution)
                    .generationMode(generationMode)
                    .requirements(finalReqs)
                    .createdAt(now)
                    .updatedAt(now)
                    .build();
            jobMapper.insert(job);

            if (active && (baseAttachmentId != null || referenceOrder != null || !uploadedRows.isEmpty() || !inheritedReferenceIds.isEmpty())) {
                saveJobInputs(conv, job.getId(), uploadedRows, baseAttachmentId, referenceOrder, inheritedReferenceIds);
            }

            conv.setNextSequence(seq + 2);
            conv.setUpdatedAt(now);
            if (seq == 1 && !Boolean.TRUE.equals(conv.getTitleCustomized())) {
                String clean = effectivePrompt.replaceAll("\\s+", " ").trim();
                conv.setTitle(clean.isEmpty() ? "参考图创作" : clean.substring(0, Math.min(60, clean.length())));
            }
            conversationMapper.updateById(conv);

            if (active && properties.getRabbitmq().isEnabled()) {
                OutboxEvent outbox = OutboxEvent.builder()
                        .id(UUID.randomUUID().toString())
                        .eventType("generation.job.created")
                        .payload(Map.of("job_id", job.getId(), "conversation_id", conv.getId()))
                        .status("PENDING")
                        .attempts(0)
                        .createdAt(now)
                        .build();
                outboxMapper.insert(outbox);
            }

            TurnResultView view = new TurnResultView(toConversationView(conv), toMessageViews(List.of(userMsg, statusMsg)));
            return new TurnCreationResult(view, true);
        });
    }

    public TurnCreationResult saveAnalysisTurn(
            String conversationId,
            String userId,
            String text,
            List<ValidatedImage> images,
            String clientId,
            String replyText,
            Map<String, Object> analysis,
            List<String> inheritedReferenceIds) {
        long now = Instant.now().getEpochSecond();
        return tx.execute(status -> {
            if (properties.getGeneration().isEnabled()) {
                userMapper.lockById(userId);
            }
            Conversation conv = ownedConversation(conversationId, userId, true);
            TurnResultView replay = existingTurnInTx(conv, clientId);
            if (replay != null) {
                return new TurnCreationResult(replay, false);
            }

            int seq = conv.getNextSequence();
            Map<String, Object> storedAnalysis = new LinkedHashMap<>(analysis);
            ChatMessage userMsg = ChatMessage.builder()
                    .id(UUID.randomUUID().toString())
                    .conversationId(conv.getId())
                    .sequence(seq)
                    .role("user")
                    .text(text)
                    .clientMessageId(clientId)
                    .analysis(storedAnalysis)
                    .createdAt(now)
                    .build();
            ChatMessage assistantMsg = ChatMessage.builder()
                    .id(UUID.randomUUID().toString())
                    .conversationId(conv.getId())
                    .sequence(seq + 1)
                    .role("assistant")
                    .text(replyText)
                    .createdAt(now)
                    .build();
            messageMapper.insert(userMsg);
            messageMapper.insert(assistantMsg);

            List<ChatAttachment> uploadedRows = attachImages(userMsg.getId(), images, "reference");
            if ("needs_clarification".equals(storedAnalysis.get("status"))) {
                List<String> combinedRefs = new ArrayList<>(inheritedReferenceIds);
                uploadedRows.forEach(r -> combinedRefs.add(r.getId()));
                int hasBase = storedAnalysis.get("base_attachment_id") != null ? 1 : 0;
                if (combinedRefs.size() + hasBase > 4) {
                    throw new ApiException(HttpStatus.UNPROCESSABLE_ENTITY, "请按顺序提供每张参考图，含底图最多 4 张");
                }
                storedAnalysis.put("reference_attachment_ids", combinedRefs);
                userMsg.setAnalysis(storedAnalysis);
                messageMapper.updateById(userMsg);
            }

            conv.setNextSequence(seq + 2);
            conv.setUpdatedAt(now);
            if (seq == 1 && !Boolean.TRUE.equals(conv.getTitleCustomized())) {
                String clean = text.replaceAll("\\s+", " ").trim();
                conv.setTitle(clean.isEmpty() ? "参考图创作" : clean.substring(0, Math.min(60, clean.length())));
            }
            conversationMapper.updateById(conv);
            TurnResultView view = new TurnResultView(toConversationView(conv), toMessageViews(List.of(userMsg, assistantMsg)));
            return new TurnCreationResult(view, true);
        });
    }

    public ChatAttachment getOwnedAttachment(String attachmentId, String userId) {
        ChatAttachment att = attachmentMapper.findOwnedAttachment(attachmentId, userId);
        if (att == null) throw new ApiException(HttpStatus.NOT_FOUND, "图片不存在");
        return att;
    }

    public byte[] loadAttachmentBytes(ChatAttachment att, boolean preview) {
        if (preview) {
            byte[] cached = attachmentStorage.load(att.getPreviewObjectKey(), att.getPreviewData());
            if (cached != null) return cached;
            byte[] original = attachmentStorage.load(att.getObjectKey(), att.getData());
            return imageProcessor.makePreview(original);
        }
        return attachmentStorage.load(att.getObjectKey(), att.getData());
    }

    public JobView getJob(String jobId, String userId) {
        JobWithPosition row = jobMapper.selectOwnedJobWithPosition(jobId, userId);
        if (row == null) throw new ApiException(HttpStatus.NOT_FOUND, "任务不存在");
        return toJobView(row);
    }

    private TurnResultView existingTurnInTx(Conversation conv, String clientId) {
        ChatMessage existing = messageMapper.selectOne(new LambdaQueryWrapper<ChatMessage>()
                .eq(ChatMessage::getConversationId, conv.getId())
                .eq(ChatMessage::getClientMessageId, clientId));
        if (existing == null) return null;

        GenerationJob job = jobMapper.selectOne(new LambdaQueryWrapper<GenerationJob>()
                .eq(GenerationJob::getUserMessageId, existing.getId()));
        List<ChatMessage> pair = new ArrayList<>();
        pair.add(existing);
        if (job != null) {
            ChatMessage statusMsg = messageMapper.selectById(job.getStatusMessageId());
            if (statusMsg != null) pair.add(statusMsg);
        } else {
            ChatMessage reply = messageMapper.selectOne(new LambdaQueryWrapper<ChatMessage>()
                    .eq(ChatMessage::getConversationId, conv.getId())
                    .eq(ChatMessage::getSequence, existing.getSequence() + 1));
            if (reply != null) pair.add(reply);
        }
        return new TurnResultView(toConversationView(conv), toMessageViews(pair));
    }

    private List<ChatAttachment> attachImages(String messageId, List<ValidatedImage> images, String kind) {
        List<ChatAttachment> rows = new ArrayList<>(images.size());
        for (int pos = 0; pos < images.size(); pos++) {
            ValidatedImage img = images.get(pos);
            String attId = UUID.randomUUID().toString();
            byte[] previewBytes = imageProcessor.makePreview(img.data());
            var origStored = attachmentStorage.save(attId, "original.png", img.data(), img.mimeType());
            var prevStored = attachmentStorage.save(attId, "preview.jpg", previewBytes, "image/jpeg");

            ChatAttachment att = ChatAttachment.builder()
                    .id(attId)
                    .messageId(messageId)
                    .kind(kind)
                    .position(pos)
                    .mimeType(img.mimeType())
                    .width(img.width())
                    .height(img.height())
                    .sizeBytes(img.data().length)
                    .data(origStored.inlineBytes())
                    .previewData(prevStored.inlineBytes())
                    .objectKey(origStored.objectKey())
                    .previewObjectKey(prevStored.objectKey())
                    .watermarkVerified(false)
                    .build();
            attachmentMapper.insert(att);
            rows.add(att);
        }
        return rows;
    }

    private void saveJobInputs(
            Conversation conv,
            String jobId,
            List<ChatAttachment> uploads,
            String baseId,
            List<Object> explicitOrder,
            List<String> inheritedRefs) {
        List<Object> order = explicitOrder;
        if (order == null) {
            order = new ArrayList<>(inheritedRefs);
            for (int i = 0; i < uploads.size(); i++) order.add(i);
        }
        int total = order.size() + (baseId != null ? 1 : 0);
        if (total > 4) {
            throw new ApiException(HttpStatus.UNPROCESSABLE_ENTITY, "请按顺序提供每张参考图，含底图最多 4 张");
        }
        record InputEntry(ChatAttachment att, String role) {}
        List<InputEntry> entries = new ArrayList<>();
        if (baseId != null) {
            ChatAttachment base = attachmentMapper.findOwnedInConversation(conv.getId(), baseId, conv.getNextSequence(), true);
            if (base == null) throw new ApiException(HttpStatus.NOT_FOUND, "底图或参考图不存在");
            entries.add(new InputEntry(base, "base"));
        }
        for (Object item : order) {
            ChatAttachment ref;
            if (item instanceof Integer idx) {
                if (idx < 0 || idx >= uploads.size()) throw new ApiException(HttpStatus.UNPROCESSABLE_ENTITY, "参考图索引无效");
                ref = uploads.get(idx);
            } else {
                ref = attachmentMapper.findOwnedInConversation(conv.getId(), String.valueOf(item), conv.getNextSequence(), false);
            }
            if (ref == null) throw new ApiException(HttpStatus.NOT_FOUND, "底图或参考图不存在");
            entries.add(new InputEntry(ref, "reference"));
        }
        Set<String> seen = new HashSet<>();
        long totalBytes = 0;
        for (int i = 0; i < entries.size(); i++) {
            ChatAttachment att = entries.get(i).att();
            if (!seen.add(att.getId())) throw new ApiException(HttpStatus.UNPROCESSABLE_ENTITY, "不能重复引用同一张图片");
            totalBytes += att.getSizeBytes();
            jobInputMapper.insert(GenerationJobInput.builder()
                    .jobId(jobId)
                    .position(i)
                    .attachmentId(att.getId())
                    .role(entries.get(i).role())
                    .build());
        }
        if (totalBytes > 96L * 1024 * 1024) {
            throw new ApiException(HttpStatus.UNPROCESSABLE_ENTITY, "参考图片总大小过大");
        }
    }

    private List<MessageView> toMessageViews(List<ChatMessage> messages) {
        if (messages.isEmpty()) return List.of();
        List<String> ids = messages.stream().map(ChatMessage::getId).toList();
        Map<String, List<AttachmentView>> attMap = new HashMap<>();
        for (ChatAttachment a : attachmentMapper.selectMetadataByMessageIds(ids)) {
            attMap.computeIfAbsent(a.getMessageId(), k -> new ArrayList<>()).add(new AttachmentView(
                    a.getId(), a.getKind(), a.getMimeType(), a.getWidth(), a.getHeight(), a.getSizeBytes(),
                    "/api/attachments/" + a.getId(), "/api/attachments/" + a.getId() + "/preview",
                    a.getWatermarkId(), Boolean.TRUE.equals(a.getWatermarkVerified()), a.getOutputSha256()));
        }
        Map<String, JobView> jobMap = new HashMap<>();
        for (JobWithPosition j : jobMapper.selectByMessageIds(ids)) {
            JobView view = toJobView(j);
            jobMap.put(j.getStatusMessageId(), view);
            if (j.getOutputMessageId() != null) jobMap.put(j.getOutputMessageId(), view);
        }
        return messages.stream().map(m -> new MessageView(
                m.getId(),
                m.getSequence(),
                m.getRole(),
                m.getText(),
                m.getAnalysis() == null ? null : (String) m.getAnalysis().get("intent"),
                m.getAnalysis() == null ? null : (String) m.getAnalysis().get("status"),
                Instant.ofEpochSecond(m.getCreatedAt()),
                attMap.getOrDefault(m.getId(), List.of()),
                jobMap.get(m.getId())
        )).toList();
    }

    private ConversationView toConversationView(Conversation c) {
        return new ConversationView(
                c.getId(), c.getTitle(), Boolean.TRUE.equals(c.getPinned()),
                Instant.ofEpochSecond(c.getCreatedAt()), Instant.ofEpochSecond(c.getUpdatedAt()));
    }

    private JobView toJobView(JobWithPosition j) {
        int[] dims = ChatDtos.dimensions(j.getAspectRatio(), j.getResolution());
        return new JobView(
                j.getId(), j.getConversationId(), j.getStatus(), j.getQueuePosition(), j.getJobsAhead(),
                j.getOriginalPrompt(), j.getAspectRatio(), j.getResolution(), j.getGenerationMode(),
                dims[0], dims[1], j.getEnhancedPrompt(), j.getErrorMessage(), j.getOutputMessageId(),
                Instant.ofEpochSecond(j.getUpdatedAt()));
    }

    @SuppressWarnings("unchecked")
    private PendingClarification buildPending(ChatMessage lastUser) {
        if (lastUser == null || lastUser.getAnalysis() == null) return null;
        if (!"needs_clarification".equals(lastUser.getAnalysis().get("status"))) return null;
        Map<String, Object> a = lastUser.getAnalysis();
        List<RequirementItem> draft = objectMapper.convertValue(
                a.getOrDefault("draft_requirements", List.of()), new TypeReference<>() {});
        List<String> refs = (List<String>) a.getOrDefault("reference_attachment_ids", List.of());
        return new PendingClarification(
                lastUser.getId(),
                (String) a.getOrDefault("intent", "create"),
                (String) a.getOrDefault("question", ""),
                (String) a.getOrDefault("prompt", lastUser.getText()),
                (String) a.get("base_attachment_id"),
                draft,
                refs);
    }

    private OutputSnapshot toOutputSnapshot(OutputSnapshotRow row) {
        return new OutputSnapshot(row.getAttachmentId(), row.getOriginalPrompt(), parseRequirements(row.getRequirementsJson()));
    }

    private List<RequirementItem> parseRequirements(String json) {
        if (json == null || json.isBlank()) return List.of();
        try {
            return objectMapper.readValue(json, new TypeReference<>() {});
        } catch (Exception e) {
            return List.of();
        }
    }
}
