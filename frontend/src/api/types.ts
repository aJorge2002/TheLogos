// Mirrors backend/schemas.py

export type Role = "system" | "user" | "assistant" | "tool";
export type MessageStatus = "complete" | "streaming" | "cancelled" | "error" | "interrupted";

export interface Conversation {
  id: number;
  title: string;
  provider: string | null;
  model: string | null;
  /** "department": the transcript of a work order, opened from it and not listed as a chat. */
  origin?: "chat" | "department";
  created_at: string;
  updated_at: string;
  message_count: number;
}

/** What a reply cost. Every figure is measured or reported by the provider; unknown ones are absent. */
export interface ReplyStats {
  duration_ms: number;
  first_token_ms?: number;
  load_ms?: number;
  /** Reading the part of the prompt the model did not still have in memory. */
  read_ms?: number;
  prompt_tokens?: number;
  completion_tokens?: number;
  tokens_per_second?: number;
  context_size?: number;
  /** Why the reply was written before the model was done looking (backend/praxis/limits.py). */
  stopped?: "steps" | "time" | "no_progress";
}

/** An incognito chat: kept only until the user leaves it (see backend/incognito.py). */
export interface IncognitoSession {
  id: string;
  conversation: Conversation;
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
  /** Assistant messages: the tools the model asked for in this step. */
  tool_calls?: ToolCall[] | null;
  /** Tool messages: which call this result answers, and the tool that produced it. */
  tool_call_id?: string | null;
  tool_name?: string | null;
  /** Library items attached by the user, or produced by a tool (e.g. a chart). */
  attachments?: Attachment[] | null;
  /** Passages from the user's knowledge that the reply could cite, as [n]. */
  citations?: Citation[] | null;
  stats?: ReplyStats | null;
  /** While it streams: the last step, written without tools. */
  final?: boolean;
  created_at: string;
}

export interface Citation {
  n: number;
  kind: "library" | "vault";
  vault: string | null;
  ref: string;
  title: string;
  heading: string;
  /** /api/library/… for Library documents, obsidian://open?… for notes. */
  url: string;
  where: string;
}

export interface Vault {
  name: string;
  path: string;
  write: boolean;
}

export interface KnowledgeStatus {
  model: string;
  library_documents: number;
  vault_notes: number;
  passages: number;
  memories: number;
  syncing: boolean;
  last_sync: { added: number; updated: number; removed: number; passages: number; error: string | null; at: number; seconds: number } | null;
  vaults: Vault[];
  auto: boolean;
}

export interface Passage extends Omit<Citation, "n"> {
  chunk_id: number;
  text: string;
  similarity: number | null;
}

export interface Memory {
  id: number;
  text: string;
  origin: "user" | "model";
  created_at: string;
  updated_at: string;
}

export interface Attachment {
  id: number;
  name: string;
  kind: LibraryItem["kind"];
  format: string;
}

/** Older messages condensed for the model when a chat outgrew its context. */
export interface Summary {
  id: number;
  conversation_id: number;
  /** Every message with an id up to this one is covered by the summary. */
  through_message_id: number;
  content: string;
  folded_count: number;
  provider: string | null;
  model: string | null;
  created_at: string;
}

export interface ConversationDetail extends Conversation {
  messages: Message[];
  summaries?: Summary[];
}

export interface ModelInfo {
  id: string;
  name: string;
  provider: string;
  provider_label: string;
  local: boolean;
  details: { size?: number; modified_at?: string; details?: { parameter_size?: string; quantization_level?: string; family?: string } };
}

