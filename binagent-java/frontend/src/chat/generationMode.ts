import type { Draft, GenerationCapabilities, GenerationMode } from "./types";

export function effectiveGenerationMode(
  draft: Draft,
  capabilities: GenerationCapabilities | null,
): GenerationMode {
  if (!capabilities?.generation_modes?.includes("fast")) return "normal";
  return draft.generationMode ?? "fast";
}
