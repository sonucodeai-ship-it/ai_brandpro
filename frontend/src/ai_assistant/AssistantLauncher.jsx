import { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { assistantApi } from "./assistant_api";
import "./assistant_launcher.css";

const MAX_MESSAGE_LENGTH = 10000;
const INPUT_SAMPLE_RATE = 16000;
const OUTPUT_SAMPLE_RATE = 24000;

function SparklesIcon({ className = "" }) {
  return (
    <svg className={className} viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path d="M12 2.8 14.15 9.1 20.5 11.2 14.15 13.35 12 19.7 9.85 13.35 3.5 11.2 9.85 9.1 12 2.8Z" stroke="currentColor" strokeWidth="1.7" strokeLinejoin="round" />
      <path d="m19.1 15.6.85 2.45 2.45.85-2.45.85-.85 2.45-.85-2.45-2.45-.85 2.45-.85.85-2.45Z" fill="currentColor" />
      <path d="m5.1 2.1.65 1.85 1.85.65-1.85.65-.65 1.85-.65-1.85L2.6 4.6l1.85-.65.65-1.85Z" fill="currentColor" />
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

function MicIcon({ muted = false }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <rect x="9" y="3" width="6" height="12" rx="3" stroke="currentColor" strokeWidth="1.8" />
      <path d="M5.5 11.5a6.5 6.5 0 0 0 13 0M12 18v3m-4 0h8" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
      {muted && <path d="m4 4 16 16" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />}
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

function formatConversationDate(value) {
  if (!value) return "";
  const normalized = String(value).includes("T") ? String(value) : String(value).replace(" ", "T");
  const parsed = new Date(normalized);
  if (Number.isNaN(parsed.getTime())) return "";
  return parsed.toLocaleDateString("en-IN", { day: "2-digit", month: "short" });
}

function timestampValue(value) {
  if (!value) return Number.POSITIVE_INFINITY;
  const raw = String(value);
  const normalized = raw.includes("T") ? raw : raw.replace(" ", "T");
  // MySQL datetimes from the backend are UTC but do not always include a zone.
  const hasTimezone = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(normalized);
  const parsed = Date.parse(hasTimezone ? normalized : `${normalized}Z`);
  return Number.isNaN(parsed) ? Number.POSITIVE_INFINITY : parsed;
}

function formatToolActivity(toolName) {
  const tool = String(toolName || "").toLowerCase();
  if (tool.includes("email") || tool.includes("campaign")) return "Preparing your email campaign…";
  if (tool.includes("contact") || tool.includes("group")) return "Working on your contacts…";
  if (tool.includes("business") || tool.includes("profile")) return "Updating your business information…";
  if (tool.includes("review")) return "Working on your reviews…";
  return "ROMA is working on your request…";
}

/**
 * Keep approval previews inside the conversation timeline.
 * An action is placed after the user message for the turn that created it
 * and before the assistant's response. This also handles voice turns, whose
 * transcripts are persisted only after Gemini finishes the turn.
 */
function buildConversationTimeline(messages, pendingActions, conversationId) {
  const messageItems = (Array.isArray(messages) ? messages : [])
    .map((message, originalIndex) => ({
      type: "message",
      message,
      originalIndex,
      timestamp: timestampValue(message.created_at),
    }))
    .sort((a, b) => (a.timestamp - b.timestamp) || (a.originalIndex - b.originalIndex));

  const actionItems = (Array.isArray(pendingActions) ? pendingActions : [])
    .filter((action) => action?.conversation_id === conversationId)
    .map((action, originalIndex) => ({
      type: "action",
      action,
      originalIndex,
      timestamp: timestampValue(action.created_at),
    }))
    .sort((a, b) => (a.timestamp - b.timestamp) || (a.originalIndex - b.originalIndex));

  const insertions = new Map();
  for (const entry of actionItems) {
    let assistantIndex = -1;
    for (let index = 0; index < messageItems.length; index += 1) {
      const candidate = messageItems[index];
      if (candidate.message?.role === "assistant" && candidate.timestamp >= entry.timestamp) {
        assistantIndex = index;
        break;
      }
    }

    // If a timestamp is missing, attach the card to the latest assistant turn.
    if (assistantIndex < 0 && messageItems.length) {
      for (let index = messageItems.length - 1; index >= 0; index -= 1) {
        if (messageItems[index].message?.role === "assistant") {
          assistantIndex = index;
          break;
        }
      }
    }

    let precedingUserIndex = -1;
    if (assistantIndex >= 0) {
      for (let index = 0; index < assistantIndex; index += 1) {
        if (messageItems[index].message?.role === "user") precedingUserIndex = index;
      }
    }

    const insertAt = precedingUserIndex >= 0
      ? precedingUserIndex + 1
      : assistantIndex >= 0
        ? assistantIndex
        : messageItems.length;
    const bucket = insertions.get(insertAt) || [];
    bucket.push(entry);
    insertions.set(insertAt, bucket);
  }

  const timeline = [];
  for (let index = 0; index <= messageItems.length; index += 1) {
    const before = insertions.get(index) || [];
    timeline.push(...before);
    if (index < messageItems.length) timeline.push(messageItems[index]);
  }
  return timeline;
}

function floatToPcm16(input, inputRate) {
  const ratio = inputRate / INPUT_SAMPLE_RATE;
  const outputLength = Math.max(1, Math.floor(input.length / ratio));
  const output = new Int16Array(outputLength);
  for (let index = 0; index < outputLength; index += 1) {
    const sourcePosition = index * ratio;
    const leftIndex = Math.min(Math.floor(sourcePosition), input.length - 1);
    const rightIndex = Math.min(leftIndex + 1, input.length - 1);
    const fraction = sourcePosition - leftIndex;
    const sample = input[leftIndex] * (1 - fraction) + input[rightIndex] * fraction;
    const clamped = Math.max(-1, Math.min(1, sample));
    output[index] = clamped < 0 ? clamped * 0x8000 : clamped * 0x7fff;
  }
  return output;
}

function statusCopy(status, muted) {
  if (status === "connecting") return ["Connecting to ROMA…", "Starting your secure live voice session."];
  if (status === "speaking") return ["ROMA is speaking", "You can interrupt naturally whenever you want."];
  if (status === "working") return ["ROMA is working on it", "Checking your AI BrandPlus workspace."];
  if (status === "listening" && muted) return ["Microphone paused", "Unmute when you are ready to continue."];
  if (status === "listening") return ["I’m listening", "Speak naturally. You do not need to press Send."];
  return ["Voice session is paused", "Reconnect to continue talking with ROMA."];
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
  const [voiceStatus, setVoiceStatus] = useState("disconnected");
  const [voiceMuted, setVoiceMuted] = useState(false);
  const [showTextComposer, setShowTextComposer] = useState(false);
  const [liveUserTranscript, setLiveUserTranscript] = useState("");
  const [liveAssistantTranscript, setLiveAssistantTranscript] = useState("");
  const [liveActivity, setLiveActivity] = useState("");

  const triggerRef = useRef(null);
  const panelRef = useRef(null);
  const textareaRef = useRef(null);
  const scrollRef = useRef(null);
  const isMountedRef = useRef(true);
  const voiceSocketRef = useRef(null);
  const voiceStreamRef = useRef(null);
  const micAudioContextRef = useRef(null);
  const outputAudioContextRef = useRef(null);
  const micSourceRef = useRef(null);
  const micProcessorRef = useRef(null);
  const micSilentGainRef = useRef(null);
  const playingSourcesRef = useRef(new Set());
  const nextAudioStartRef = useRef(0);
  const voiceStartLockRef = useRef(false);
  const voiceClosingRef = useRef(false);
  const voiceMutedRef = useRef(false);
  const transcriptBufferRef = useRef({ user: "", assistant: "" });
  const loadConversationsRef = useRef(null);

  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
      voiceClosingRef.current = true;
      try { voiceSocketRef.current?.close(1000, "Component unmounted"); } catch { /* already closed */ }
      voiceStreamRef.current?.getTracks?.().forEach((track) => track.stop());
      try { micProcessorRef.current?.disconnect(); } catch { /* already disconnected */ }
      try { micSourceRef.current?.disconnect(); } catch { /* already disconnected */ }
      try { micSilentGainRef.current?.disconnect(); } catch { /* already disconnected */ }
      try { micAudioContextRef.current?.close(); } catch { /* already closed */ }
      try { outputAudioContextRef.current?.close(); } catch { /* already closed */ }
      for (const source of playingSourcesRef.current) {
        try { source.stop(); } catch { /* already stopped */ }
      }
    };
  }, []);

  const assistantName = assistantStatus?.assistant_name || "ROMA";
  const conversationTimeline = buildConversationTimeline(messages, pendingActions, conversationId);

  const stopPlayback = useCallback(() => {
    for (const source of playingSourcesRef.current) {
      try { source.stop(); } catch { /* Audio may have ended naturally. */ }
    }
    playingSourcesRef.current.clear();
    nextAudioStartRef.current = 0;
  }, []);

  const releaseVoiceMedia = useCallback(() => {
    if (micProcessorRef.current) {
      if ("onaudioprocess" in micProcessorRef.current) micProcessorRef.current.onaudioprocess = null;
      if (micProcessorRef.current.port) {
        micProcessorRef.current.port.onmessage = null;
        try { micProcessorRef.current.port.close(); } catch { /* already closed */ }
      }
      try { micProcessorRef.current.disconnect(); } catch { /* already disconnected */ }
      micProcessorRef.current = null;
    }
    try { micSourceRef.current?.disconnect(); } catch { /* already disconnected */ }
    micSourceRef.current = null;
    try { micSilentGainRef.current?.disconnect(); } catch { /* already disconnected */ }
    micSilentGainRef.current = null;
    voiceStreamRef.current?.getTracks?.().forEach((track) => track.stop());
    voiceStreamRef.current = null;
    const micContext = micAudioContextRef.current;
    const outputContext = outputAudioContextRef.current;
    micAudioContextRef.current = null;
    outputAudioContextRef.current = null;
    if (micContext && micContext.state !== "closed") micContext.close().catch(() => {});
    if (outputContext && outputContext.state !== "closed") outputContext.close().catch(() => {});
    stopPlayback();
  }, [stopPlayback]);

  const stopLiveSession = useCallback(() => {
    voiceClosingRef.current = true;
    const socket = voiceSocketRef.current;
    voiceSocketRef.current = null;
    if (socket) {
      try {
        if (socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ type: "stop" }));
        socket.close(1000, "Voice session ended by user");
      } catch { /* socket already closed */ }
    }
    releaseVoiceMedia();
    voiceStartLockRef.current = false;
    transcriptBufferRef.current = { user: "", assistant: "" };
    setLiveActivity("");
    if (isMountedRef.current) {
      setVoiceStatus("disconnected");
      setVoiceMuted(false);
      setLiveUserTranscript("");
      setLiveAssistantTranscript("");
    }
  }, [releaseVoiceMedia]);

  const playAudioChunk = useCallback(async (arrayBuffer) => {
    const audioContext = outputAudioContextRef.current;
    if (!audioContext || !arrayBuffer || arrayBuffer.byteLength < 2) return;
    if (audioContext.state === "suspended") {
      try { await audioContext.resume(); } catch { /* Autoplay policy may block until the next user gesture. */ }
    }
    if (audioContext.state !== "running") return;
    const pcm = new Int16Array(arrayBuffer);
    const audioBuffer = audioContext.createBuffer(1, pcm.length, OUTPUT_SAMPLE_RATE);
    const channel = audioBuffer.getChannelData(0);
    for (let index = 0; index < pcm.length; index += 1) {
      channel[index] = pcm[index] / (pcm[index] < 0 ? 32768 : 32767);
    }
    const source = audioContext.createBufferSource();
    source.buffer = audioBuffer;
    source.connect(audioContext.destination);
    source.onended = () => playingSourcesRef.current.delete(source);
    const startAt = Math.max(audioContext.currentTime + 0.025, nextAudioStartRef.current);
    nextAudioStartRef.current = startAt + audioBuffer.duration;
    playingSourcesRef.current.add(source);
    source.start(startAt);
  }, []);

  const startLiveSession = useCallback(async (requestedConversationId = conversationId) => {
    if (voiceStartLockRef.current || voiceSocketRef.current) return;
    voiceStartLockRef.current = true;
    voiceClosingRef.current = false;
    setError("");
    setVoiceStatus("connecting");
    setLiveActivity("");
    setVoiceMuted(false);
    voiceMutedRef.current = false;

    let stream = null;
    try {
      if (!navigator.mediaDevices?.getUserMedia) {
        throw new Error("Live microphone access is unavailable. Open AI BrandPlus over HTTPS and use a supported browser.");
      }
      const AudioContextClass = window.AudioContext || window.webkitAudioContext;
      if (!AudioContextClass) throw new Error("This browser does not support live audio playback.");

      // Ask for microphone access immediately from the user's click gesture.
      stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          channelCount: 1,
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });
      voiceStreamRef.current = stream;

      let micContext;
      try { micContext = new AudioContextClass({ sampleRate: INPUT_SAMPLE_RATE }); }
      catch { micContext = new AudioContextClass(); }
      const outputContext = new AudioContextClass({ sampleRate: OUTPUT_SAMPLE_RATE });
      micAudioContextRef.current = micContext;
      outputAudioContextRef.current = outputContext;
      await Promise.all([micContext.resume(), outputContext.resume()]);

      const ticketResult = await assistantApi.createVoiceSessionTicket(requestedConversationId || null);
      if (!ticketResult?.ticket || !ticketResult?.conversation_id) {
        throw new Error("The server did not create a valid ROMA voice session.");
      }
      setConversationId(ticketResult.conversation_id);

      const socket = assistantApi.openVoiceSocket(ticketResult.ticket);
      socket.binaryType = "arraybuffer";
      voiceSocketRef.current = socket;

      socket.onmessage = async (event) => {
        if (event.data instanceof ArrayBuffer) {
          setVoiceStatus("speaking");
          await playAudioChunk(event.data);
          return;
        }
        if (event.data instanceof Blob) {
          setVoiceStatus("speaking");
          await playAudioChunk(await event.data.arrayBuffer());
          return;
        }
        let payload;
        try { payload = JSON.parse(String(event.data)); }
        catch { return; }

        if (payload.type === "ready") {
          setConversationId(payload.conversation_id || ticketResult.conversation_id);
          setVoiceStatus("listening");
          return;
        }
        if (payload.type === "transcript_delta") {
          const role = payload.role === "user" ? "user" : "assistant";
          const value = String(payload.text || "");
          if (!value) return;
          transcriptBufferRef.current[role] += value;
          if (role === "user") setLiveUserTranscript((current) => current + value);
          else setLiveAssistantTranscript((current) => current + value);
          return;
        }
        if (payload.type === "turn_complete") {
          const userText = String(payload.user_text || transcriptBufferRef.current.user || "").trim();
          const assistantText = String(payload.assistant_text || transcriptBufferRef.current.assistant || "").trim();
          const createdAt = new Date().toISOString();
          setMessages((items) => [
            ...items,
            ...(userText ? [{ local_id: `voice-user-${Date.now()}`, role: "user", content: userText, status: "completed", created_at: createdAt }] : []),
            ...(assistantText ? [{ local_id: `voice-assistant-${Date.now()}`, role: "assistant", content: assistantText, status: "completed", created_at: createdAt }] : []),
          ]);
          transcriptBufferRef.current = { user: "", assistant: "" };
          setLiveUserTranscript("");
          setLiveAssistantTranscript("");
          setLiveActivity("");
          setVoiceStatus("listening");
          assistantApi.getPendingActions(ticketResult.conversation_id)
            .then((result) => setPendingActions(Array.isArray(result?.actions) ? result.actions : []))
            .catch(() => {});
          loadConversationsRef.current?.();
          return;
        }
        if (payload.type === "pending_actions") {
          setPendingActions(Array.isArray(payload.actions) ? payload.actions : []);
          return;
        }
        if (payload.type === "tool_status") {
          setVoiceStatus("working");
          setLiveActivity(formatToolActivity(payload.tool));
          return;
        }
        if (payload.type === "speaking") {
          setVoiceStatus("speaking");
          return;
        }
        if (payload.type === "listening") {
          setVoiceStatus("listening");
          return;
        }
        if (payload.type === "interrupted") {
          stopPlayback();
          setVoiceStatus("listening");
          return;
        }
        if (["session_timeout", "session_reconnect", "error"].includes(payload.type)) {
          const message = payload.message || "The live voice session ended. Reconnect to continue.";
          stopLiveSession();
          setError(message);
        }
      };

      const socketOpened = new Promise((resolve, reject) => {
        const timeoutId = window.setTimeout(() => reject(new Error("ROMA voice connection timed out. Please try again.")), 15000);
        socket.onopen = () => { window.clearTimeout(timeoutId); resolve(); };
        socket.onerror = () => { window.clearTimeout(timeoutId); reject(new Error("Could not connect to ROMA's live voice service.")); };
        socket.onclose = (event) => {
          window.clearTimeout(timeoutId);
          if (!voiceClosingRef.current && isMountedRef.current) {
            setVoiceStatus("disconnected");
            setLiveActivity("");
            voiceStartLockRef.current = false;
            releaseVoiceMedia();
            if (event.code !== 1000) setError("The live voice connection closed. Reconnect to continue.");
          }
          reject(new Error("The ROMA voice connection closed before it was ready."));
        };
      });
      await socketOpened;
      if (voiceClosingRef.current || socket.readyState !== WebSocket.OPEN) {
        throw new Error("The voice session was closed before it finished connecting.");
      }

      const source = micContext.createMediaStreamSource(stream);
      const silentGain = micContext.createGain();
      silentGain.gain.value = 0;
      let processor;

      if (micContext.audioWorklet && typeof window.AudioWorkletNode === "function") {
        const basePath = import.meta.env.BASE_URL || "/";
        const workletPath = `${basePath.endsWith("/") ? basePath : `${basePath}/`}roma-audio-worklet.js`;
        await micContext.audioWorklet.addModule(workletPath);
        processor = new window.AudioWorkletNode(micContext, "roma-pcm16-capture", {
          numberOfInputs: 1,
          numberOfOutputs: 1,
          outputChannelCount: [1],
        });
        processor.port.onmessage = (audioEvent) => {
          const activeSocket = voiceSocketRef.current;
          if (voiceMutedRef.current || !activeSocket || activeSocket.readyState !== WebSocket.OPEN) return;
          const pcmBuffer = audioEvent.data;
          if (pcmBuffer instanceof ArrayBuffer && pcmBuffer.byteLength > 0 && activeSocket.bufferedAmount <= 262144) activeSocket.send(pcmBuffer);
        };
      } else {
        // Compatibility fallback for browsers that do not implement AudioWorklet.
        processor = micContext.createScriptProcessor(4096, 1, 1);
        processor.onaudioprocess = (audioEvent) => {
          const activeSocket = voiceSocketRef.current;
          if (voiceMutedRef.current || !activeSocket || activeSocket.readyState !== WebSocket.OPEN) return;
          const samples = audioEvent.inputBuffer.getChannelData(0);
          const pcm = floatToPcm16(samples, micContext.sampleRate);
          // Keep fallback frames below 40 ms at 16 kHz.
          for (let offset = 0; offset < pcm.length; offset += 640) {
            if (activeSocket.bufferedAmount > 262144) break;
            activeSocket.send(pcm.subarray(offset, Math.min(offset + 640, pcm.length)));
          }
        };
      }

      source.connect(processor);
      processor.connect(silentGain);
      silentGain.connect(micContext.destination);
      micSourceRef.current = source;
      micProcessorRef.current = processor;
      micSilentGainRef.current = silentGain;
    } catch (startError) {
      voiceClosingRef.current = true;
      const socket = voiceSocketRef.current;
      voiceSocketRef.current = null;
      try { socket?.close(1000, "Voice session setup failed"); } catch { /* already closed */ }
      releaseVoiceMedia();
      voiceStartLockRef.current = false;
      setVoiceStatus("disconnected");
      setError(startError.message || "Unable to start ROMA's live voice session.");
    }
  }, [conversationId, playAudioChunk, releaseVoiceMedia, stopLiveSession, stopPlayback]);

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

  useEffect(() => {
    loadConversationsRef.current = loadConversations;
  }, [loadConversations]);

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
      if (actionResult.status === "fulfilled") setPendingActions(Array.isArray(actionResult.value?.actions) ? actionResult.value.actions : []);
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
    stopLiveSession();
    setIsOpen(false);
    setHistoryOpen(false);
    setShowTextComposer(false);
    window.requestAnimationFrame(() => triggerRef.current?.focus());
  }, [stopLiveSession]);

  useEffect(() => {
    if (!isOpen) return undefined;
    loadConversations();
    loadWorkspaceContext();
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
        event.preventDefault(); last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault(); first.focus();
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => {
      window.removeEventListener("keydown", handleKeyDown);
      document.body.style.overflow = previousOverflow;
    };
  }, [isOpen, loadConversations, loadWorkspaceContext, closePanel]);

  useEffect(() => {
    if (!scrollRef.current || historyOpen) return;
    scrollRef.current.scrollTo({
      top: scrollRef.current.scrollHeight,
      behavior: window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches ? "auto" : "smooth",
    });
  }, [messages, pendingActions, sending, historyOpen, isOpen, liveUserTranscript, liveAssistantTranscript, liveActivity]);

  const startNewConversation = () => {
    if (sending) return;
    stopLiveSession();
    setConversationId(null);
    setMessages([]);
    setLiveActivity("");
    setDraft("");
    setError("");
    setHistoryError("");
    setActionNotice("");
    setHistoryOpen(false);
    setShowTextComposer(false);
    void startLiveSession(null);
  };

  const openConversation = async (id) => {
    if (sending || openingConversationId) return;
    stopLiveSession();
    setOpeningConversationId(id);
    setHistoryError("");
    try {
      const result = await assistantApi.getConversation(id);
      setConversationId(result?.conversation?.conversation_id || id);
      setMessages(Array.isArray(result?.messages) ? result.messages : []);
      setError("");
      setHistoryOpen(false);
      setShowTextComposer(false);
      refreshPendingActions(id);
      // Start voice explicitly after the history view closes; browser permission may be requested.
      setVoiceStatus("disconnected");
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
      if (conversationId === id) {
        stopLiveSession();
        setConversationId(null);
        setMessages([]);
      }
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
    setLiveActivity("ROMA is working on your request…");
    const optimisticId = `local-${Date.now()}-${Math.random().toString(16).slice(2)}`;
    setMessages((items) => [...items, {
      local_id: optimisticId,
      role: "user",
      content: text,
      status: "pending",
      created_at: new Date().toISOString(),
    }]);
    try {
      let activeConversationId = conversationId;
      if (!activeConversationId) {
        const created = await assistantApi.createConversation(text.slice(0, 70));
        activeConversationId = created.conversation_id;
        setConversationId(activeConversationId);
      }
      const result = await assistantApi.sendMessage({ conversationId: activeConversationId, message: text });
      if (!result?.message?.content) throw new Error("ROMA returned an empty response. Please try again.");
      setConversationId(result.conversation_id || activeConversationId);
      setMessages((items) => [...items, {
        ...result.message,
        created_at: result.message.created_at || new Date().toISOString(),
        local_id: `assistant-${result.message.message_id}`,
      }]);
      if (Array.isArray(result.pending_actions)) setPendingActions(result.pending_actions);
      await refreshPendingActions(activeConversationId);
      loadConversations();
    } catch (sendError) {
      setMessages((items) => items.filter((item) => item.local_id !== optimisticId));
      setDraft(text);
      setError(sendError.message || "Unable to send your message.");
      await refreshPendingActions();
    } finally {
      setSending(false);
      setLiveActivity("");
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
      if (mode === "approve" && action.action_type === "business.update_profile") await loadWorkspaceContext();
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

  const openAssistant = () => {
    setIsOpen(true);
    setHistoryOpen(false);
    setShowTextComposer(false);
    void startLiveSession(null);
  };

  const switchToTyping = (presetText = "") => {
    stopLiveSession();
    setShowTextComposer(true);
    if (presetText) setDraft(presetText);
    window.setTimeout(() => textareaRef.current?.focus(), 80);
  };

  const switchToVoice = () => {
    setShowTextComposer(false);
    void startLiveSession(conversationId);
  };

  const toggleMute = () => {
    const next = !voiceMutedRef.current;
    voiceMutedRef.current = next;
    setVoiceMuted(next);
    if (voiceSocketRef.current?.readyState === WebSocket.OPEN) {
      setVoiceStatus("listening");
    }
  };

  const openHistory = () => {
    stopLiveSession();
    setHistoryOpen(true);
    setHistoryError("");
    loadConversations();
  };

  const [statusTitle, statusDescription] = statusCopy(voiceStatus, voiceMuted);

  const panel = isOpen ? createPortal(
    <>
      <button
        type="button"
        className="ai-assistant-backdrop"
        aria-label="Close ROMA voice panel"
        onClick={closePanel}
        tabIndex={-1}
      />
      <section
        ref={panelRef}
        id="ai-assistant-panel"
        className="ai-assistant-panel"
        role="dialog"
        aria-modal="true"
        aria-label={`${assistantName} voice assistant`}
      >
        <header className="ai-assistant-panel-header">
          <div className="ai-assistant-brand">
            <span className="ai-assistant-brand-mark"><SparklesIcon /></span>
            <span className="ai-assistant-brand-copy">
              <strong>{assistantName}</strong>
              <small>Your AI BrandPlus voice partner</small>
            </span>
          </div>
          <div className="ai-assistant-header-actions">
            <button
              type="button"
              className={`ai-assistant-icon-button ${historyOpen ? "is-active" : ""}`}
              onClick={openHistory}
              aria-label="Conversation history"
              title="Conversation history"
              disabled={sending || Boolean(openingConversationId)}
            ><HistoryIcon /></button>
            <button
              type="button"
              className="ai-assistant-icon-button"
              onClick={startNewConversation}
              aria-label="Start a new voice conversation"
              title="New conversation"
              disabled={sending || Boolean(openingConversationId)}
            ><PlusIcon /></button>
            <button type="button" className="ai-assistant-icon-button close" onClick={closePanel} aria-label="Close ROMA" title="Close">
              <CloseIcon />
            </button>
          </div>
        </header>

        {historyOpen ? (
          <div className="ai-assistant-history-view">
            <div className="ai-assistant-history-heading">
              <div><strong>Recent conversations</strong><span>Continue a previous discussion</span></div>
              <button type="button" className="ai-assistant-text-button" onClick={startNewConversation} disabled={sending}>New chat</button>
            </div>
            {historyLoading ? (
              <div className="ai-assistant-history-state" role="status">Loading conversations…</div>
            ) : historyError ? (
              <div className="ai-assistant-inline-error" role="alert"><span>{historyError}</span><button type="button" onClick={loadConversations}>Retry</button></div>
            ) : conversations.length ? (
              <div className="ai-assistant-conversation-list">
                {conversations.map((item) => (
                  <div className={`ai-assistant-conversation-item ${conversationId === item.conversation_id ? "selected" : ""}`} key={item.conversation_id}>
                    <button type="button" className="ai-assistant-conversation-open" onClick={() => openConversation(item.conversation_id)} disabled={Boolean(openingConversationId) || sending || Boolean(archivingConversationId)}>
                      <span className="ai-assistant-conversation-icon"><SparklesIcon /></span>
                      <span className="ai-assistant-conversation-copy"><strong>{item.title || "New conversation"}</strong><small>{formatConversationDate(item.last_message_at || item.updated_at || item.created_at)}</small></span>
                      {openingConversationId === item.conversation_id && <span className="ai-assistant-row-spinner" aria-label="Opening" />}
                    </button>
                    <button type="button" className="ai-assistant-conversation-archive" aria-label={`Archive ${item.title || "conversation"}`} title="Archive conversation" onClick={(event) => archiveConversation(event, item.conversation_id)} disabled={Boolean(archivingConversationId) || sending || Boolean(openingConversationId)}><ArchiveIcon /></button>
                  </div>
                ))}
              </div>
            ) : (
              <div className="ai-assistant-history-empty"><span className="ai-assistant-history-empty-icon"><HistoryIcon /></span><strong>No conversations yet</strong><span>Your voice conversations will appear here.</span></div>
            )}
          </div>
        ) : (
          <>
            {!showTextComposer && (
              <div className={`ai-assistant-live-status state-${voiceMuted ? "muted" : voiceStatus}`} aria-live="polite">
                <div className="ai-assistant-live-orb-wrap"><span className="ai-assistant-live-orb"><i /><i /><i /></span></div>
                <div className="ai-assistant-live-copy"><strong>{statusTitle}</strong><span>{statusDescription}</span></div>
                <span className={`ai-assistant-live-pill ${voiceStatus === "listening" && !voiceMuted ? "active" : ""}`}>{voiceStatus === "speaking" ? "SPEAKING" : voiceStatus === "working" ? "WORKING" : voiceStatus === "connecting" ? "CONNECTING" : voiceStatus === "listening" && !voiceMuted ? "LIVE" : "PAUSED"}</span>
              </div>
            )}

            <div className="ai-assistant-messages" ref={scrollRef} aria-live="polite" aria-relevant="additions text">
              {conversationTimeline.length === 0 && !liveUserTranscript && !liveAssistantTranscript && !liveActivity ? (
                <div className="ai-assistant-welcome">
                  <span className="ai-assistant-welcome-icon"><SparklesIcon /></span>
                  <h2>Hi, I’m {assistantName}.</h2>
                  <p>Just speak naturally. I’ll listen and reply out loud, follow your language, and help you get work done in AI BrandPlus. You never need to press Send.</p>
                  <div className="ai-assistant-voice-prompts" aria-label="Things you can say to ROMA">
                    <span>“Help me plan an email campaign.”</span>
                    <span>“What do you know about my business?”</span>
                    <span>“Challenge this idea and help me improve it.”</span>
                  </div>
                </div>
              ) : (
                <div className="ai-assistant-message-list">
                  {conversationTimeline.map((entry, index) => {
                    if (entry.type === "action") {
                      const action = entry.action;
                      const preview = action.preview || {};
                      const isEmail = action.action_type === "campaign.create_email";
                      const isContact = action.action_type === "campaign.create_contact";
                      return (
                        <div className="ai-assistant-approval-list ai-assistant-approval-timeline-item" key={`action-${action.action_id}`}>
                          <article className="ai-assistant-approval-card" aria-label="Action awaiting approval">
                            <div className="ai-assistant-approval-heading">
                              <span className="ai-assistant-approval-icon"><SparklesIcon /></span>
                              <div><strong>{preview.title || "Action requires your approval"}</strong><small>{isEmail ? "Email campaign · Not sent" : isContact ? "Contact record · Not saved" : "Workspace change · Not applied"}</small></div>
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
                              <div className="ai-assistant-approval-line" key={field}><span>{field.replaceAll("_", " ")}</span><strong>{String(change?.proposed ?? "")}</strong>{change?.current !== undefined && <small>Current: {String(change.current ?? "Not set")}</small>}</div>
                            ))}
                            {preview.warning && <p className="ai-assistant-approval-warning">{preview.warning}</p>}
                            <div className="ai-assistant-approval-actions">
                              <button type="button" onClick={() => handleApprovalAction(action, "reject")} disabled={Boolean(actionBusyId)} className="ai-assistant-reject-button">{actionBusyId === action.action_id ? "Processing…" : "Reject"}</button>
                              <button type="button" onClick={() => handleApprovalAction(action, "approve")} disabled={Boolean(actionBusyId)} className="ai-assistant-approve-button">{actionBusyId === action.action_id ? "Processing…" : isEmail ? "Approve & queue campaign" : isContact ? "Approve contact" : "Approve action"}</button>
                            </div>
                          </article>
                        </div>
                      );
                    }

                    const message = entry.message;
                    return (
                      <div className={`ai-assistant-message-row ${message.role === "user" ? "from-user" : "from-assistant"}`} key={message.message_id || message.local_id || `${message.role}-${index}`}>
                        {message.role !== "user" && <span className="ai-assistant-message-avatar"><SparklesIcon /></span>}
                        <div className="ai-assistant-message-content">
                          <div className="ai-assistant-message-bubble">{message.content}</div>
                          {message.status === "failed" && <small className="ai-assistant-message-status">This message did not complete.</small>}
                        </div>
                      </div>
                    );
                  })}
                  {liveUserTranscript && (
                    <div className="ai-assistant-message-row from-user is-live-transcript"><div className="ai-assistant-message-content"><div className="ai-assistant-message-bubble">{liveUserTranscript}</div></div></div>
                  )}
                  {liveAssistantTranscript && (
                    <div className="ai-assistant-message-row from-assistant is-live-transcript"><span className="ai-assistant-message-avatar"><SparklesIcon /></span><div className="ai-assistant-message-content"><div className="ai-assistant-message-bubble">{liveAssistantTranscript}</div></div></div>
                  )}
                  {liveActivity && (
                    <div className="ai-assistant-message-row from-assistant ai-assistant-activity-row" role="status">
                      <span className="ai-assistant-message-avatar"><SparklesIcon /></span>
                      <div className="ai-assistant-activity-bubble"><i /><span>{liveActivity}</span></div>
                    </div>
                  )}
                </div>
              )}

              <div className="ai-assistant-context-strip" aria-live="polite">
                <span className="ai-assistant-context-dot" />
                {contextLoading ? "Loading your workspace context…" : workspaceContext?.profile_configured
                  ? `Workspace connected · ${workspaceContext.account_profile?.email_id || "Signed-in account"} · ${workspaceContext.business_profile?.business_name || "Business profile"}${workspaceContext.business_profile?.business_type ? ` · ${workspaceContext.business_profile.business_type}` : ""}`
                  : workspaceContext?.account_configured
                    ? `Account connected · ${workspaceContext.account_profile?.email_id || "Signed-in account"} · Business profile not set up yet`
                    : "Workspace context is not available yet · Check your account connection"}
                {assistantStatus?.assistant?.configured_keys === 0 ? " · Gemini API key not configured" : Number.isFinite(Number(assistantStatus?.tools)) ? ` · ${assistantStatus.tools} workspace tools` : ""}
              </div>

            </div>

            {(error || actionNotice) && (
              <div className={`ai-assistant-error-banner ${actionNoticeIsSuccess && !error ? "is-success" : ""}`} role="status">
                <span>{error || actionNotice}</span>
                <button type="button" onClick={() => { setError(""); setActionNotice(""); setActionNoticeIsSuccess(false); }} aria-label="Dismiss notice">×</button>
              </div>
            )}

            {showTextComposer ? (
              <div className="ai-assistant-composer-wrap">
                <div className="ai-assistant-composer">
                  <textarea ref={textareaRef} value={draft} onChange={(event) => setDraft(event.target.value.slice(0, MAX_MESSAGE_LENGTH))} onKeyDown={handleComposerKeyDown} placeholder={`Message ${assistantName}…`} rows={2} maxLength={MAX_MESSAGE_LENGTH} disabled={sending} aria-label={`Message ${assistantName}`} />
                  <button type="button" className="ai-assistant-send-button" onClick={() => sendMessage()} disabled={!draft.trim() || sending} aria-label="Send message" title="Send message"><SendIcon /></button>
                </div>
                <div className="ai-assistant-composer-footer">
                  <button type="button" className="ai-assistant-text-button" onClick={switchToVoice} disabled={sending}>Back to live voice</button>
                  <span>Enter to send · Shift + Enter for a new line</span>
                  <span>{draft.length.toLocaleString("en-IN")}/{MAX_MESSAGE_LENGTH.toLocaleString("en-IN")}</span>
                </div>
              </div>
            ) : (
              <div className="ai-assistant-live-controls">
                {voiceStatus === "disconnected" ? (
                  <button type="button" className="ai-assistant-reconnect-button" onClick={() => startLiveSession(conversationId)} disabled={sending || voiceStartLockRef.current}><MicIcon /> Start speaking with ROMA</button>
                ) : (
                  <>
                    <button type="button" className={`ai-assistant-live-control-button ${voiceMuted ? "muted" : ""}`} onClick={toggleMute} disabled={voiceStatus === "connecting"}>
                      <MicIcon muted={voiceMuted} /><span>{voiceMuted ? "Unmute" : "Mute"}</span>
                    </button>
                    <button type="button" className="ai-assistant-live-control-button" onClick={switchToTyping}><span>Type instead</span></button>
                    <button type="button" className="ai-assistant-live-control-button end" onClick={closePanel}><span>End conversation</span></button>
                  </>
                )}
              </div>
            )}
            <div className="ai-assistant-capability-note">ROMA follows your language automatically. Speak naturally and interrupt at any time. Workspace changes and campaign sending still require your approval.</div>
          </>
        )}
      </section>
    </>,
    document.body,
  ) : null;

  const floatingLauncher = createPortal(
    <div className="ai-assistant-launcher">
      <button
        ref={triggerRef}
        type="button"
        className={`ai-assistant-trigger ${isOpen ? "is-open" : ""}`}
        onClick={() => { if (isOpen) closePanel(); else openAssistant(); }}
        aria-label={isOpen ? `Close ${assistantName}` : `Talk to ${assistantName}`}
        aria-expanded={isOpen}
        aria-haspopup="dialog"
        aria-controls="ai-assistant-panel"
        title={`Talk to ${assistantName}`}
      >
        <SparklesIcon />
        <span className="ai-assistant-trigger-label">{assistantName}</span>
      </button>
    </div>,
    document.body,
  );

  return <>{floatingLauncher}{panel}</>;
}

export default AssistantLauncher;
