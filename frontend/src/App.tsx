import { Suspense, lazy, useEffect, useMemo, useRef, useState } from "react";
import { api } from "./api/client";
import type { Attachment, Conversation, Message } from "./api/types";
import { ChatView } from "./components/ChatView";
import { Composer } from "./components/Composer";
import { ConfirmDialog } from "./components/Dialog";
import { FileUrlContext } from "./components/files";
import { CloseIcon, MaskIcon, MenuIcon } from "./components/icons";
import { ModelSelector } from "./components/ModelSelector";
import { contextUsed } from "./components/ReplyMetrics";
import type { Health } from "./components/RuntimePanel";
import type { SettingsTab } from "./components/SettingsDialog";
import { Sidebar } from "./components/Sidebar";
import { Splash, markSplashSeen, shouldShowSplash } from "./components/Splash";
import { OPEN_PLANS_EVENT } from "./components/ToolCallCard";
import { ErrorBoundary, Loading, Notice, PageHeader } from "./components/ui";
import { useChat } from "./hooks/useChat";
import { useRuntime } from "./hooks/useRuntime";
import { useSystem } from "./hooks/useSystem";
import { activityOf } from "./lib/activity";
import { errorText } from "./lib/format";
import { formatRoute, useRoute, type Route } from "./lib/route";

// The chat opens at once; the other workspaces load when first used.
const Studio = lazy(() => import("./components/studio/Studio").then((m) => ({ default: m.Studio })));
const BusinessPage = lazy(() => import("./components/Business").then((m) => ({ default: m.BusinessPage })));
const PlansPage = lazy(() => import("./components/Plans").then((m) => ({ default: m.PlansPage })));
const LibraryPanel = lazy(() => import("./components/LibraryPanel").then((m) => ({ default: m.LibraryPanel })));
const SettingsDialog = lazy(() => import("./components/SettingsDialog").then((m) => ({ default: m.SettingsDialog })));

/** Things The Logos can do that a blank box does not suggest. */
const STARTERS = [
  { text: "What is in my library?", hint: "Reads your files" },
  { text: "Every weekday at 8:00, check my notes for open tasks and write me a short briefing.", hint: "Proposes a plan you approve" },
  { text: "Write a Python script that finds the ten largest files in my workspace and run it.", hint: "Asks before it runs code" },
];

const MODEL_KEY = "logos.selectedModel";

function readStoredModel(): string | null {
  try {
    return localStorage.getItem(MODEL_KEY);
  } catch {
    return null;
  }
}

