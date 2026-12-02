import { useEffect, useMemo, useState } from "react";
import { api } from "./api/client";
import type { Attachment, Conversation } from "./api/types";
import { ChatView } from "./components/ChatView";
import { Composer } from "./components/Composer";
import { ConfirmDialog } from "./components/Dialog";
import { FileUrlContext } from "./components/files";
import { CloseIcon, MaskIcon, MenuIcon } from "./components/icons";
import { ModelSelector } from "./components/ModelSelector";
import { SettingsDialog, type SettingsTab } from "./components/SettingsDialog";
import { Sidebar, type Health } from "./components/Sidebar";
import { Splash, markSplashSeen, shouldShowSplash } from "./components/Splash";
import { BusinessPage } from "./components/Business";
import { PlansDialog, needsAttention } from "./components/PlansDialog";
import { OPEN_PLANS_EVENT } from "./components/ToolCallCard";
import { useChat } from "./hooks/useChat";
import { useSystem } from "./hooks/useSystem";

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
  const [plansOpen, setPlansOpen] = useState(false);
  const [plansAttention, setPlansAttention] = useState(0);
  const [businessOpen, setBusinessOpen] = useState(false);
  const [businessDue, setBusinessDue] = useState(0);

  // Plans waiting for a review or an approval show on the sidebar; a proposed plan in the chat
  // opens the Plans window from its card.
  useEffect(() => {
    const check = () => {
      void api
        .plans()
        .then((plans) => setPlansAttention(needsAttention(plans)))
        .catch(() => undefined);
      void api
        .prospects({ due: true })
        .then((due) => setBusinessDue(due.length))
        .catch(() => undefined);
    };
    check();
    const timer = window.setInterval(check, 10000);
    const open = () => setPlansOpen(true);
    window.addEventListener(OPEN_PLANS_EVENT, open);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener(OPEN_PLANS_EVENT, open);
    };
  }, []);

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
    ? "The backend is unreachable"
    : !activeModel
      ? system.modelsLoading
        ? "Loading models…"
        : "No model available — is Ollama running?"
      : undefined;

  // Files attached in one kind of chat do not exist in the other: an incognito chat's files live
  // only inside it, and it cannot use the Library's.
  const incognitoId = chat.incognitoId;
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
        chat.setError(e instanceof Error ? e.message : String(e));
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

  async function confirmDelete() {
    if (!pendingDelete) return;
    setDeleting(true);
    try {
      await chat.deleteConversation(pendingDelete.id);
      setPendingDelete(null);
    } catch (e) {
      chat.setError(e instanceof Error ? e.message : String(e));
      setPendingDelete(null);
    } finally {
      setDeleting(false);
    }
  }

  const sidebar = (
    <Sidebar
      conversations={chat.conversations}
      listState={chat.listState}
      activeId={chat.activeId}
      streamingId={chat.streamingId}
      health={health}
      onNew={() => {
        setBusinessOpen(false);
        chat.newConversation();
        setDrawerOpen(false);
        document.getElementById("composer")?.focus();
      }}
      incognito={incognitoId !== null}
      onIncognito={() => {
        setBusinessOpen(false);
        void chat.startIncognito();
        setDrawerOpen(false);
        document.getElementById("composer")?.focus();
      }}
      onBusiness={() => {
        setBusinessOpen(true);
        setDrawerOpen(false);
      }}
      businessDue={businessDue}
      onPlans={() => {
        setPlansOpen(true);
        setDrawerOpen(false);
      }}
      plansAttention={plansAttention}
      onOpen={(id) => {
        setBusinessOpen(false);
        void chat.openConversation(id);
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

  return (
    <FileUrlContext.Provider value={fileUrl}>
      <div className="flex h-full">
        <div className="hidden md:block">{sidebar}</div>

        {drawerOpen && (
          <div className="fixed inset-0 z-40 md:hidden">
            <div
              className="absolute inset-0 bg-black/60"
              onClick={() => setDrawerOpen(false)}
            />
            <div className="relative h-full w-72">
              {sidebar}
              <button
                type="button"
                className="icon-btn absolute top-3 -right-11 bg-ash"
                onClick={() => setDrawerOpen(false)}
                aria-label="Close menu"
              >
                <CloseIcon />
              </button>
            </div>
          </div>
        )}

        <main className="flex min-w-0 flex-1 flex-col">
          <header className="flex h-14 shrink-0 items-center gap-3 border-b border-line px-3 sm:px-5">
            <button
              type="button"
              className="icon-btn md:hidden"
              onClick={() => setDrawerOpen(true)}
              aria-label="Open menu"
            >
              <MenuIcon size={18} />
            </button>
            {businessOpen ? (
              <>
                <h2 className="min-w-0 flex-1 truncate font-serif text-base text-parchment">Business</h2>
                <button type="button" className="btn-ghost py-1 text-sm" onClick={() => setBusinessOpen(false)}>
                  Back to chat
                </button>
              </>
            ) : (
            <>
            <h2 className="flex min-w-0 flex-1 items-center gap-2 truncate font-serif text-base text-parchment">
              {incognitoId && (
                <MaskIcon size={18} className="shrink-0 text-bronze" />
              )}
              {chat.activeConversation?.title ?? "New conversation"}
            </h2>
            <ModelSelector
              models={models}
              value={selectedModel}
              onChange={setSelectedModel}
              loading={system.modelsLoading}
              error={system.modelsError}
              disabled={chat.isStreaming}
            />
            </>
            )}
          </header>

          {businessOpen ? (
            <BusinessPage onClose={() => setBusinessOpen(false)} />
          ) : (
          <>

          {incognitoId && (
            <div
              role="note"
              className="border-b border-bronze/30 bg-bronze/10 px-5 py-2 text-sm text-parchment"
            >
              Incognito — nothing is saved. This chat, your attachments and any
              images it makes are deleted when you leave it.
            </div>
          )}

          {system.backendDown && (
            <div
              role="alert"
              className="flex items-center justify-between gap-3 border-b border-terracotta/40 bg-terracotta/10 px-5 py-2 text-sm text-terracotta"
            >
              <span>
                The Logos backend is unreachable. Start it with start.ps1, then
                retry.
              </span>
              <button
                type="button"
                className="btn-ghost py-1"
                onClick={() => void system.refreshAll()}
              >
                Retry
              </button>
            </div>
          )}
          {!system.backendDown && system.modelsError && (
            <div
              role="alert"
              className="border-b border-amber/40 bg-amber/10 px-5 py-2 text-sm text-amber"
            >
              {system.modelsError}
            </div>
          )}

          <ChatView
            incognito={incognitoId !== null}
            conversationId={chat.activeId}
            messages={chat.messages}
            summaries={chat.summaries}
            loading={chat.loading}
            live={
              chat.streamingId !== null && chat.streamingId === chat.activeId
            }
            approvals={chat.approvals}
            deciding={chat.deciding}
            onDecide={chat.decide}
          />

          {chat.notice && (
            <div className="mx-auto w-full max-w-3xl px-4 sm:px-6">
              <div
                role="status"
                className="mb-2 flex items-start justify-between gap-3 rounded-md border border-line bg-ash px-3 py-2 text-sm text-parchment"
              >
                <span>{chat.notice}</span>
                <button
                  type="button"
                  className="shrink-0 text-muted hover:text-ivory"
                  onClick={() => chat.setNotice(null)}
                  aria-label="Dismiss notice"
                >
                  <CloseIcon size={14} />
                </button>
              </div>
            </div>
          )}

          {chat.error && (
            <div className="mx-auto w-full max-w-3xl px-4 sm:px-6">
              <div
                role="alert"
                className="mb-2 flex items-start justify-between gap-3 rounded-md border border-terracotta/50 bg-terracotta/10 px-3 py-2 text-sm text-terracotta"
              >
                <span>{chat.error}</span>
                <button
                  type="button"
                  className="shrink-0 text-terracotta/80 hover:text-terracotta"
                  onClick={() => chat.setError(null)}
                  aria-label="Dismiss error"
                >
                  <CloseIcon size={14} />
                </button>
              </div>
            </div>
          )}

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
            onRemoveAttachment={(a) =>
              setDraftAttachments((current) =>
                current.filter((x) => x.id !== a.id),
              )
            }
            attaching={attaching}
          />
          </>
          )}
        </main>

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


      {plansOpen && (
        <PlansDialog
          onClose={() => {
            setPlansOpen(false);
            void api.plans().then((plans) => setPlansAttention(needsAttention(plans))).catch(() => undefined);
          }}
          onOpenConversation={(id) => void chat.openConversation(id)}
        />
      )}

      {pendingDelete && (
          <ConfirmDialog
            title="Delete conversation"
            message={
              <>
                “{pendingDelete.title}” and its {pendingDelete.message_count}{" "}
                messages will be permanently deleted. This cannot be undone.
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