/** What the computer is doing for The Logos right now (/api/runtime). */
export interface Runtime {
  models: { name: string; provider: string; size_bytes: number | null; gpu_bytes: number | null; context_length: number | null; expires_at: string | null }[];
  memory: { total_bytes: number; available_bytes: number } | null;
  machine: { cpu: string | null; gpu: string | null };
  images: { installed: boolean; loaded: string | null; generating: boolean; device: string };
  working: {
    id: number;
    department: Department;
    department_label: string;
    kind_label: string;
    prospect_id: number | null;
    prospect_name: string | null;
    progress: string;
    started_at: string | null;
    stage: "reading" | "thinking" | "writing" | null;
  }[];
  attention: { plans: number; follow_ups: number; drafts: number; orders: number };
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
  /** auto: simple messages are answered without a reasoning trace first. */
  reasoning: "auto" | "always" | "never";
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
  images?: {
    installed: boolean;
    model: string;
    edit_model: string;
    device: string;
    /** The model in memory right now, if any. */
    loaded: string | null;
    generating: boolean;
    last: { seconds: number; size: string; steps: number } | null;
    sizes: Record<string, string>;
  };
  settings: Settings;
}

/** A model's request to call a tool. Conversations run it only through Praxis. */
export interface ToolCall {
  id: string;
  name: string;
  arguments: Record<string, unknown>;
}

export type Risk = "read" | "write" | "execute" | "network";
export type ToolMode = "allow" | "ask" | "deny";

/** A tool call waiting for the user's decision. */
export interface Approval {
  id: string;
  tool: string;
  arguments: Record<string, unknown>;
  risk: Risk;
  reason: string;
  tool_call_id: string;
  conversation_id: number | null;
  /** Why it asks: your rule, a safeguard (destructive action), or untrusted content read earlier. */
  kind: "rule" | "danger" | "untrusted";
  created_at: string;
  expires_at: string;
}

export interface ToolInfo {
  name: string;
  description: string;
  risk: Risk;
  mode: ToolMode;
  needs_folders: boolean;
  offered: boolean;
}

export interface Permissions {
  tools_enabled: boolean;
  roots: string[];
  tool_modes: Record<string, ToolMode>;
  /** Read-only: the folder where run_python and run_command run. */
  workspace?: string;
}

export interface AuditEntry {
  id: number;
  created_at: string;
  conversation_id: number | null;
  message_id: number | null;
  tool: string;
  risk: Risk | null;
  arguments: Record<string, unknown>;
  decision: "allowed" | "approved" | "denied" | "blocked";
  decided_by: "policy" | "user" | "conversation" | "timeout" | "cancelled";
  status: "ok" | "error" | "skipped";
  result_preview: string | null;
  result_size: number | null;
  error: string | null;
  duration_ms: number | null;
}

export type StreamEvent =
  | {
      type: "start";
      provider: string;
      model: string;
      conversation?: Conversation;
      user_message?: Message;
      assistant_message?: Message;
      tools?: string[];
    }
  | { type: "thinking"; text: string }
  | { type: "delta"; text: string }
  | { type: "tool_call"; tool_call: ToolCall; message_id?: number }
  | { type: "approval_required"; approval: Approval }
  | { type: "approval_resolved"; approval_id: string; approved: boolean; decided_by: string }
  | { type: "tool_result"; tool_call_id: string; tool: string; status: "ok" | "error" | "denied"; message: Message }
  | { type: "assistant_message"; message: Message; final?: boolean }
  | { type: "notice"; text: string }
  | { type: "compacted"; summary: Summary }
  | {
      type: "done";
      message: Message | null;
      content: string;
      tool_calls: ToolCall[];
      stats: Record<string, number>;
    }
  | { type: "error"; detail: string; status: number; code: string; message: Message | null };

// --- The Library of Alexandria ---------------------------------------------------------

export interface LibraryColumn {
  name: string;
  type: "integer" | "number" | "boolean" | "date" | "text" | "empty";
  missing: number;
  examples: string[];
  min?: number;
  max?: number;
  mean?: number;
}

/** What The Logos knows about an item without reading all of it. Fields depend on the format. */
export interface LibraryProfile {
  format: string;
  rows?: number;
  column_count?: number;
  columns?: LibraryColumn[];
  preview?: string[][] | string;
  encoding?: string;
  sheet?: string;
  sheets?: { name: string; rows: number; columns: number }[];
  structure?: string;
  keys?: string[];
  items?: number;
  pages?: number;
  title?: string | null;
  lines?: number;
  words?: number;
  characters?: number;
  headings?: string[];
  width?: number;
  height?: number;
  has_alpha?: boolean;
  family?: string;
  style?: string;
}

