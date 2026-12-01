import { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { assistantApi } from "./assistant_api";
import "./assistant_launcher.css";

const MAX_MESSAGE_LENGTH = 10000;

function SparklesIcon({ className = "" }) {
  return (
    <svg className={className} viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path d="M12 2.8 14.15 9.1 20.5 11.2 14.15 13.35 12 19.7 9.85 13.35 3.5 11.2 9.85 9.1 12 2.8Z" stroke="currentColor" strokeWidth="1.7" strokeLinejoin="round" />
      <path d="m19.1 15.6.85 2.45 2.45.85-2.45.85-.85 2.45-.85-2.45-2.45-.85 2.45-.85.85-2.45Z" fill="currentColor" />
      <path d="m5.1 2.1.65 1.85 1.85.65-1.85.65-.65 1.85-.65-1.85L2.6 4.6l1.85-.65.65-1.85Z" fill="currentColor" />
    </svg>
  );
}

function SendIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path d="M21 3 10.9 13.1" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
      <path d="m21 3-6.45 18-3.65-7.55L3 9.8 21 3Z" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

function HistoryIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path d="M3.5 11.8a8.5 8.5 0 1 0 2.4-5.9L3.5 8.2" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" />
      <path d="M3.5 3.8v4.4h4.4M12 7.5v4.8l3.1 1.8" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

function PlusIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path d="M12 5v14M5 12h14" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
    </svg>
  );
}

function CloseIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path d="m6 6 12 12M18 6 6 18" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
    </svg>
  );
}

function ArchiveIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path d="M4 7h16v13H4V7ZM3 4h18v3H3V4Z" stroke="currentColor" strokeWidth="1.6" strokeLinejoin="round" />
      <path d="M9 11h6" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
    </svg>
  );
}

function formatConversationDate(value) {
  if (!value) return "";
  const normalized = String(value).includes("T") ? String(value) : String(value).replace(" ", "T");
  const parsed = new Date(normalized);
  if (Number.isNaN(parsed.getTime())) return "";
  return parsed.toLocaleDateString("en-IN", { day: "2-digit", month: "short" });
}

