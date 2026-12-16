package com.binagent.intent;

import com.binagent.intent.IntentModels.*;
import org.springframework.stereotype.Component;

import java.util.*;

/**
 * Append-only atomic requirement snapshot manager preventing cross-branch pollution.
 */
@Component
public class RequirementEngine {

    public record BaselineResult(String effectiveBaseId, List<RequirementItem> baseline) {}

    public BaselineResult resolveBaseline(
            IntentDecision decision,
            PendingClarification pending,
            String explicitBase,
            List<OutputSnapshot> recentOutputs) {
        Map<String, List<RequirementItem>> byOutput = new HashMap<>();
        for (OutputSnapshot out : recentOutputs) {
            byOutput.put(out.attachmentId(), out.requirements() == null ? List.of() : out.requirements());
        }
        String effectiveBase = explicitBase != null ? explicitBase : decision.targetBaseId();
        if (decision.resolvedPending() && pending != null) {
            if (effectiveBase == null && "edit".equals(decision.intent())) {
                effectiveBase = pending.baseAttachmentId();
            }
            List<RequirementItem> base = new ArrayList<>(pending.draftRequirements() == null ? List.of() : pending.draftRequirements());
            if (base.isEmpty() && effectiveBase != null && byOutput.containsKey(effectiveBase) && "edit".equals(decision.intent())) {
                base = new ArrayList<>(byOutput.get(effectiveBase));
            }
            return new BaselineResult(effectiveBase, base);
        }
        if ("edit".equals(decision.intent()) && effectiveBase != null && byOutput.containsKey(effectiveBase)) {
            return new BaselineResult(effectiveBase, new ArrayList<>(byOutput.get(effectiveBase)));
        }
        return new BaselineResult("edit".equals(decision.intent()) ? effectiveBase : null, List.of());
    }

    public List<RequirementItem> mergeRequirements(List<RequirementItem> existing, List<RequirementUpdate> updates) {
        List<RequirementItem> result = new ArrayList<>(existing == null ? List.of() : existing);
        Map<String, Integer> byId = new HashMap<>();
        for (int i = 0; i < result.size(); i++) {
            if (result.get(i).id() != null) byId.put(result.get(i).id(), i);
        }
        for (RequirementUpdate u : updates) {
            switch (u.op()) {
                case "add" -> {
                    String newId = (u.id() != null && !byId.containsKey(u.id())) ? u.id() : nextId(byId.keySet());
                    byId.put(newId, result.size());
                    result.add(new RequirementItem(newId, u.key(), u.text(), u.evidence()));
                }
                case "remove" -> {
                    Integer idx = byId.get(u.id());
                    if (idx == null) throw new IllegalArgumentException("requirement target not found");
                    result.remove((int) idx);
                    byId.clear();
                    for (int i = 0; i < result.size(); i++) byId.put(result.get(i).id(), i);
                }
                case "replace" -> {
                    Integer idx = byId.get(u.id());
                    if (idx == null) throw new IllegalArgumentException("requirement target not found");
                    result.set(idx, new RequirementItem(u.id(), u.key(), u.text(), u.evidence()));
                }
                default -> throw new IllegalArgumentException("unsupported op");
            }
        }
        if (result.size() > DeepSeekIntentClient.MAX_REQUIREMENTS) {
            throw new IllegalArgumentException("too many active requirements");
        }
        return result;
    }

    private static String nextId(Set<String> existing) {
        int i = 1;
        while (existing.contains("r_" + i)) i++;
        return "r_" + i;
    }
}
