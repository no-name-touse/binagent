package com.binagent.intent;

import com.binagent.config.BinAgentProperties;
import com.binagent.intent.IntentModels.*;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import lombok.extern.slf4j.Slf4j;
import org.springframework.http.MediaType;
import org.springframework.http.client.SimpleClientHttpRequestFactory;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;

import java.time.Duration;
import java.util.*;

@Slf4j
@Component
public class DeepSeekIntentClient {

    private static final Set<String> INTENTS = Set.of("create", "edit", "chat");
    private static final Set<String> STATUSES = Set.of("ready", "needs_clarification");
    private static final Set<String> OPS = Set.of("add", "replace", "remove");
    public static final int MAX_REQUIREMENTS = 30;

    private static final String SYSTEM_PROMPT = """
            You are the request router for an image-generation studio.
            Return only one JSON object with exact keys:
            intent, status, target_base_id, question, reply, updates, resolved_pending.
            1. intent must be one of create, edit, chat.
            2. target_base_id: locked_base_id if provided for edit, or matching attachment_id from recent_outputs, else null.
            3. status: ready or needs_clarification (only for missing literal facts, ambiguous target, or missing source image).
            4. resolved_pending: true ONLY when pending is present and current_message answers/continues it.
            5. updates: array of {"op":"add|replace|remove","id":"existing id or null","key":"short key","text":"requirement or null","evidence":"exact substring from current_message"}.
            """;

    private final BinAgentProperties properties;
    private final ObjectMapper objectMapper;
    private final RestClient restClient;

    public DeepSeekIntentClient(BinAgentProperties properties, ObjectMapper objectMapper) {
        this.properties = properties;
        this.objectMapper = objectMapper;
        SimpleClientHttpRequestFactory rf = new SimpleClientHttpRequestFactory();
        rf.setConnectTimeout(Duration.ofSeconds(5));
        rf.setReadTimeout(Duration.ofSeconds(properties.getDeepseek().getTimeoutSeconds()));
        this.restClient = RestClient.builder()
                .baseUrl("https://api.deepseek.com")
                .requestFactory(rf)
                .build();
    }

    public IntentDecision analyze(
            String message,
            int uploadedImageCount,
            String lockedBaseId,
            PendingClarification pending,
            List<OutputSnapshot> recentOutputs,
            List<Map<String, String>> recentMessages) {
        String apiKey = properties.getDeepseek().getApiKey();
        if (apiKey == null || apiKey.isBlank()) {
            throw new IllegalStateException("deepseek_key_missing");
        }
        Set<String> validBaseIds = new HashSet<>();
        for (OutputSnapshot out : recentOutputs) validBaseIds.add(out.attachmentId());
        if (lockedBaseId != null) validBaseIds.add(lockedBaseId);

        Map<String, Object> pendingView = pending == null ? null : Map.of(
                "intent", pending.intent(),
                "question", pending.question(),
                "prompt", pending.prompt(),
                "base_attachment_id", pending.baseAttachmentId() == null ? "" : pending.baseAttachmentId(),
                "draft_requirements", pending.draftRequirements(),
                "has_reference_images", !pending.referenceAttachmentIds().isEmpty()
        );
        Map<String, Object> state = new LinkedHashMap<>();
        state.put("current_message", message);
        state.put("uploaded_image_count", uploadedImageCount);
        state.put("locked_base_id", lockedBaseId);
        state.put("pending", pendingView);
        state.put("recent_outputs", recentOutputs);
        state.put("recent_messages", recentMessages.size() > 6 ? recentMessages.subList(recentMessages.size() - 6, recentMessages.size()) : recentMessages);

        boolean pendingHasImages = pending != null && (pending.baseAttachmentId() != null || !pending.referenceAttachmentIds().isEmpty());

        Exception last = null;
        for (int attempt = 0; attempt < 3; attempt++) {
            try {
                Map<String, Object> payload = Map.of(
                        "model", properties.getDeepseek().getModel(),
                        "messages", List.of(
                                Map.of("role", "system", "content", SYSTEM_PROMPT),
                                Map.of("role", "user", "content", objectMapper.writeValueAsString(state))),
                        "temperature", 0,
                        "max_tokens", 4096,
                        "response_format", Map.of("type", "json_object")
                );
                String raw = restClient.post()
                        .uri("/chat/completions")
                        .header("Authorization", "Bearer " + apiKey)
                        .contentType(MediaType.APPLICATION_JSON)
                        .body(payload)
                        .retrieve()
                        .body(String.class);
                JsonNode root = objectMapper.readTree(raw);
                JsonNode choice = root.path("choices").get(0);
                if (!"stop".equals(choice.path("finish_reason").asText())) {
                    throw new IllegalArgumentException("incomplete intent response");
                }
                IntentDecision parsed = objectMapper.readValue(choice.path("message").path("content").asText(), IntentDecision.class);
                return validateDecision(parsed, message, lockedBaseId, validBaseIds, pending != null, uploadedImageCount, pendingHasImages);
            } catch (Exception ex) {
                last = ex;
                if (attempt < 2) {
                    try { Thread.sleep(1000L << attempt); } catch (InterruptedException ie) { Thread.currentThread().interrupt(); break; }
                }
            }
        }
        throw new IllegalStateException("intent_analysis_failed", last);
    }

