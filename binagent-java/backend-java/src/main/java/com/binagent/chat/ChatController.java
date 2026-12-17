package com.binagent.chat;

import com.binagent.auth.AuthEntities.User;
import com.binagent.chat.ChatDtos.*;
import static com.binagent.chat.ChatDtos.RATIOS;
import static com.binagent.chat.ChatDtos.RESOLUTIONS;
import com.binagent.chat.ChatEntities.ChatAttachment;
import com.binagent.chat.ImageProcessor.ValidatedImage;
import com.binagent.common.ApiException;
import com.binagent.common.RateLimiterService;
import com.binagent.config.BinAgentProperties;
import com.binagent.intent.DeepSeekIntentClient;
import com.binagent.intent.IntentModels.*;
import com.binagent.intent.RequirementEngine;
import com.binagent.moderation.TextModerator;
import com.binagent.mq.JobSseRegistry;
import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.http.CacheControl;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.multipart.MultipartFile;
import org.springframework.web.servlet.mvc.method.annotation.SseEmitter;

import java.io.IOException;
import java.util.*;

@Slf4j
@RestController
@RequestMapping("/api")
@RequiredArgsConstructor
public class ChatController {

    private final ChatService chatService;
    private final ImageProcessor imageProcessor;
    private final RateLimiterService rateLimiter;
    private final TextModerator textModerator;
    private final DeepSeekIntentClient intentClient;
    private final RequirementEngine requirementEngine;
    private final JobSseRegistry sseRegistry;
    private final BinAgentProperties properties;
    private final ObjectMapper objectMapper;

    @GetMapping("/generation/capabilities")
    public Map<String, Object> capabilities() {
        var g = properties.getGeneration();
        boolean active = g.isEnabled();
        return Map.ofEntries(
                Map.entry("enabled", active),
                Map.entry("model", active ? "MiniMax-H3-Image" : ""),
                Map.entry("reference_images", true),
                Map.entry("image_context", active && (g.isContextEnabled() || g.isIntentAnalysisEnabled())),
                Map.entry("intent_analysis", active && g.isIntentAnalysisEnabled()),
                Map.entry("paused", active && g.isPaused()),
                Map.entry("resolutions", List.of("1K", "2K", "4K")),
                Map.entry("generation_modes", g.isFastModeAvailable() ? List.of("normal", "fast") : List.of("normal")),
                Map.entry("watermark_enabled", active && g.isWatermarkEnabled()),
                Map.entry("aspect_ratios", RATIOS),
                Map.entry("note", active
                        ? (g.isPaused() ? "GPU 暂不可用，请求可保存并排队；恢复后继续生成。" : "MiniMax H3 · 支持文字与参考图 · 1K / 2K / 4K。")
                        : "对话与参考图已支持保存；生图服务正在接入中。")
        );
    }

    @GetMapping("/conversations")
    public ConversationListView listConversations(
            @AuthenticationPrincipal User user,
            @RequestParam(defaultValue = "0") int offset,
            @RequestParam(defaultValue = "30") int limit) {
        return chatService.listConversations(user.getId(), Math.max(0, offset), Math.min(100, Math.max(1, limit)));
    }

    @PostMapping("/conversations")
    @ResponseStatus(HttpStatus.CREATED)
    public ConversationView createConversation(@AuthenticationPrincipal User user) {
        return chatService.createConversation(user.getId());
    }

    @GetMapping("/conversations/{id}")
    public ConversationView getConversation(@PathVariable String id, @AuthenticationPrincipal User user) {
        var c = chatService.ownedConversation(id, user.getId(), false);
        return new ConversationView(c.getId(), c.getTitle(), Boolean.TRUE.equals(c.getPinned()),
                java.time.Instant.ofEpochSecond(c.getCreatedAt()), java.time.Instant.ofEpochSecond(c.getUpdatedAt()));
    }

    @PatchMapping("/conversations/{id}")
    public ConversationView updateConversation(
            @PathVariable String id, @AuthenticationPrincipal User user, @RequestBody ConversationUpdate payload) {
        return chatService.updateConversation(id, user.getId(), payload);
    }

    @DeleteMapping("/conversations/{id}")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    public void deleteConversation(@PathVariable String id, @AuthenticationPrincipal User user) {
        chatService.deleteConversation(id, user.getId());
    }

    @GetMapping("/conversations/{id}/messages")
    public MessagePageView getMessages(
            @PathVariable String id,
            @AuthenticationPrincipal User user,
            @RequestParam(required = false) Integer before,
            @RequestParam(required = false) Integer after,
            @RequestParam(defaultValue = "40") int limit) {
        return chatService.getMessages(id, user.getId(), before, after, Math.min(100, Math.max(1, limit)));
    }