export interface LibraryItem {
  id: number;
  name: string;
  stored_name: string;
  kind: "dataset" | "document" | "image" | "font";
  format: string;
  size_bytes: number;
  sha256: string;
  profile: LibraryProfile;
  /** "generated": made by The Logos (an image, a chart); meta says how. */
  origin: "upload" | "generated";
  meta: Record<string, unknown> | null;
  created_at: string;
  path: string;
}

export interface LibraryListing {
  items: LibraryItem[];
  total_bytes: number;
  max_bytes: number;
  formats: string[];
  folder: string;
}

// --- The brand kit (marketing) ------------------------------------------------------------

export interface FontChoice {
  library_id: number | null;
  system_file: string | null;
}

export interface Brand {
  name: string;
  tagline: string;
  primary: string;
  secondary: string;
  accent: string;
  text: string;
  heading_font: FontChoice;
  body_font: FontChoice;
  logo: number | null;
}

export interface BrandFonts {
  system: { file: string; family: string; style: string }[];
  library: { library_id: number; name: string; family: string; style: string }[];
  formats: Record<string, string>;
}

/** Phone access (backend/api/phone.py). */
export interface PhoneStatus {
  enabled: boolean;
  this_computer: boolean;
}

export interface PhonePairLink {
  url: string;
  qr: string; // SVG data URI
  expires_in: number; // seconds
}

export type PlanStatus = "proposed" | "approved" | "running" | "waiting" | "paused" | "done" | "failed" | "cancelled" | "rejected";

export interface PlanStep {
  id: number;
  ordinal: number;
  title: string;
  instruction: string;
  status: "pending" | "running" | "done" | "failed" | "skipped";
  result: string | null;
  error: string | null;
  started_at: string | null;
  finished_at: string | null;
}

/** Multi-step work the user approved; it runs step by step in its own conversation. */
export interface Plan {
  id: number;
  title: string;
  goal: string;
  status: PlanStatus;
  schedule: Record<string, unknown> | null;
  schedule_text: string;
  next_run_at: string | null;
  runs: number;
  last_run_at: string | null;
  origin_conversation_id: number | null;
  conversation_id: number | null;
  /** The model every step uses; null: the model of the chat the plan came from. */
  provider: string | null;
  model: string | null;
  /** e.g. "briefing" for the daily briefing. */
  kind?: string | null;
  error: string | null;
  created_at: string;
  updated_at: string;
  steps: PlanStep[];
}

export type ProspectStage = "found" | "site_built" | "contacted" | "replied" | "won" | "lost";

export interface ProspectEvent {
  id: number;
  kind: "created" | "stage" | "update" | "note" | "import";
  text: string;
  origin: "user" | "agent";
  created_at: string;
}

export interface Prospect {
  id: number;
  name: string;
  category: string;
  location: string;
  contact: string;
  email: string;
  phone: string;
  website: string;
  stage: ProspectStage;
  next_action: string;
  follow_up_on: string | null;
  notes: string;
  /** What the owner knows, used by Web Studio: the business's colours, personality, and facts it may state. */
  brand_colors: string;
  personality: string;
  facts: string;
  source: string;
  created_at: string;
  updated_at: string;
  has_website: boolean;
  /** Follow-up date is today or earlier. */
  due: boolean;
  events?: ProspectEvent[];
}

export interface BusinessToday {
  date: string;
  due: Prospect[];
  replied: Prospect[];
  pipeline: Record<ProspectStage, number>;
  stages: Record<ProspectStage, string>;
  total: number;
  briefing: { plan: Plan; latest: { text: string; at: string | null } | null } | null;
  plans_attention: number;
  company?: CompanyToday | null;
}

// --- Agora: departments ----------------------------------------------------------------------