    public IntentDecision validateDecision(
            IntentDecision d,
            String currentText,
            String lockedBaseId,
            Set<String> validBaseIds,
            boolean hasPending,
            int uploadedImageCount,
            boolean pendingHasImages) {
        if (d == null || !INTENTS.contains(d.intent()) || !STATUSES.contains(d.status())) {
            throw new IllegalArgumentException("invalid intent or status");
        }
        if (d.resolvedPending() && !hasPending) {
            throw new IllegalArgumentException("invalid resolved_pending flag");
        }
        String baseId = d.targetBaseId();
        if ("create".equals(d.intent()) || "chat".equals(d.intent())) {
            if (baseId != null) throw new IllegalArgumentException("non-edit intent cannot select base image");
        } else if (lockedBaseId != null) {
            baseId = lockedBaseId;
        } else if (baseId != null && !validBaseIds.contains(baseId)) {
            throw new IllegalArgumentException("target_base_id not in conversation outputs");
        }

        List<RequirementUpdate> updates = d.updates() == null ? List.of() : d.updates();
        if (updates.size() > MAX_REQUIREMENTS) {
            throw new IllegalArgumentException("too many updates");
        }
        List<RequirementUpdate> checked = new ArrayList<>(updates.size());
        for (RequirementUpdate u : updates) {
            if (!OPS.contains(u.op())) throw new IllegalArgumentException("invalid op");
            if ("create".equals(d.intent()) && !d.resolvedPending() && !"add".equals(u.op())) {
                throw new IllegalArgumentException("fresh create can only add requirements");
            }
            if (u.key() == null || u.key().isBlank() || u.key().length() > 64) {
                throw new IllegalArgumentException("invalid requirement key");
            }
            // Grounding guard: evidence must appear verbatim in user's current message.
            if (u.evidence() == null || u.evidence().isBlank() || !currentText.contains(u.evidence())) {
                throw new IllegalArgumentException("requirement evidence is not grounded");
            }
            String cleanText = "remove".equals(u.op()) ? null : (u.text() == null ? "" : u.text().trim());
            if (!"remove".equals(u.op()) && (cleanText.isEmpty() || cleanText.length() > 400)) {
                throw new IllegalArgumentException("add/replace requires text");
            }
            checked.add(new RequirementUpdate(u.op(), u.id() == null ? null : u.id().trim(), u.key().trim(), cleanText, u.evidence()));
        }
        if ("chat".equals(d.intent()) && !checked.isEmpty()) {
            throw new IllegalArgumentException("chat cannot update image requirements");
        }

        String status = d.status();
        String question = d.question() == null ? null : d.question().trim();
        boolean hasAnyImage = baseId != null || uploadedImageCount > 0 || (d.resolvedPending() && pendingHasImages);
        if ("edit".equals(d.intent()) && "ready".equals(status) && !hasAnyImage) {
            status = "needs_clarification";
            question = (question == null || question.isEmpty()) ? "请上传需要修改的图片，或说明希望重新创作的画面内容。" : question;
        }
        return new IntentDecision(d.intent(), status, baseId, question, d.reply() == null ? null : d.reply().trim(), checked, d.resolvedPending());
    }
}