    @PostMapping(value = "/conversations/{id}/messages", consumes = MediaType.MULTIPART_FORM_DATA_VALUE)
    public ResponseEntity<TurnResultView> postMessage(
            @PathVariable String id,
            @AuthenticationPrincipal User user,
            @RequestParam(defaultValue = "") String text,
            @RequestParam(name = "client_message_id") String clientMessageId,
            @RequestParam(name = "aspect_ratio", defaultValue = "1:1") String aspectRatio,
            @RequestParam(defaultValue = "4K") String resolution,
            @RequestParam(name = "generation_mode", defaultValue = "normal") String generationMode,
            @RequestParam(name = "base_attachment_id", required = false) String baseAttachmentId,
            @RequestParam(name = "reference_order", required = false) String referenceOrderJson,
            @RequestPart(name = "files", required = false) List<MultipartFile> files) throws IOException {

        rateLimiter.checkSubmitLimit(user.getId());
        String clientId = normalizeUuid(clientMessageId, "消息标识无效");
        String explicitBase = (baseAttachmentId == null || baseAttachmentId.isBlank())
                ? null : normalizeUuid(baseAttachmentId, "底图或参考图顺序格式无效");
        List<Object> explicitOrder = parseReferenceOrder(referenceOrderJson);

        if (!List.of("normal", "fast").contains(generationMode)) {
            throw new ApiException(HttpStatus.UNPROCESSABLE_ENTITY, "请选择有效的生图模式");
        }
        if (!RESOLUTIONS.containsKey(resolution)) {
            throw new ApiException(HttpStatus.UNPROCESSABLE_ENTITY, "请选择有效图片分辨率");
        }
        if (!RATIOS.contains(aspectRatio)) {
            throw new ApiException(HttpStatus.UNPROCESSABLE_ENTITY, "请选择有效画面比例");
        }
        String cleanText = text == null ? "" : text.trim();
        if (cleanText.length() > 6000) {
            throw new ApiException(HttpStatus.UNPROCESSABLE_ENTITY, "文字不能超过 6000 字");
        }
        List<MultipartFile> uploadList = files == null ? List.of() : files;
        if (uploadList.size() > 4) {
            throw new ApiException(HttpStatus.UNPROCESSABLE_ENTITY, "每次最多上传 4 张图片");
        }
        if (cleanText.isEmpty() && uploadList.isEmpty()) {
            throw new ApiException(HttpStatus.UNPROCESSABLE_ENTITY, "请输入描述或上传参考图片");
        }

        // Idempotent replay before external moderation / LLM calls
        TurnResultView replay = chatService.findExistingTurn(id, user.getId(), clientId);
        if (replay != null) {
            return ResponseEntity.ok(replay);
        }

        List<ValidatedImage> images = new ArrayList<>(uploadList.size());
        for (MultipartFile f : uploadList) {
            images.add(imageProcessor.validateAndNormalize(f.getBytes()));
        }
        if (!cleanText.isEmpty()) {
            textModerator.checkTextOrThrow(cleanText, clientId);
        }

        // External DeepSeek intent routing strictly outside DB transaction
        IntentDecision decision = null;
        List<RequirementItem> mergedRequirements = null;
        String effectiveBase = explicitBase;
        String jobPrompt = cleanText;
        List<String> inheritedRefs = List.of();
        PendingClarification pending = null;

        if (properties.getGeneration().isIntentAnalysisEnabled() && properties.getGeneration().isEnabled()) {
            TurnState state = chatService.loadTurnState(id, user.getId(), explicitBase);
            pending = state.pending();
            if (!cleanText.isEmpty()) {
                try {
                    decision = intentClient.analyze(cleanText, images.size(), explicitBase, pending, state.recentOutputs(), state.recentMessages());
                    var baseline = requirementEngine.resolveBaseline(decision, pending, explicitBase, state.recentOutputs());
                    effectiveBase = baseline.effectiveBaseId();
                    mergedRequirements = requirementEngine.mergeRequirements(baseline.baseline(), decision.updates());
                } catch (RuntimeException ex) {
                    log.warn("Intent analysis unavailable, falling back to direct generation: {}", ex.getMessage());
                    decision = null;
                }
            } else if (!images.isEmpty() && pending != null && pending.prompt() != null && !pending.prompt().isBlank()) {
                decision = new IntentDecision(pending.intent(), "ready",
                        explicitBase != null ? explicitBase : pending.baseAttachmentId(),
                        null, null, List.of(), true);
                mergedRequirements = pending.draftRequirements();
                effectiveBase = decision.targetBaseId();
            }

            if (decision != null && decision.resolvedPending() && pending != null) {
                String prior = pending.prompt() == null ? "" : pending.prompt().trim();
                jobPrompt = (!prior.isEmpty() && !cleanText.isEmpty()) ? (prior + "\n" + cleanText) : (prior.isEmpty() ? cleanText : prior);
                if (explicitOrder == null) {
                    inheritedRefs = pending.referenceAttachmentIds();
                }
            }
        }

        TurnCreationResult created;
        if (decision != null && ("chat".equals(decision.intent()) || "needs_clarification".equals(decision.status()))) {
            Map<String, Object> record = new LinkedHashMap<>();
            record.put("intent", decision.intent());
            record.put("status", decision.status());
            record.put("resolved_pending", decision.resolvedPending());
            if ("needs_clarification".equals(decision.status())) {
                record.put("question", decision.question());
                record.put("prompt", jobPrompt);
                record.put("base_attachment_id", effectiveBase);
                record.put("draft_requirements", mergedRequirements == null ? List.of() : mergedRequirements);
            }
            String replyText = decision.question() != null ? decision.question() : Objects.requireNonNullElse(decision.reply(), "");
            created = chatService.saveAnalysisTurn(id, user.getId(), cleanText, images, clientId, replyText, record, inheritedRefs);
        } else {
            Map<String, Object> analysis = decision == null ? null : Map.of(
                    "intent", decision.intent(),
                    "status", decision.status(),
                    "base_attachment_id", Objects.requireNonNullElse(effectiveBase, ""),
                    "updates", decision.updates(),
                    "resolved_pending", decision.resolvedPending()
            );
            created = chatService.saveGenerationTurn(
                    id, user.getId(), cleanText, images, clientId, aspectRatio, resolution, generationMode,
                    effectiveBase, explicitOrder, jobPrompt, analysis, mergedRequirements, inheritedRefs);
        }

        return ResponseEntity.status(created.created() ? HttpStatus.CREATED : HttpStatus.OK).body(created.view());
    }