export type Department = "director" | "sales" | "web_studio" | "outreach";
export type OrderStatus = "queued" | "running" | "waiting_owner" | "done" | "failed" | "cancelled";

export interface WorkOrder {
  id: number;
  department: Department;
  department_label: string;
  kind: string;
  kind_label: string;
  prospect_id: number | null;
  prospect_name: string | null;
  input: Record<string, unknown>;
  status: OrderStatus;
  progress: string;
  result: Record<string, unknown>;
  error: string | null;
  parent_id: number | null;
  created_by: "owner" | "agent";
  attempts: number;
  not_before: string | null;
  conversation_id: number | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface DepartmentStatus {
  key: Department;
  label: string;
  counts: Record<OrderStatus, number>;
  working_on: WorkOrder | null;
  auto_handoff?: boolean;
}

export interface CompanyToday {
  departments: DepartmentStatus[];
  waiting_owner: WorkOrder[];
  failed: WorkOrder[];
  drafts_waiting: number;
}

export interface CompanyFloor extends CompanyToday {
  running: boolean;
  orders: WorkOrder[];
  stuck: number[];
  kinds: Record<Department, Record<string, string>>;
  labels: Record<Department, string>;
}

/** The phases of a website build, in order. */
export type BuildPhase = "understand" | "brief" | "copy" | "photos" | "page" | "previews" | "publish";

export interface PageCheck {
  label: string;
  status: "pass" | "warn" | "fail";
  detail: string;
}

/** What a Web Studio order has finished so far (WorkOrder.result). */
export interface BuildResult {
  timings?: Partial<Record<BuildPhase, { started_at: string; finished_at?: string }>>;
  understand?: { category: string; certain: boolean; notes: string[] };
  brief?: { theme: string; theme_label?: string; accent: string; accent_from?: string; design_notes: string[]; sources: string[] };
  copy?: SiteContent & { hero_subheadline?: string; image_prompts?: string[] };
  /** Why each refused draft of the copy was sent back. */
  copy_checks?: string[];
  model?: string;
  folder?: string;
  photos?: Record<string, string>;
  photos_kept?: number;
  built?: boolean;
  /** The version folder the site this one replaced went to. */
  swap?: { version: string; new: string[] };
  checks?: PageCheck[];
}

export interface SiteFiles {
  folder: string;
  files: { path: string; size_bytes: number; viewable: boolean }[];
  versions: { name: string; has_page: boolean }[];
}

/** What the owner can say about a business before its website is built. */
export interface SiteBrief {
  name: string;
  category?: string;
  location?: string;
  phone?: string;
  email?: string;
  brand_colors?: string;
  personality?: string;
  facts?: string;
}

export interface SiteContent {
  hero_headline: string;
  tagline: string;
  services: { title: string; description: string }[];
  notes?: string[];
  missing?: string[];
  category?: string;
  previews?: { desktop: string | null; mobile: string | null; note?: string };
  checks?: PageCheck[];
  accent?: string;
}

export interface Site {
  id: number;
  prospect_id: number;
  prospect_name: string;
  slug: string;
  folder: string;
  status: "building" | "ready" | "failed";
  theme: string | null;
  model: string | null;
  content: SiteContent;
  created_at: string;
  updated_at: string;
  building?: WorkOrder | null;
}

export interface OutreachDraft {
  id: number;
  prospect_id: number;
  prospect_name: string;
  prospect_email: string;
  site_id: number | null;
  order_id: number | null;
  kind: "first" | "follow_up";
  subject: string;
  body: string;
  status: "draft" | "approved" | "sent" | "discarded";
  created_at: string;
  updated_at: string;
  sent_at: string | null;
}

export interface AgencySettings {
  owner_name: string;
  agency_name: string;
  reply_email: string;
  postal_address: string;
  offer: string;
  follow_up_days: number;
  auto_handoff: Record<Department, boolean>;
  models: Record<Department, string | null>;
  websites_dir?: string;
  labels?: Record<Department, string>;
}
