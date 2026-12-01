// Mirrors backend/schemas.py

export type Role = "system" | "user" | "assistant";
export type MessageStatus = "complete" | "streaming" | "cancelled" | "error" | "interrupted";

export interface Conversation {
  id: number;
  title: string;
  provider: string | null;
  model: string | null;
  created_at: string;
  updated_at: string;
  message_count: number;
}

export interface Message {
  id: number;
  conversation_id: number;
  role: Role;
  content: string;
  thinking: string | null;
  status: MessageStatus;
  provider: string | null;
  model: string | null;
  error: string | null;
  created_at: string;
}

export interface ConversationDetail extends Conversation {
  messages: Message[];
}

export interface ModelInfo {
  id: string;
  name: string;
  provider: string;
  provider_label: string;
  local: boolean;
  details: Record<string, unknown>;
}

export interface ModelsResponse {
  status: "ok" | "partial";
  models: ModelInfo[];
  errors: { provider: string; detail: string; status: number }[];
}

export interface Settings {
  default_provider: string | null;
  default_model: string | null;
  system_prompt: string;
  context_max_messages: number;
  temperature: number | null;
  num_ctx: number | null;
}

export interface ProviderStatus {
  id: string;
  label: string;
  kind: string;
  base_url: string;
  local: boolean;
  reachable: boolean;
  model_count: number;
  detail: string | null;
  api_key_configured?: boolean;
}

export interface SystemStatus {
  status: "ok" | "degraded";
  backend: { status: string; version: string; uptime_seconds: number; host: string; port: number };
  providers: ProviderStatus[];
  default_provider: string;
  storage:
    | {
        status: "ok";
        path: string;
        size_bytes: number;
        conversations: number;
        messages: number;
        schema_version: number;
      }
    | { status: "error"; detail: string };
  settings: Settings;
}

/** A model's request to call a tool. The server reports it; it never executes it. */
export interface ToolCall {
  id: string;
  name: string;
  arguments: Record<string, unknown>;
}

export type StreamEvent =
  | {
      type: "start";
      provider: string;
      model: string;
      conversation?: Conversation;
      user_message?: Message;
      assistant_message?: Message;
    }
  | { type: "thinking"; text: string }
  | { type: "delta"; text: string }
  | { type: "tool_call"; tool_call: ToolCall }
  | {
      type: "done";
      message: Message | null;
      content: string;
      tool_calls: ToolCall[];
      stats: Record<string, number>;
    }
  | { type: "error"; detail: string; status: number; code: string; message: Message | null };