    @GetMapping("/attachments/{attachmentId}")
    public ResponseEntity<byte[]> getAttachment(
            @PathVariable String attachmentId,
            @AuthenticationPrincipal User user,
            @RequestHeader(value = HttpHeaders.IF_NONE_MATCH, required = false) String ifNoneMatch) {
        return serveAttachment(attachmentId, user.getId(), false, ifNoneMatch);
    }

    @GetMapping("/attachments/{attachmentId}/preview")
    public ResponseEntity<byte[]> getAttachmentPreview(
            @PathVariable String attachmentId,
            @AuthenticationPrincipal User user,
            @RequestHeader(value = HttpHeaders.IF_NONE_MATCH, required = false) String ifNoneMatch) {
        return serveAttachment(attachmentId, user.getId(), true, ifNoneMatch);
    }

    private ResponseEntity<byte[]> serveAttachment(String attachmentId, String userId, boolean preview, String ifNoneMatch) {
        ChatAttachment att = chatService.getOwnedAttachment(attachmentId, userId);
        String etag = "\"" + att.getId() + "-" + (preview ? "preview-jpeg-v1" : "original-v1") + "\"";
        HttpHeaders headers = new HttpHeaders();
        headers.setCacheControl(CacheControl.noCache().cachePrivate().mustRevalidate());
        headers.setETag(etag);
        headers.setVary(List.of("Cookie"));
        if (ifNoneMatch != null && (ifNoneMatch.contains(etag) || "*".equals(ifNoneMatch.trim()))) {
            return ResponseEntity.status(HttpStatus.NOT_MODIFIED).headers(headers).build();
        }
        byte[] bytes = chatService.loadAttachmentBytes(att, preview);
        headers.setContentType(preview ? MediaType.IMAGE_JPEG : MediaType.parseMediaType(att.getMimeType()));
        headers.set(HttpHeaders.CONTENT_DISPOSITION, "inline; filename=\"" + att.getId() + (preview ? "-preview.jpg\"" : ".png\""));
        return new ResponseEntity<>(bytes, headers, HttpStatus.OK);
    }

    @GetMapping("/generation/jobs/{jobId}")
    public ResponseEntity<JobView> getJob(@PathVariable String jobId, @AuthenticationPrincipal User user) {
        return ResponseEntity.ok()
                .cacheControl(CacheControl.noStore().cachePrivate())
                .body(chatService.getJob(jobId, user.getId()));
    }

    @GetMapping(value = "/generation/jobs/{jobId}/events", produces = MediaType.TEXT_EVENT_STREAM_VALUE)
    public SseEmitter streamJobEvents(@PathVariable String jobId, @AuthenticationPrincipal User user) {
        JobView current = chatService.getJob(jobId, user.getId());
        return sseRegistry.subscribe(jobId, current);
    }

    private static String normalizeUuid(String raw, String errorMessage) {
        try {
            return UUID.fromString(raw).toString();
        } catch (Exception e) {
            throw new ApiException(HttpStatus.UNPROCESSABLE_ENTITY, errorMessage);
        }
    }

    private List<Object> parseReferenceOrder(String raw) {
        if (raw == null || raw.isBlank()) return null;
        try {
            List<Map<String, Object>> items = objectMapper.readValue(raw, new TypeReference<>() {});
            if (items.size() > 4) throw new IllegalArgumentException();
            List<Object> order = new ArrayList<>(items.size());
            for (Map<String, Object> entry : items) {
                if (entry.size() == 1 && entry.get("upload_index") instanceof Integer idx) {
                    order.add(idx);
                } else if (entry.size() == 1 && entry.get("attachment_id") instanceof String attId) {
                    order.add(normalizeUuid(attId, "底图或参考图顺序格式无效"));
                } else {
                    throw new IllegalArgumentException();
                }
            }
            return order;
        } catch (ApiException e) {
            throw e;
        } catch (Exception e) {
            throw new ApiException(HttpStatus.UNPROCESSABLE_ENTITY, "底图或参考图顺序格式无效");
        }
    }
}