export default function App() {
  const system = useSystem();
  const chat = useChat();
  const [selectedModel, setSelectedModel] = useState<string | null>(
    readStoredModel,
  );
  const [draft, setDraft] = useState("");
  const [draftAttachments, setDraftAttachments] = useState<Attachment[]>([]);
  const [attaching, setAttaching] = useState(0);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [settingsTab, setSettingsTab] = useState<SettingsTab | null>(null);
  const [pendingDelete, setPendingDelete] = useState<Conversation | null>(null);
  const [deleting, setDeleting] = useState(false);
  // The app loads behind the opening sequence, so data is ready when it fades.
  const [splash, setSplash] = useState(shouldShowSplash);
  const [route, go] = useRoute();
  const { runtime, refresh: refreshRuntime } = useRuntime(chat.isStreaming);

  // The address and the open chat follow each other. A new address opens its chat (leaving an incognito
  // one); only when the open chat itself changes is the address rewritten. Writing it on any other
  // occasion, such as the first render, would undo the address that is still being opened.
  const { activeId, incognitoId, openConversation, newConversation } = chat;
  useEffect(() => {
    if (route.page !== "chat") return;
    if (route.id !== null) {
      if (route.id !== activeId) void openConversation(route.id);
    } else if (activeId !== null && incognitoId === null) newConversation();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [route]);
  const open = useRef({ activeId, incognitoId });
  useEffect(() => {
    if (open.current.activeId === activeId && open.current.incognitoId === incognitoId) return;
    open.current = { activeId, incognitoId };
    if (route.page === "chat") go({ page: "chat", id: incognitoId === null ? activeId : null }, { replace: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeId, incognitoId]);

  // A proposed plan in a chat opens Plans from its card.
  useEffect(() => {
    const open = () => go({ page: "plans" });
    window.addEventListener(OPEN_PLANS_EVENT, open);
    return () => window.removeEventListener(OPEN_PLANS_EVENT, open);
  }, [go]);

  // A reply loads or unloads models: show that at once rather than at the next poll.
  useEffect(() => void refreshRuntime(), [chat.isStreaming, refreshRuntime]);

  function navigate(page: Route["page"]) {
    setDrawerOpen(false);
    if (page === "chat") go({ page, id: incognitoId === null ? activeId : null });
    else if (page === "studio") go({ page, project: null });
    else if (page === "business") go({ page, tab: "floor" });
    else go({ page });
  }

  const { models, settings } = system;
  const activeModel = useMemo(
    () => models.find((m) => m.id === selectedModel) ?? null,
    [models, selectedModel],
  );

  // Keep a valid selection: stored choice → configured default → first available.
  useEffect(() => {
    if (models.length === 0 || activeModel) return;
    const fallback =
      models.find(
        (m) =>
          m.name === settings?.default_model &&
          (!settings?.default_provider ||
            m.provider === settings.default_provider),
      ) ?? models[0];
    setSelectedModel(fallback.id);
  }, [models, activeModel, settings]);

  useEffect(() => {
    try {
      if (selectedModel) localStorage.setItem(MODEL_KEY, selectedModel);
    } catch {
      // Storage unavailable (private mode); selection still works for this session.
    }
  }, [selectedModel]);

  // When opening a conversation, switch to the model it last used (if still available).
  const conversationModel = chat.activeConversation
    ? `${chat.activeConversation.provider}/${chat.activeConversation.model}`
    : null;
  useEffect(() => {
    if (conversationModel && models.some((m) => m.id === conversationModel))
      setSelectedModel(conversationModel);
    // Only when switching conversations, not on every list refresh.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [chat.activeId]);

  // When the backend comes back, reload the history.
  useEffect(() => {
    if (!system.backendDown) void chat.refreshConversations();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [system.backendDown]);

  const health: Health = system.backendDown
    ? "down"
    : !system.status
      ? "unknown"
      : system.status.status === "ok"
        ? "ok"
        : "degraded";

  const disabledReason = system.backendDown
    ? "The server is not reachable"
    : !activeModel
      ? system.modelsLoading
        ? "Loading models…"
        : "No model available. Is Ollama running?"
      : undefined;

  // Files attached in one kind of chat do not exist in the other: an incognito chat's files live
  // only inside it, and it cannot use the Library's.
  useEffect(() => setDraftAttachments([]), [incognitoId]);
  const fileUrl = useMemo(
    () =>
      incognitoId
        ? (id: number, download?: boolean) =>
            api.incognitoFileUrl(incognitoId, id, download)
        : api.libraryFileUrl,
    [incognitoId],
  );

  /** Attaching saves each file to the Library of Alexandria (or, incognito, to the chat alone). */
  async function handleAttach(files: File[]) {
    setAttaching((n) => n + files.length);
    for (const file of files) {
      try {
        const { item } = await api.uploadToLibrary(
          file,
          undefined,
          incognitoId ?? undefined,
        );
        setDraftAttachments((current) =>
          current.some((a) => a.id === item.id)
            ? current
            : [
                ...current,
                {
                  id: item.id,
                  name: item.name,
                  kind: item.kind,
                  format: item.format,
                },
              ],
        );
      } catch (e) {
        chat.setError(errorText(e));
      } finally {
        setAttaching((n) => n - 1);
      }
    }
  }

  async function handleSend() {
    if (!activeModel) return;
    const text = draft;
    setDraft("");
    const files = draftAttachments;
    setDraftAttachments([]);
    const accepted = await chat.send(text, activeModel, files);
    if (!accepted) {
      setDraft((current) => current || text);
      setDraftAttachments((current) => (current.length ? current : files));
    }
  }

  /** Ask the last question again, as a new message (the earlier exchange stays in the history). */
  function retry(message: Message) {
    if (activeModel && !chat.isStreaming) void chat.send(message.content, activeModel, message.attachments ?? []);
  }

  async function confirmDelete() {
    if (!pendingDelete) return;
    setDeleting(true);
    try {
      await chat.deleteConversation(pendingDelete.id);
      setPendingDelete(null);
    } catch (e) {
      chat.setError(errorText(e));
      setPendingDelete(null);
    } finally {
      setDeleting(false);
    }
  }

  const modelReady = !runtime || !activeModel?.local ? null : runtime.models.some((m) => m.name === activeModel.name && m.provider === activeModel.provider);

  // Loading a model takes 10 seconds or more: do it when the chat opens and when a message is being
  // typed, not when it is sent. Browsing old chats made with other models loads nothing.
  const typing = draft.trim().length > 0;
  const opened = useRef(false);
  useEffect(() => {
    if (!activeModel?.local || modelReady !== false || route.page !== "chat" || chat.isStreaming) return;
    if (opened.current && !typing) return;
    opened.current = true;
    api.loadModel(activeModel.provider, activeModel.name).then(refreshRuntime, () => undefined); // sending a message reports what is wrong
  }, [activeModel, modelReady, typing, route.page, chat.isStreaming, refreshRuntime]);

  const lastReply = [...chat.messages].reverse().find((m) => m.role === "assistant" && m.stats);
  const used = lastReply?.stats ? contextUsed(lastReply.stats) : null;
  const context = used !== null && lastReply?.stats?.context_size ? { used, size: lastReply.stats.context_size } : null;
  const transcript = chat.activeConversation?.origin === "department";

  const sidebar = (
    <Sidebar
      page={route.page}
      onNavigate={navigate}
      conversations={chat.conversations}
      listState={chat.listState}
      activeId={activeId}
      streamingId={chat.streamingId}
      runtime={runtime}
      health={health}
      generating={chat.isStreaming ? (activeModel?.name ?? "The model") : null}
      asking={Object.keys(chat.approvals).length > 0}
      onNew={() => {
        newConversation();
        go({ page: "chat", id: null });
        setDrawerOpen(false);
        document.getElementById("composer")?.focus();
      }}
      incognito={incognitoId !== null}
      onIncognito={() => {
        void chat.startIncognito();
        go({ page: "chat", id: null });
        setDrawerOpen(false);
      }}
      onOpen={(id) => {
        go({ page: "chat", id });
        setDrawerOpen(false);
      }}
      onRename={chat.renameConversation}
      onDelete={setPendingDelete}
      onSettings={(tab) => {
        setSettingsTab(tab);
        setDrawerOpen(false);
        void system.refreshStatus();
      }}
    />
  );
  const menu = (
    <button type="button" className="icon-btn -ml-1 md:hidden" onClick={() => setDrawerOpen(true)} aria-label="Open menu">
      <MenuIcon size={18} />
    </button>
  );

  return (
    <FileUrlContext.Provider value={fileUrl}>
      <div className="flex h-full">
        <div className="hidden md:block">{sidebar}</div>

        {drawerOpen && (
          <div className="fixed inset-0 z-40 md:hidden">
            <div className="absolute inset-0 bg-black/60" onClick={() => setDrawerOpen(false)} />
            <div className="relative h-full w-64">
              {sidebar}
              <button type="button" className="icon-btn absolute top-2.5 -right-11 bg-ash" onClick={() => setDrawerOpen(false)} aria-label="Close menu">
                <CloseIcon />
              </button>
            </div>
          </div>
        )}

        <main className="flex min-w-0 flex-1 flex-col">
          {route.page === "chat" && (
            <PageHeader
              menu={menu}
              title={
                <>
                  {incognitoId && <MaskIcon size={18} className="shrink-0 text-parchment" />}
                  <span className="truncate">{chat.activeConversation?.title ?? "New chat"}</span>
                </>
              }
            >
              <ModelSelector
                models={models}
                value={selectedModel}
                onChange={setSelectedModel}
                loading={system.modelsLoading}
                error={system.modelsError}
                disabled={chat.isStreaming}
                loaded={runtime?.models}
              />
            </PageHeader>
          )}
          {route.page === "studio" && (
            <PageHeader menu={menu} title="Web Studio">
              {route.project !== null && (
                <button type="button" className="btn-ghost" onClick={() => go({ page: "studio", project: null })}>
                  New website
                </button>
              )}
            </PageHeader>
          )}
          {route.page === "business" && <PageHeader menu={menu} title="Business" detail="Departments that work side by side and hand work to each other" />}
          {route.page === "plans" && <PageHeader menu={menu} title="Plans" detail="Multi-step work you approve before it runs" />}
          {route.page === "library" && <PageHeader menu={menu} title="Library" detail="Files The Logos can read and never changes" />}

          {system.backendDown && (
            <div className="border-b border-line p-3">
              <Notice
                tone="error"
                action={
                  <button type="button" className="btn-ghost btn-small shrink-0" onClick={() => void system.refreshAll()}>
                    Try again
                  </button>
                }
              >
                The Logos server is not reachable. Start it from its desktop icon or with start.ps1.
              </Notice>
            </div>
          )}

          <ErrorBoundary resetOn={formatRoute(route)}>
          <Suspense
            fallback={
              <div className="mx-auto w-full max-w-3xl p-6">
                <Loading />
              </div>
            }
          >
            {route.page === "studio" && (
              <Studio
                selected={route.project}
                onSelect={(project) => go({ page: "studio", project })}
                runtime={runtime}
                onOpenTranscript={(id) => go({ page: "chat", id })}
              />
            )}
            {route.page === "business" && (
              <BusinessPage tab={route.tab} onTab={(tab) => go({ page: "business", tab })} onOpenSite={(project) => go({ page: "studio", project })} />
            )}
            {route.page === "plans" && <PlansPage onOpenConversation={(id) => go({ page: "chat", id })} />}
            {route.page === "library" && (
              <div className="min-h-0 flex-1 overflow-y-auto">
                <div className="mx-auto max-w-3xl px-4 py-5 sm:px-6">
                  <LibraryPanel />
                </div>
              </div>
            )}
          </Suspense>

          {route.page === "chat" && (
            <>
              <ChatView
                incognito={incognitoId !== null}
                conversationId={activeId}
                messages={chat.messages}
                summaries={chat.summaries}
                loading={chat.loading}
                live={chat.streamingId !== null && chat.streamingId === activeId}
                approvals={chat.approvals}
                deciding={chat.deciding}
                onDecide={chat.decide}
                modelReady={modelReady}
                onRetry={transcript ? undefined : retry}
                start={
                  <ul aria-label="Things to try" className="mt-5 divide-y divide-line border-y border-line">
                    {STARTERS.map(({ text, hint }) => (
                      <li key={text}>
                        <button
                          type="button"
                          className="flex w-full items-baseline justify-between gap-4 py-2.5 text-left text-[13px] text-parchment hover:text-ivory"
                          onClick={() => {
                            setDraft(text);
                            document.getElementById("composer")?.focus();
                          }}
                        >
                          <span>{text}</span>
                          <span className="shrink-0 text-xs text-muted max-sm:hidden">{hint}</span>
                        </button>
                      </li>
                    ))}
                  </ul>
                }
              />
              <div className="mx-auto w-full max-w-3xl space-y-2 px-4 pb-2 empty:hidden sm:px-6">
                {!system.backendDown && system.modelsError && (
                  <Notice
                    tone="attention"
                    action={
                      <button type="button" className="btn-ghost btn-small shrink-0" onClick={() => void system.refreshAll()}>
                        Try again
                      </button>
                    }
                  >
                    {system.modelsError}
                  </Notice>
                )}
                {chat.notice && (
                  <Notice tone="info" onDismiss={() => chat.setNotice(null)}>
                    {chat.notice}
                  </Notice>
                )}
                {chat.error && (
                  <Notice tone="error" onDismiss={() => chat.setError(null)}>
                    {chat.error}
                  </Notice>
                )}
              </div>
              {transcript ? (
                <div className="mx-auto flex w-full max-w-3xl items-center justify-between gap-3 px-4 pb-4 text-[13px] text-muted sm:px-6">
                  <span>This is the working record of a department. It is kept as it happened.</span>
                  <button type="button" className="btn-ghost shrink-0" onClick={() => window.history.back()}>
                    Back
                  </button>
                </div>
              ) : (
                <Composer
                  value={draft}
                  onChange={setDraft}
                  onSend={handleSend}
                  onStop={chat.stop}
                  streaming={chat.isStreaming}
                  disabled={!!disabledReason}
                  disabledReason={disabledReason}
                  attachments={draftAttachments}
                  onAttach={(files) => void handleAttach(files)}
                  onRemoveAttachment={(a) => setDraftAttachments((current) => current.filter((x) => x.id !== a.id))}
                  attaching={attaching}
                  context={context}
                  activity={chat.streamingId !== null && chat.streamingId === activeId ? activityOf(chat.messages, chat.approvals, modelReady) : null}
                />
              )}
            </>
          )}
          </ErrorBoundary>
        </main>

        <Suspense fallback={null}>
          {settingsTab && (
            <SettingsDialog
              initialTab={settingsTab}
              settings={settings}
              models={models}
              modelsError={system.modelsError}
              status={system.status}
              backendDown={system.backendDown}
              activeModel={activeModel}
              onSave={system.saveSettings}
              onRefresh={system.refreshAll}
              onClose={() => setSettingsTab(null)}
            />
          )}
        </Suspense>

        {pendingDelete && (
          <ConfirmDialog
            title="Delete chat"
            message={
              <>
                “{pendingDelete.title}” and its {pendingDelete.message_count} messages will be permanently deleted. This cannot be undone.
              </>
            }
            confirmLabel="Delete permanently"
            busy={deleting}
            onConfirm={confirmDelete}
            onCancel={() => setPendingDelete(null)}
          />
        )}

        {splash && (
          <Splash
            onDone={() => {
              markSplashSeen();
              setSplash(false);
            }}
          />
        )}
      </div>
    </FileUrlContext.Provider>
  );
}
