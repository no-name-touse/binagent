package com.binagent.intent;

import com.fasterxml.jackson.annotation.JsonProperty;

import java.util.List;
import java.util.Map;

public final class IntentModels {

    private IntentModels() {}

    public record RequirementItem(
            String id,
            String key,
            String text,
            String evidence
    ) {}

    public record RequirementUpdate(
            String op,
            String id,
            String key,
            String text,
            String evidence
    ) {}

    public record IntentDecision(
            String intent,
            String status,
            @JsonProperty("target_base_id") String targetBaseId,
            String question,
            String reply,
            List<RequirementUpdate> updates,
            @JsonProperty("resolved_pending") boolean resolvedPending
    ) {}

    public record PendingClarification(
            String messageId,
            String intent,
            String question,
            String prompt,
            String baseAttachmentId,
            List<RequirementItem> draftRequirements,
            List<String> referenceAttachmentIds
    ) {}

    public record OutputSnapshot(
            @JsonProperty("attachment_id") String attachmentId,
            String prompt,
            List<RequirementItem> requirements
    ) {}

    public record TurnState(
            List<Map<String, String>> recentMessages,
            PendingClarification pending,
            List<OutputSnapshot> recentOutputs
    ) {}
}
