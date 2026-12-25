import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "../api/client";
import type { Approval, Attachment, Conversation, IncognitoSession, Message, ModelInfo, Summary } from "../api/types";

type MessageMap = Record<number, Message[]>;

function errorText(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

let tempIds = 0;
const nextTempId = () => --tempIds; // negative ids never collide with database ids

function placeholder(conversationId: number, role: "user" | "assistant", content: string, model?: ModelInfo): Message {
  return {
    id: nextTempId(),
    conversation_id: conversationId,
    role,
    content,
    thinking: null,
    status: role === "assistant" ? "streaming" : "complete",
    provider: model?.provider ?? null,
    model: model?.name ?? null,
    error: null,
    created_at: new Date().toISOString(),
  };
}

/** Conversations, their messages, and the streaming send/stop lifecycle. */
export function useChat() {
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [listState, setListState] = useState<"loading" | "ready" | "error">("loading");
  const [activeId, setActiveId] = useState<number | null>(null);
  const [messages, setMessages] = useState<MessageMap>({});
  const [summaries, setSummaries] = useState<Record<number, Summary[]>>({});
  // The open conversation when it is not in the list: a department's transcript.
  const [opened, setOpened] = useState<Conversation | null>(null);
  const [loadingId, setLoadingId] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [approvals, setApprovals] = useState<Record<string, Approval>>({});
  const [deciding, setDeciding] = useState<Record<string, boolean>>({});
  const [streaming, setStreaming] = useState<{ conversationId: number; controller: AbortController } | null>(null);
  const streamingRef = useRef(streaming);
  streamingRef.current = streaming;
  // The incognito chat, if one is open. Only one at a time; it ends the moment the user leaves it.
  const [incognito, setIncognito] = useState<IncognitoSession | null>(null);
  const incognitoRef = useRef(incognito);
  incognitoRef.current = incognito;

  /** End the incognito chat: stop it if it is generating, and delete everything it made. */
  const leaveIncognito = useCallback(() => {
    const session = incognitoRef.current;
    if (!session) return;
    const cid = session.conversation.id;
    if (streamingRef.current?.conversationId === cid) streamingRef.current.controller.abort();
    incognitoRef.current = null;
    setIncognito(null);
    setMessages(({ [cid]: _gone, ...rest }) => rest);
    setActiveId((current) => (current === cid ? null : current));
    // A failed request leaves nothing behind for long: the server deletes idle chats and wipes
    // all of them when it stops or starts.
    void api.endIncognito(session.id).catch(() => undefined);
  }, []);

  // Closing or reloading the window ends it too.
  useEffect(() => {
    const onHide = () => {
      const session = incognitoRef.current;
      if (session) api.endIncognitoOnClose(session.id);
    };
    window.addEventListener("pagehide", onHide);
    return () => window.removeEventListener("pagehide", onHide);
  }, []);

  const startIncognito = useCallback(async () => {
    leaveIncognito();
    setError(null);
    setNotice(null);
    try {
      const session = await api.startIncognito();
      incognitoRef.current = session;
      setIncognito(session);
      setMessages((prev) => ({ ...prev, [session.conversation.id]: [] }));
      setActiveId(session.conversation.id);
    } catch (e) {
      setError(errorText(e));
    }
  }, [leaveIncognito]);

  const refreshConversations = useCallback(async () => {
    try {
      setConversations(await api.conversations());
      setListState("ready");
    } catch {
      setListState((s) => (s === "ready" ? s : "error"));
    }
  }, []);

  useEffect(() => {
    void refreshConversations();
  }, [refreshConversations]);

  const patchMessage = useCallback((conversationId: number, id: number, fn: (m: Message) => Message) => {
    setMessages((prev) => ({
      ...prev,
      [conversationId]: (prev[conversationId] ?? []).map((m) => (m.id === id ? fn(m) : m)),
    }));
  }, []);

  const openConversation = useCallback(async (id: number) => {
    if (incognitoRef.current && incognitoRef.current.conversation.id !== id) leaveIncognito();
    setActiveId(id);
    setError(null);
    if (streamingRef.current?.conversationId === id) return; // live state is authoritative
    setLoadingId(id);
    try {
      const detail = await api.conversation(id);
      setMessages((prev) => ({ ...prev, [id]: detail.messages }));
      setSummaries((prev) => ({ ...prev, [id]: detail.summaries ?? [] }));
      setOpened(detail);
    } catch (e) {
      setError(errorText(e));
      if (e instanceof ApiError && e.status === 404) {
        setConversations((prev) => prev.filter((c) => c.id !== id));
        setActiveId(null);
      }
    } finally {
      setLoadingId((current) => (current === id ? null : current));
    }
  }, [leaveIncognito]);

  const newConversation = useCallback(() => {
    leaveIncognito();
    setActiveId(null);
    setError(null);
  }, [leaveIncognito]);

  const renameConversation = useCallback(async (id: number, title: string) => {
    try {
      const renamed = await api.renameConversation(id, title);
      setConversations((prev) => prev.map((c) => (c.id === id ? renamed : c)));
    } catch (e) {
      setError(errorText(e));
    }
  }, []);

  const deleteConversation = useCallback(async (id: number) => {
    if (streamingRef.current?.conversationId === id) streamingRef.current.controller.abort();
    await api.deleteConversation(id);
    setConversations((prev) => prev.filter((c) => c.id !== id));
    setMessages(({ [id]: _removed, ...rest }) => rest);
    setActiveId((current) => (current === id ? null : current));
  }, []);

  const stop = useCallback(() => {
    streamingRef.current?.controller.abort();
  }, []);

  /** Send a message. Resolves to false if the message was not accepted (so the draft can be restored). */
  const send = useCallback(
    async (content: string, model: ModelInfo, attachments: Attachment[] = []): Promise<boolean> => {
      if (streamingRef.current || (!content.trim() && attachments.length === 0)) return false;
      setError(null);
      setNotice(null);

      let conversationId = activeId;
      let created = false;
      if (conversationId === null) {
        try {
          const conversation = await api.createConversation();
          conversationId = conversation.id;
          created = true;
          setConversations((prev) => [conversation, ...prev]);
          setMessages((prev) => ({ ...prev, [conversation.id]: [] }));
          setActiveId(conversation.id);
        } catch (e) {
          setError(errorText(e));
          return false;
        }
      }
      const cid = conversationId;
      const incognitoId = incognitoRef.current?.conversation.id === cid ? incognitoRef.current.id : undefined;

      const user = { ...placeholder(cid, "user", content), attachments: attachments.length ? attachments : null };
      const assistant = placeholder(cid, "assistant", "", model);
      setMessages((prev) => ({ ...prev, [cid]: [...(prev[cid] ?? []), user, assistant] }));

      const controller = new AbortController();
      const session = { conversationId: cid, controller };
      streamingRef.current = session;
      setStreaming(session);

      // Token batching: apply streamed text at most once per animation frame.
      let assistantId = assistant.id;
      let started = false;
      let pendingContent = "";
      let pendingThinking = "";
      let frame = 0;
      const flush = () => {
        if (frame) cancelAnimationFrame(frame);
        frame = 0;
        if (!pendingContent && !pendingThinking) return;
        const [c, t, id] = [pendingContent, pendingThinking, assistantId];
        pendingContent = pendingThinking = "";
        patchMessage(cid, id, (m) => ({
          ...m,
          content: m.content + c,
          thinking: t ? (m.thinking ?? "") + t : m.thinking,
        }));
      };
      const schedule = () => {
        if (!frame) frame = requestAnimationFrame(flush);
      };

      try {
        const stream = api.sendMessage(
          cid,
          { content, model: model.name, provider: model.provider, attachments: attachments.map((a) => a.id) },
          controller.signal,
          incognitoId,
        );
        for await (const event of stream) {
          switch (event.type) {
            case "start": {
              started = true;
              const [tempUser, tempAssistant] = [user.id, assistant.id];
              const real = { user: event.user_message, assistant: event.assistant_message };
              if (real.assistant) assistantId = real.assistant.id;
              setMessages((prev) => ({
                ...prev,
                [cid]: (prev[cid] ?? []).map((m) =>
                  m.id === tempUser && real.user
                    ? real.user
                    : m.id === tempAssistant && real.assistant
                      ? { ...real.assistant, content: m.content, thinking: m.thinking }
                      : m,
                ),
              }));
              const conversation = event.conversation;
              if (conversation && !incognitoId) {
                setConversations((prev) => [conversation, ...prev.filter((c) => c.id !== conversation.id)]);
              }
              break;
            }
            case "thinking":
              pendingThinking += event.text;
              schedule();
              break;
            case "delta":
              pendingContent += event.text;
              schedule();
              break;
            case "tool_call": {
              // The model asked for a tool: this step's text is finished; the card shows progress.
              flush();
              const call = event.tool_call;
              patchMessage(cid, event.message_id ?? assistantId, (m) => ({
                ...m,
                status: "complete",
                tool_calls: [...(m.tool_calls ?? []), call],
              }));
              break;
            }
            case "approval_required": {
              const approval = event.approval;
              setApprovals((prev) => ({ ...prev, [approval.tool_call_id]: approval }));
              break;
            }
            case "approval_resolved": {
              const resolvedId = event.approval_id;
              setApprovals((prev) =>
                Object.fromEntries(Object.entries(prev).filter(([, a]) => a.id !== resolvedId)),
              );
              break;
            }
            case "tool_result": {
              const result = event.message;
              setMessages((prev) => ({ ...prev, [cid]: [...(prev[cid] ?? []), result] }));
              break;
            }
            case "assistant_message": {
              // The model continues with the tool results, as a new reply.
              flush();
              const next = { ...event.message, final: event.final };
              assistantId = next.id;
              setMessages((prev) => ({ ...prev, [cid]: [...(prev[cid] ?? []), next] }));
              break;
            }
            case "notice":
              setNotice(event.text);
              break;
            case "compacted":
              setSummaries((prev) => ({ ...prev, [cid]: [...(prev[cid] ?? []), event.summary] }));
              break;
            case "done": {
              flush();
              const final = event.message;
              patchMessage(cid, assistantId, (m) => final ?? { ...m, status: "complete" });
              break;
            }
            case "error": {
              flush();
              const final = event.message;
              patchMessage(cid, assistantId, (m) => final ?? { ...m, status: "error", error: event.detail });
              break;
            }
          }
        }
        return true;
      } catch (e) {
        flush();
        if (controller.signal.aborted) {
          // Stopped by the user. The server saves the partial reply as "cancelled".
          patchMessage(cid, assistantId, (m) => ({ ...m, status: "cancelled" }));
          return true;
        }
        if (!started) {
          // Rejected before streaming (e.g. model unavailable): nothing was stored.
          setMessages((prev) => ({
            ...prev,
            [cid]: (prev[cid] ?? []).filter((m) => m.id !== user.id && m.id !== assistant.id),
          }));
          setError(errorText(e));
          if (created) {
            await api.deleteConversation(cid).catch(() => undefined);
            setConversations((prev) => prev.filter((c) => c.id !== cid));
            setActiveId((current) => (current === cid ? null : current));
          }
          return false;
        }
        patchMessage(cid, assistantId, (m) => ({ ...m, status: "error", error: `Connection lost: ${errorText(e)}` }));
        return true;
      } finally {
        // Any approval still shown is void: the server treats an unanswered one as denied.
        setApprovals({});
        streamingRef.current = null;
        setStreaming(null);
        void refreshConversations();
      }
    },
    [activeId, patchMessage, refreshConversations],
  );

  /** Answer an approval request shown in the chat. */
  const decide = useCallback(async (approval: Approval, approve: boolean, remember = false) => {
    setDeciding((prev) => ({ ...prev, [approval.id]: true }));
    try {
      await api.decideApproval(approval.id, approve, remember);
    } catch (e) {
      setApprovals((prev) =>
        Object.fromEntries(Object.entries(prev).filter(([, a]) => a.id !== approval.id)),
      );
      setError(e instanceof ApiError && e.status === 404 ? "That request is no longer waiting for an answer." : errorText(e));
    } finally {
      setDeciding((prev) => Object.fromEntries(Object.entries(prev).filter(([id]) => id !== approval.id)));
    }
  }, []);

  return {
    conversations,
    listState,
    activeId,
    activeConversation:
      incognito && incognito.conversation.id === activeId
        ? incognito.conversation
        : (conversations.find((c) => c.id === activeId) ?? (opened?.id === activeId ? opened : null)),
    /** The open incognito chat's id, or null. */
    incognitoId: incognito && incognito.conversation.id === activeId ? incognito.id : null,
    startIncognito,
    messages: activeId !== null ? (messages[activeId] ?? []) : [],
    /** Where earlier messages of the open chat were condensed for the model. */
    summaries: activeId !== null ? (summaries[activeId] ?? []) : [],
    loading: loadingId !== null && loadingId === activeId,
    error,
    setError,
    streamingId: streaming?.conversationId ?? null,
    isStreaming: streaming !== null,
    refreshConversations,
    openConversation,
    newConversation,
    renameConversation,
    deleteConversation,
    send,
    stop,
    /** Pending approvals keyed by tool call id. */
    approvals,
    deciding,
    decide,
    notice,
    setNotice,
  };
}
