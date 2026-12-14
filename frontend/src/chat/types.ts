export interface Conversation {
  id: string;
  title: string;
  pinned: boolean;
  created_at: string;
  updated_at: string;
}
export interface Attachment {
  id: string;
  kind: "reference" | "output";
  mime_type: string;
  width: number;
  height: number;
  size_bytes: number;
  url: string;
  preview_url?: string;
  watermark_id?: string | null;
  watermark_verified?: boolean;
  output_sha256?: string | null;
}
export interface Job {
  id: string;
  status: "awaiting_service" | "queued" | "processing" | "succeeded" | "failed";
  queue_position?: number | null;
  jobs_ahead?: number | null;
  enhanced_prompt: string | null;
  error_message: string | null;
  output_message_id: string | null;
  aspect_ratio: AspectRatio;
  resolution?: Resolution;
  generation_mode?: GenerationMode;
  width?: number;
  height?: number;
}
export interface Message {
  id: string;
  sequence: number;
  role: "user" | "system" | "assistant";
  text: string;
  intent?: string | null;
  intent_status?: string | null;
  created_at: string;
  attachments: Attachment[];
  job: Job | null;
}
export interface MessagePage {
  messages: Message[];
  next_before: number | null;
  next_after: number | null;
}
export interface ConversationPage {
  items: Conversation[];
  next_offset: number | null;
}
export interface Draft {
  text: string;
  files: File[];
  clientId: string;
  aspectRatio: AspectRatio;
  resolution?: Resolution;
  generationMode?: GenerationMode;
  baseImage?: Attachment;
}

export type GenerationMode = "normal" | "fast";
export type AspectRatio = "1:1" | "16:9" | "9:16" | "4:3" | "3:4";
export type Resolution = "1K" | "2K" | "4K";

export interface GenerationCapabilities {
  enabled: boolean;
  model: string | null;
  reference_images: boolean;
  image_context?: boolean;
  intent_analysis?: boolean;
  aspect_ratios: AspectRatio[];
  note: string;
  watermark_enabled?: boolean;
  resolutions?: Resolution[];
  generation_modes?: GenerationMode[];
  paused?: boolean;
}
