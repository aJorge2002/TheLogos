import { readNdjson } from "./stream";
import type {
  Approval,
  AuditEntry,
  Brand,
  BrandFonts,
  LibraryItem,
  LibraryListing,
  Conversation,
  ConversationDetail,
  IncognitoSession,
  KnowledgeStatus,
  Memory,
  Passage,
  Plan,
  Prospect,
  BusinessToday,
  AgencySettings,
  CompanyFloor,
  Department,
  OutreachDraft,
  Runtime,
  Site,
  SiteBrief,
  SiteFiles,
  WorkOrder,
  Vault,
  ModelsResponse,
  Permissions,
  PhonePairLink,
  PhoneStatus,
  Settings,
  StreamEvent,
  SystemStatus,
  ToolInfo,
  ToolMode,
} from "./types";

/** An API failure. status 0 means the backend could not be reached at all. */
export class ApiError extends Error {
  readonly status: number;
  readonly code?: string;

  constructor(message: string, status: number, code?: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }
}

export const BACKEND_UNREACHABLE = "Cannot reach The Logos backend. Is the server running?";

async function send(path: string, init: RequestInit = {}): Promise<Response> {
  let response: Response;
  try {
    response = await fetch(path, {
      ...init,
      headers: init.body ? { "Content-Type": "application/json", ...init.headers } : init.headers,
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new ApiError(BACKEND_UNREACHABLE, 0);
  }
  if (!response.ok) {
    let detail = `${response.status} ${response.statusText}`.trim();
    let code: string | undefined;
    try {
      const body = await response.json();
      if (body && typeof body.detail === "string") detail = body.detail;
      code = body?.code;
    } catch {
      // Non-JSON error body (e.g. a proxy failure); keep the status text.
    }
    throw new ApiError(detail, response.status, code);
  }
  return response;
}

async function json<T>(path: string, init?: RequestInit): Promise<T> {
  return (await send(path, init)).json() as Promise<T>;
}

export const api = {
  status: () => json<SystemStatus>("/api/status"),
  models: () => json<ModelsResponse>("/api/models"),
  runtime: () => json<Runtime>("/api/runtime"),
  /** Bring a local model into memory before the first message (the server decides whether it is a good moment). */
  loadModel: (provider: string, model: string) =>
    json<{ status: string }>("/api/models/load", { method: "POST", body: JSON.stringify({ provider, model }) }),
  settings: () => json<Settings>("/api/settings"),
  updateSettings: (changes: Partial<Settings>) =>
    json<Settings>("/api/settings", { method: "PATCH", body: JSON.stringify(changes) }),

  conversations: () => json<Conversation[]>("/api/conversations"),
  conversation: (id: number) => json<ConversationDetail>(`/api/conversations/${id}`),
  createConversation: () =>
    json<Conversation>("/api/conversations", { method: "POST", body: JSON.stringify({}) }),
  renameConversation: (id: number, title: string) =>
    json<Conversation>(`/api/conversations/${id}`, {
      method: "PATCH",
      body: JSON.stringify({ title }),
    }),
  deleteConversation: async (id: number) => {
    await send(`/api/conversations/${id}`, { method: "DELETE" });
  },

  tools: () => json<ToolInfo[]>("/api/tools"),
  permissions: () => json<Permissions>("/api/permissions"),
  updatePermissions: (changes: {
    tools_enabled?: boolean;
    roots?: string[];
    tool_modes?: Record<string, ToolMode | null>;
  }) => json<Permissions>("/api/permissions", { method: "PATCH", body: JSON.stringify(changes) }),
  approvals: () => json<Approval[]>("/api/approvals"),
  decideApproval: (id: string, approve: boolean, remember = false) =>
    json<{ id: string; approved: boolean; remembered: boolean }>(`/api/approvals/${encodeURIComponent(id)}`, {
      method: "POST",
      body: JSON.stringify({ approve, remember }),
    }),
  audit: (beforeId?: number, limit = 50) =>
    json<AuditEntry[]>(`/api/audit?limit=${limit}${beforeId ? `&before_id=${beforeId}` : ""}`),

  brand: () => json<Brand>("/api/brand"),
  saveBrand: (brand: Brand) => json<Brand>("/api/brand", { method: "PUT", body: JSON.stringify(brand) }),
  brandFonts: () => json<BrandFonts>("/api/brand/fonts"),
  library: () => json<LibraryListing>("/api/library"),
  libraryItem: (id: number) => json<LibraryItem>(`/api/library/${id}`),
  libraryFileUrl: (id: number, download = false) => `/api/library/${id}/file${download ? "?download=1" : ""}`,
  deleteLibraryItem: async (id: number) => {
    await send(`/api/library/${id}`, { method: "DELETE" });
  },
  uploadToLibrary: uploadToLibrary,

  knowledge: () => json<KnowledgeStatus>("/api/knowledge"),
  syncKnowledge: () => json<KnowledgeStatus["last_sync"]>("/api/knowledge/sync", { method: "POST" }),
  searchKnowledge: (q: string) => json<Passage[]>(`/api/knowledge/search?q=${encodeURIComponent(q)}`),
  saveKnowledgeSettings: (values: { vaults: Vault[]; auto: boolean }) =>
    json<{ vaults: Vault[]; auto: boolean }>("/api/knowledge/settings", { method: "PUT", body: JSON.stringify(values) }),
  detectedVaults: () => json<{ name: string; path: string }[]>("/api/knowledge/vaults/detected"),
  businessToday: () => json<BusinessToday>("/api/business/today"),
  companyFloor: () => json<CompanyFloor>("/api/company"),
  buildSite: (brief: SiteBrief) => json<WorkOrder>("/api/company/build", { method: "POST", body: JSON.stringify(brief) }),
  assignWork: (department: Department, kind: string, prospectIds: number[]) =>
    json<WorkOrder[]>("/api/company/orders", { method: "POST", body: JSON.stringify({ department, kind, prospect_ids: prospectIds }) }),
  workOrders: (filters: { department?: Department; prospect_id?: number } = {}) => {
    const params = new URLSearchParams();
    if (filters.department) params.set("department", filters.department);
    if (filters.prospect_id) params.set("prospect_id", String(filters.prospect_id));
    return json<WorkOrder[]>(`/api/company/orders?${params.toString()}`);
  },
  orderAction: (id: number, action: "retry" | "cancel" | "resolve") => json<WorkOrder>(`/api/company/orders/${id}/${action}`, { method: "POST" }),
  sites: () => json<Site[]>("/api/company/sites"),
  rebuildSite: (id: number) => json<WorkOrder>(`/api/company/sites/${id}/rebuild`, { method: "POST" }),
  reviseSite: (id: number, request: string) =>
    json<WorkOrder>(`/api/company/sites/${id}/revise`, { method: "POST", body: JSON.stringify({ request }) }),
  siteFiles: (id: number) => json<SiteFiles>(`/api/company/sites/${id}/files`),
  openSiteFolder: async (id: number) => {
    await send(`/api/company/sites/${id}/open-folder`, { method: "POST" });
  },
  siteUrl: (id: number, path = "index.html") => `/api/company/sites/${id}/site/${path}`,
  drafts: (status?: OutreachDraft["status"]) => json<OutreachDraft[]>(`/api/company/drafts${status ? `?status=${status}` : ""}`),
  editDraft: (id: number, changes: { subject?: string; body?: string }) =>
    json<OutreachDraft>(`/api/company/drafts/${id}`, { method: "PATCH", body: JSON.stringify(changes) }),
  draftAction: (id: number, action: "approve" | "sent" | "discard") => json<OutreachDraft>(`/api/company/drafts/${id}/${action}`, { method: "POST" }),
  companySettings: () => json<AgencySettings>("/api/company/settings"),
  saveCompanySettings: (values: Partial<AgencySettings>) =>
    json<AgencySettings>("/api/company/settings", { method: "PUT", body: JSON.stringify(values) }),
  setUpBriefing: () => json<Plan>("/api/business/briefing", { method: "POST" }),
  prospects: (filters: { q?: string; stage?: string; due?: boolean; without_website?: boolean } = {}) => {
    const params = new URLSearchParams();
    if (filters.q) params.set("q", filters.q);
    if (filters.stage) params.set("stage", filters.stage);
    if (filters.due) params.set("due", "true");
    if (filters.without_website) params.set("without_website", "true");
    return json<Prospect[]>(`/api/prospects?${params.toString()}`);
  },
  prospect: (id: number) => json<Prospect>(`/api/prospects/${id}`),
  addProspect: (values: Partial<Prospect>) => json<Prospect>("/api/prospects", { method: "POST", body: JSON.stringify(values) }),
  updateProspect: (id: number, changes: Partial<Prospect> & { note?: string }) =>
    json<Prospect>(`/api/prospects/${id}`, { method: "PATCH", body: JSON.stringify(changes) }),
  deleteProspect: async (id: number) => {
    await send(`/api/prospects/${id}`, { method: "DELETE" });
  },
  /** A CSV file's text, or a pasted list (Markdown table, rows copied from a spreadsheet). */
  importProspects: async (text: string) => {
    const response = await send("/api/prospects/import", { method: "POST", body: text, headers: { "Content-Type": "text/plain" } });
    return (await response.json()) as { added: number; skipped: number; errors: string[]; columns: Record<string, string>; ids: number[] };
  },
  plans: () => json<Plan[]>("/api/plans"),
  editPlan: (
    id: number,
    plan: { title: string; goal: string; steps: { title: string; instruction: string }[]; schedule: string; provider?: string | null; model?: string | null },
  ) =>
    json<Plan>(`/api/plans/${id}`, { method: "PUT", body: JSON.stringify(plan) }),
  planAction: (id: number, action: "approve" | "reject" | "run" | "pause" | "resume" | "cancel") =>
    json<Plan>(`/api/plans/${id}/${action}`, { method: "POST" }),
  deletePlan: async (id: number) => {
    await send(`/api/plans/${id}`, { method: "DELETE" });
  },
  memories: () => json<Memory[]>("/api/memories"),
  addMemory: (text: string) => json<Memory>("/api/memories", { method: "POST", body: JSON.stringify({ text }) }),
  updateMemory: (id: number, text: string) =>
    json<Memory>(`/api/memories/${id}`, { method: "PATCH", body: JSON.stringify({ text }) }),
  deleteMemory: async (id: number) => {
    await send(`/api/memories/${id}`, { method: "DELETE" });
  },

  phone: () => json<PhoneStatus>("/api/phone"),
  pairPhone: () => json<PhonePairLink>("/api/phone/pair", { method: "POST" }),

  startIncognito: () => json<IncognitoSession>("/api/incognito", { method: "POST" }),
  endIncognito: async (id: string) => {
    await send(`/api/incognito/${encodeURIComponent(id)}`, { method: "DELETE" });
  },
  /** For a closing window: a beacon still reaches the server while the page unloads. */
  endIncognitoOnClose: (id: string) => navigator.sendBeacon?.(`/api/incognito/${encodeURIComponent(id)}/end`),
  incognitoFileUrl: (id: string, itemId: number, download = false) =>
    `/api/incognito/${encodeURIComponent(id)}/library/${itemId}/file${download ? "?download=1" : ""}`,

  /** Send a message and stream the reply. Abort the signal to stop generation. */
  async *sendMessage(
    conversationId: number,
    body: { content: string; model?: string; provider?: string; attachments?: number[] },
    signal: AbortSignal,
    incognitoId?: string,
  ): AsyncGenerator<StreamEvent> {
    const path = incognitoId
      ? `/api/incognito/${encodeURIComponent(incognitoId)}/messages`
      : `/api/conversations/${conversationId}/messages`;
    const response = await send(path, {
      method: "POST",
      body: JSON.stringify(body),
      signal,
    });
    if (!response.body) throw new ApiError("The server returned an empty stream", 502);
    yield* readNdjson(response.body);
  },
};

/**
 * Upload one file to the Library of Alexandria. The file is sent as the raw request body
 * (streamed to disk by the server). Uses XMLHttpRequest because fetch cannot report upload progress.
 */
export function uploadToLibrary(
  file: File,
  onProgress?: (fraction: number) => void,
  incognitoId?: string,
): Promise<{ item: LibraryItem; duplicate: boolean }> {
  const base = incognitoId ? `/api/incognito/${encodeURIComponent(incognitoId)}/library` : "/api/library";
  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest();
    request.open("POST", `${base}?name=${encodeURIComponent(file.name)}`);
    request.setRequestHeader("Content-Type", "application/octet-stream");
    request.upload.onprogress = (event) => {
      if (event.lengthComputable) onProgress?.(event.loaded / event.total);
    };
    request.onload = () => {
      let body: { detail?: string; code?: string } & Partial<{ item: LibraryItem; duplicate: boolean }> = {};
      try {
        body = JSON.parse(request.responseText);
      } catch {
        // Non-JSON error body; fall back to the status text.
      }
      if (request.status >= 200 && request.status < 300 && body.item) {
        resolve({ item: body.item, duplicate: Boolean(body.duplicate) });
      } else {
        reject(new ApiError(body.detail ?? `${request.status} ${request.statusText}`, request.status, body.code));
      }
    };
    request.onerror = () => reject(new ApiError(BACKEND_UNREACHABLE, 0));
    request.send(file);
  });
}