function AssistantLauncher() {
  const [isOpen, setIsOpen] = useState(false);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [conversationId, setConversationId] = useState(null);
  const [messages, setMessages] = useState([]);
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");
  const [conversations, setConversations] = useState([]);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyError, setHistoryError] = useState("");
  const [openingConversationId, setOpeningConversationId] = useState(null);
  const [archivingConversationId, setArchivingConversationId] = useState(null);
  const [workspaceContext, setWorkspaceContext] = useState(null);
  const [assistantStatus, setAssistantStatus] = useState(null);
  const [pendingActions, setPendingActions] = useState([]);
  const [contextLoading, setContextLoading] = useState(false);
  const [actionBusyId, setActionBusyId] = useState(null);
  const [actionNotice, setActionNotice] = useState("");
  const [actionNoticeIsSuccess, setActionNoticeIsSuccess] = useState(false);

  const triggerRef = useRef(null);
  const panelRef = useRef(null);
  const textareaRef = useRef(null);
  const scrollRef = useRef(null);
  const isMountedRef = useRef(true);

  useEffect(() => {
    isMountedRef.current = true;
    return () => { isMountedRef.current = false; };
  }, []);

  const loadConversations = useCallback(async () => {
    setHistoryLoading(true);
    setHistoryError("");
    try {
      const rows = await assistantApi.getConversations({ limit: 40, offset: 0 });
      if (isMountedRef.current) setConversations(Array.isArray(rows) ? rows : []);
    } catch (loadError) {
      if (isMountedRef.current) setHistoryError(loadError.message || "Unable to load conversations.");
    } finally {
      if (isMountedRef.current) setHistoryLoading(false);
    }
  }, []);

  const loadWorkspaceContext = useCallback(async () => {
    setContextLoading(true);
    try {
      const [contextResult, actionResult, statusResult] = await Promise.allSettled([
        assistantApi.getContext(),
        assistantApi.getPendingActions(),
        assistantApi.getStatus(),
      ]);
      if (!isMountedRef.current) return;
      if (contextResult.status === "fulfilled") setWorkspaceContext(contextResult.value || null);
      else setActionNotice(contextResult.reason?.message || "Unable to load business information.");
      if (actionResult.status === "fulfilled") {
        setPendingActions(Array.isArray(actionResult.value?.actions) ? actionResult.value.actions : []);
      }
      if (statusResult.status === "fulfilled") setAssistantStatus(statusResult.value || null);
      else setAssistantStatus(null);
    } catch (loadError) {
      if (isMountedRef.current) setActionNotice(loadError.message || "Unable to load workspace context.");
    } finally {
      if (isMountedRef.current) setContextLoading(false);
    }
  }, []);

  const refreshPendingActions = useCallback(async (targetConversationId) => {
    try {
      const result = await assistantApi.getPendingActions(targetConversationId || undefined);
      if (isMountedRef.current) setPendingActions(Array.isArray(result?.actions) ? result.actions : []);
    } catch (loadError) {
      if (isMountedRef.current) setActionNotice(loadError.message || "Unable to refresh pending approvals.");
    }
  }, []);

  const closePanel = useCallback(() => {
    setIsOpen(false);
    setHistoryOpen(false);
    window.requestAnimationFrame(() => triggerRef.current?.focus());
  }, []);

  useEffect(() => {
    if (!isOpen) return undefined;

    loadConversations();
    loadWorkspaceContext();
    const focusTimer = window.setTimeout(() => textareaRef.current?.focus(), 120);
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";

    const handleKeyDown = (event) => {
      if (event.key === "Escape") {
        event.preventDefault();
        closePanel();
        return;
      }

      if (event.key !== "Tab" || !panelRef.current) return;
      const focusable = panelRef.current.querySelectorAll(
        'button:not([disabled]), textarea:not([disabled]), input:not([disabled]), [href], [tabindex]:not([tabindex="-1"])'
      );
      const items = Array.from(focusable).filter((item) => item.offsetParent !== null);
      if (!items.length) return;
      const first = items[0];
      const last = items[items.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    };

    window.addEventListener("keydown", handleKeyDown);
    return () => {
      window.clearTimeout(focusTimer);
      window.removeEventListener("keydown", handleKeyDown);
      document.body.style.overflow = previousOverflow;
    };
  }, [isOpen, loadConversations, loadWorkspaceContext, closePanel]);

  useEffect(() => {
    if (historyOpen || !scrollRef.current) return;
    scrollRef.current.scrollTo({
      top: scrollRef.current.scrollHeight,
      behavior: window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches ? "auto" : "smooth",
    });
  }, [messages, sending, historyOpen, isOpen]);

  const startNewConversation = () => {
    if (sending) return;
    setConversationId(null);
    setMessages([]);
    setDraft("");
    setError("");
    setHistoryError("");
    setHistoryOpen(false);
    window.setTimeout(() => textareaRef.current?.focus(), 50);
  };

  const openConversation = async (id) => {
    if (sending || openingConversationId) return;
    setOpeningConversationId(id);
    setHistoryError("");
    try {
      const result = await assistantApi.getConversation(id);
      setConversationId(result?.conversation?.conversation_id || id);
      setMessages(Array.isArray(result?.messages) ? result.messages : []);
      setError("");
      setHistoryOpen(false);
      refreshPendingActions();
    } catch (openError) {
      setHistoryError(openError.message || "Unable to open this conversation.");
    } finally {
      setOpeningConversationId(null);
    }
  };

  const archiveConversation = async (event, id) => {
    event.stopPropagation();
    if (sending || archivingConversationId) return;
    setArchivingConversationId(id);
    setHistoryError("");
    try {
      await assistantApi.archiveConversation(id);
      setConversations((items) => items.filter((item) => item.conversation_id !== id));
      if (conversationId === id) startNewConversation();
    } catch (archiveError) {
      setHistoryError(archiveError.message || "Unable to archive conversation.");
    } finally {
      setArchivingConversationId(null);
    }
  };

  const sendMessage = async (providedText) => {
    const text = String(providedText ?? draft).trim();
    if (!text || sending || text.length > MAX_MESSAGE_LENGTH) return;

    setError("");
    setDraft("");
    setSending(true);

    const optimisticId = `local-${Date.now()}-${Math.random().toString(16).slice(2)}`;
    setMessages((items) => [
      ...items,
      {
        local_id: optimisticId,
        role: "user",
        content: text,
        status: "pending",
        created_at: new Date().toISOString(),
      },
    ]);

    try {
      let activeConversationId = conversationId;
      if (!activeConversationId) {
        const created = await assistantApi.createConversation(text.slice(0, 70));
        activeConversationId = created.conversation_id;
        setConversationId(activeConversationId);
      }

      const result = await assistantApi.sendMessage({
        conversationId: activeConversationId,
        message: text,
      });

      if (!result?.message?.content) {
        throw new Error("The assistant returned an empty response. Please try again.");
      }

      setConversationId(result.conversation_id || activeConversationId);
      setMessages((items) => [
        ...items,
        { ...result.message, local_id: `assistant-${result.message.message_id}` },
      ]);
      if (Array.isArray(result.pending_actions)) setPendingActions(result.pending_actions);
      await refreshPendingActions();
      loadConversations();
    } catch (sendError) {
      setMessages((items) => items.filter((item) => item.local_id !== optimisticId));
      setDraft(text);
      setError(sendError.message || "Unable to send your message.");
      // A provider may fail after a tool prepared an approval. Refresh the approval list
      // so the user can still see and reject that durable pending action.
      await refreshPendingActions();
    } finally {
      setSending(false);
      window.setTimeout(() => textareaRef.current?.focus(), 40);
    }
  };

  const handleApprovalAction = async (action, mode) => {
    if (!action?.action_id || actionBusyId) return;
    setActionBusyId(action.action_id);
    setActionNotice("");
    setActionNoticeIsSuccess(false);
    try {
      const result = mode === "approve"
        ? await assistantApi.approveAction(action.action_id)
        : await assistantApi.rejectAction(action.action_id);
      setPendingActions((items) => items.filter((item) => item.action_id !== action.action_id));
      const confirmationText = mode === "approve"
        ? (result?.message || "The approved action completed.")
        : (result?.message || "The action was rejected. No change was made.");
      if (conversationId && conversationId === action.conversation_id) {
        setMessages((items) => [...items, {
          local_id: `action-${action.action_id}-${mode}`,
          role: "assistant",
          content: confirmationText,
          status: "completed",
          created_at: new Date().toISOString(),
        }]);
      } else {
        setActionNotice(confirmationText);
        setActionNoticeIsSuccess(true);
      }
      await refreshPendingActions();
      if (mode === "approve" && action.action_type === "business.update_profile") {
        await loadWorkspaceContext();
      }
      loadConversations();
    } catch (actionError) {
      setActionNoticeIsSuccess(false);
      setActionNotice(actionError.message || "Unable to process this approval.");
      await refreshPendingActions();
    } finally {
      setActionBusyId(null);
    }
  };

  const handleComposerKeyDown = (event) => {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent?.isComposing) {
      event.preventDefault();
      sendMessage();
    }
  };

  const panel = isOpen ? createPortal(
    <>
      <button
        type="button"
        className="ai-assistant-backdrop"
        aria-label="Close AI Assistant panel"
        onClick={closePanel}
        tabIndex={-1}
      />

      <section
        ref={panelRef}
        id="ai-assistant-panel"
        className="ai-assistant-panel"
        role="dialog"
        aria-modal="true"
        aria-label="AI Assistant"
        aria-describedby="ai-assistant-panel-description"
      >
        <header className="ai-assistant-panel-header">
          <div className="ai-assistant-brand">
            <span className="ai-assistant-brand-mark"><SparklesIcon /></span>
            <span className="ai-assistant-brand-copy">
              <strong>AI Assistant</strong>
              <small id="ai-assistant-panel-description">Your AI workspace companion</small>
            </span>
            <span className="ai-assistant-mode-badge">AGENT</span>
          </div>

          <div className="ai-assistant-header-actions">
            <button
              type="button"
              className={`ai-assistant-icon-button ${historyOpen ? "is-active" : ""}`}
              onClick={() => {
                setHistoryOpen((value) => !value);
                setHistoryError("");
                if (!historyOpen) loadConversations();
              }}
              aria-label="Conversation history"
              title="Conversation history"
              disabled={sending || Boolean(openingConversationId)}
            ><HistoryIcon /></button>
            <button
              type="button"
              className="ai-assistant-icon-button"
              onClick={startNewConversation}
              aria-label="Start a new conversation"
              title="New conversation"
              disabled={sending || Boolean(openingConversationId)}
            ><PlusIcon /></button>
            <button
              type="button"
              className="ai-assistant-icon-button close"
              onClick={closePanel}
              aria-label="Close AI Assistant"
              title="Close"
            ><CloseIcon /></button>
          </div>
        </header>

        {historyOpen ? (
          <div className="ai-assistant-history-view">
            <div className="ai-assistant-history-heading">
              <div>
                <strong>Recent conversations</strong>
                <span>Continue a previous discussion</span>
              </div>
              <button type="button" className="ai-assistant-text-button" onClick={startNewConversation} disabled={sending}>
                New chat
              </button>
            </div>

            {historyLoading ? (
              <div className="ai-assistant-history-state" role="status">Loading conversations…</div>
            ) : historyError ? (
              <div className="ai-assistant-inline-error" role="alert">
                <span>{historyError}</span>
                <button type="button" onClick={loadConversations}>Retry</button>
              </div>
            ) : conversations.length ? (
              <div className="ai-assistant-conversation-list">
                {conversations.map((item) => (
                  <div
                    className={`ai-assistant-conversation-item ${conversationId === item.conversation_id ? "selected" : ""}`}
                    key={item.conversation_id}
                  >
                    <button
                      type="button"
                      className="ai-assistant-conversation-open"
                      onClick={() => openConversation(item.conversation_id)}
                      disabled={Boolean(openingConversationId) || sending || Boolean(archivingConversationId)}
                    >
                      <span className="ai-assistant-conversation-icon"><SparklesIcon /></span>
                      <span className="ai-assistant-conversation-copy">
                        <strong>{item.title || "New conversation"}</strong>
                        <small>{formatConversationDate(item.last_message_at || item.updated_at || item.created_at)}</small>
                      </span>
                      {openingConversationId === item.conversation_id && <span className="ai-assistant-row-spinner" aria-label="Opening" />}
                    </button>
                    <button
                      type="button"
                      className="ai-assistant-conversation-archive"
                      aria-label={`Archive ${item.title || "conversation"}`}
                      title="Archive conversation"
                      onClick={(event) => archiveConversation(event, item.conversation_id)}
                      disabled={Boolean(archivingConversationId) || sending || Boolean(openingConversationId)}
                    ><ArchiveIcon /></button>
                  </div>
                ))}
              </div>
            ) : (
              <div className="ai-assistant-history-empty">
                <span className="ai-assistant-history-empty-icon"><HistoryIcon /></span>
                <strong>No conversations yet</strong>
                <span>Your conversations will appear here.</span>
              </div>
            )}
          </div>
        ) : (
          <>
            <div className="ai-assistant-messages" ref={scrollRef} aria-live="polite" aria-relevant="additions text">
              {messages.length === 0 ? (
                <div className="ai-assistant-welcome">
                  <span className="ai-assistant-welcome-icon"><SparklesIcon /></span>
                  <h2>How can I help you today?</h2>
                  <p>I can use your saved business information, look up workspace data, prepare email campaigns and perform approved actions.</p>
                  <div className="ai-assistant-suggestions">
                    {[
                      "Help me plan an email campaign",
                      "How should I organize my contacts?",
                      "What can AI BrandPlus help me with?",
                    ].map((suggestion) => (
                      <button type="button" key={suggestion} onClick={() => sendMessage(suggestion)} disabled={sending}>
                        {suggestion}<span aria-hidden="true">↗</span>
                      </button>
                    ))}
                  </div>
                </div>
              ) : (
                <div className="ai-assistant-message-list">
                  {messages.map((message, index) => (
                    <div
                      className={`ai-assistant-message-row ${message.role === "user" ? "from-user" : "from-assistant"}`}
                      key={message.message_id || message.local_id || `${message.role}-${index}`}
                    >
                      {message.role !== "user" && <span className="ai-assistant-message-avatar"><SparklesIcon /></span>}
                      <div className="ai-assistant-message-content">
                        <div className="ai-assistant-message-bubble">{message.content}</div>
                        {message.status === "failed" && <small className="ai-assistant-message-status">This message did not complete.</small>}
                      </div>
                    </div>
                  ))}
                  {sending && (
                    <div className="ai-assistant-message-row from-assistant">
                      <span className="ai-assistant-message-avatar"><SparklesIcon /></span>
                      <div className="ai-assistant-thinking" role="status" aria-label="Assistant is thinking"><i /><i /><i /></div>
                    </div>
                  )}
                </div>
              )}

              <div className="ai-assistant-context-strip" aria-live="polite">
                <span className="ai-assistant-context-dot" />
                {contextLoading ? "Loading your workspace context…" : workspaceContext?.profile_configured
                  ? `Account context loaded · ${workspaceContext.account_profile?.email_id || "Signed-in account"} · ${workspaceContext.business_profile?.business_name || "Business profile"}${workspaceContext.business_profile?.business_type ? ` · ${workspaceContext.business_profile.business_type}` : ""}`
                  : workspaceContext?.account_configured
                    ? `Account context loaded · ${workspaceContext.account_profile?.email_id || "Signed-in account"} · Business profile not set up yet`
                    : "Workspace context is not available yet · Check your account connection"}
                {assistantStatus?.assistant?.configured_keys === 0
                  ? " · Gemini API key not configured"
                  : Number.isFinite(Number(assistantStatus?.tools)) ? ` · ${assistantStatus.tools} workspace tools` : ""}
              </div>

              {pendingActions.length > 0 && (
                <div className="ai-assistant-approval-list" aria-label="Pending approvals">
                  {pendingActions.map((action) => {
                    const preview = action.preview || {};
                    const isEmail = action.action_type === "campaign.create_email";
                    const isContact = action.action_type === "campaign.create_contact";
                    return (
                      <article className="ai-assistant-approval-card" key={action.action_id}>
                        <div className="ai-assistant-approval-heading">
                          <span className="ai-assistant-approval-icon"><SparklesIcon /></span>
                          <div>
                            <strong>{preview.title || "Action requires your approval"}</strong>
                            <small>{isEmail ? "Email campaign · Not sent" : isContact ? "Contact record · Not saved" : "Workspace change · Not applied"}</small>
                          </div>
                          <span className="ai-assistant-pending-pill">Pending</span>
                        </div>
                        {preview.campaign_name && <div className="ai-assistant-approval-line"><span>Campaign</span><strong>{preview.campaign_name}</strong></div>}
                        {preview.subject && <div className="ai-assistant-approval-line"><span>Subject</span><strong>{preview.subject}</strong></div>}
                        {preview.sender_email && <div className="ai-assistant-approval-line"><span>From</span><strong>{preview.sender_name ? `${preview.sender_name} · ` : ""}{preview.sender_email}</strong></div>}
                        {preview.contact_group_name && <div className="ai-assistant-approval-line"><span>Audience</span><strong>{preview.contact_group_name}</strong></div>}
                        {preview.campaign_id && <div className="ai-assistant-approval-line"><span>Campaign ID</span><strong>{preview.campaign_id}</strong></div>}
                        {preview.current_status && <div className="ai-assistant-approval-line"><span>Current status</span><strong>{preview.current_status}</strong></div>}
                        {Number.isFinite(Number(preview.eligible_recipient_count_at_preview)) && <div className="ai-assistant-approval-line"><span>Eligible at preview</span><strong>{Number(preview.eligible_recipient_count_at_preview).toLocaleString("en-IN")}</strong></div>}
                        {preview.body_preview && <div className="ai-assistant-approval-body">{preview.body_preview}</div>}
                        {preview.group_name && <div className="ai-assistant-approval-line"><span>Group</span><strong>{preview.group_name}</strong></div>}
                        {preview.contact_name && <div className="ai-assistant-approval-line"><span>Name</span><strong>{preview.contact_name}</strong></div>}
                        {preview.email && <div className="ai-assistant-approval-line"><span>Email</span><strong>{preview.email}</strong></div>}
                        {preview.phone_number && <div className="ai-assistant-approval-line"><span>Phone</span><strong>{preview.phone_number}</strong></div>}
                        {preview.email_consent && <div className="ai-assistant-approval-line"><span>Email consent</span><strong>{preview.email_consent}</strong></div>}
                        {preview.consent_source && <div className="ai-assistant-approval-line"><span>Consent source</span><strong>{preview.consent_source}</strong></div>}
                        {preview.changes && typeof preview.changes === "object" && Object.entries(preview.changes).map(([field, change]) => (
                          <div className="ai-assistant-approval-line" key={field}>
                            <span>{field.replaceAll("_", " ")}</span>
                            <strong>{String(change?.proposed ?? "")}</strong>
                            {change?.current !== undefined && <small>Current: {String(change.current ?? "Not set")}</small>}
                          </div>
                        ))}
                        {preview.warning && <p className="ai-assistant-approval-warning">{preview.warning}</p>}
                        <div className="ai-assistant-approval-actions">
                          <button type="button" onClick={() => handleApprovalAction(action, "reject")} disabled={Boolean(actionBusyId)} className="ai-assistant-reject-button">
                            {actionBusyId === action.action_id ? "Processing…" : "Reject"}
                          </button>
                          <button type="button" onClick={() => handleApprovalAction(action, "approve")} disabled={Boolean(actionBusyId)} className="ai-assistant-approve-button">
                            {actionBusyId === action.action_id ? "Processing…" : isEmail ? "Approve & queue campaign" : isContact ? "Approve contact" : "Approve action"}
                          </button>
                        </div>
                      </article>
                    );
                  })}
                </div>
              )}
            </div>

            {(error || actionNotice) && (
              <div className={`ai-assistant-error-banner ${actionNoticeIsSuccess && !error ? "is-success" : ""}`} role="status">
                <span>{error || actionNotice}</span>
                <button type="button" onClick={() => { setError(""); setActionNotice(""); setActionNoticeIsSuccess(false); }} aria-label="Dismiss notice">×</button>
              </div>
            )}

            <div className="ai-assistant-composer-wrap">
              <div className="ai-assistant-composer">
                <textarea
                  ref={textareaRef}
                  value={draft}
                  onChange={(event) => setDraft(event.target.value.slice(0, MAX_MESSAGE_LENGTH))}
                  onKeyDown={handleComposerKeyDown}
                  placeholder="Message AI Assistant…"
                  rows={2}
                  maxLength={MAX_MESSAGE_LENGTH}
                  disabled={sending}
                  aria-label="Message AI Assistant"
                />
                <button
                  type="button"
                  className="ai-assistant-send-button"
                  onClick={() => sendMessage()}
                  disabled={!draft.trim() || sending}
                  aria-label="Send message"
                  title="Send message"
                ><SendIcon /></button>
              </div>
              <div className="ai-assistant-composer-footer">
                <span>Enter to send · Shift + Enter for a new line</span>
                <span>{draft.length.toLocaleString("en-IN")}/{MAX_MESSAGE_LENGTH.toLocaleString("en-IN")}</span>
              </div>
            </div>
            <div className="ai-assistant-capability-note">
              Connected to your account context and available workspace tools. Changes and campaign sends require your approval.
            </div>
          </>
        )}
      </section>
    </>,
    document.body,
  ) : null;

  return (
    <div className="ai-assistant-launcher">
      <button
        ref={triggerRef}
        type="button"
        className={`ai-assistant-trigger ${isOpen ? "is-open" : ""}`}
        onClick={() => setIsOpen((value) => !value)}
        aria-label={isOpen ? "Close AI Assistant" : "Open AI Assistant"}
        aria-expanded={isOpen}
        aria-haspopup="dialog"
        aria-controls="ai-assistant-panel"
        title="AI Assistant"
      >
        <SparklesIcon />
        <span className="ai-assistant-trigger-label">AI</span>
      </button>
      {panel}
    </div>
  );
}

export default AssistantLauncher;
