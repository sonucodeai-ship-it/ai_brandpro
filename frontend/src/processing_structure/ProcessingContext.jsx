import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";

const ProcessingActionsContext = createContext(null);
const ProcessingStateContext = createContext(null);

const DEFAULT_SHOW_DELAY_MS = 180;
const DEFAULT_SUCCESS_VISIBLE_MS = 650;
const DEFAULT_ERROR_VISIBLE_MS = 1800;
const TYPES = new Set(["ai", "normal"]);
const TERMINAL_STATUSES = new Set(["success", "error", "cancelled"]);

function normalizeType(type) {
  return TYPES.has(type) ? type : "normal";
}

function normalizeOptions(options = {}) {
  const type = normalizeType(options.type);
  return {
    ...options,
    type,
    title: options.title || (type === "ai" ? "Creating with AI" : "Loading"),
    message:
      options.message ||
      (type === "ai"
        ? "Our AI is working on your request."
        : "Please wait while we load your information."),
    showDelayMs: Number.isFinite(options.showDelayMs)
      ? Math.max(0, options.showDelayMs)
      : DEFAULT_SHOW_DELAY_MS,
  };
}

/**
 * Shared processing state. No database or backend task system is required.
 * This provider is a UI-level lifecycle manager for request/loading indicators.
 */
export function ProcessingProvider({ children }) {
  const [visibleTask, setVisibleTask] = useState(null);
  const tasksRef = useRef(new Map());
  const timersRef = useRef(new Map());
  const sequenceRef = useRef(0);
  const mountedRef = useRef(true);

  const clearTimers = useCallback((taskId) => {
    const timers = timersRef.current.get(taskId);
    if (!timers) return;

    if (timers.show) clearTimeout(timers.show);
    if (timers.dismiss) clearTimeout(timers.dismiss);
    timersRef.current.delete(taskId);
  }, []);

  const publish = useCallback((task) => {
    if (!mountedRef.current) return;
    setVisibleTask(task);
  }, []);

  const removeTask = useCallback((taskId) => {
    clearTimers(taskId);
    tasksRef.current.delete(taskId);

    if (!mountedRef.current) return;
    setVisibleTask((current) => {
      if (current?.id !== taskId) return current;
      // Prefer the most recently started task that is still active.
      const remaining = [...tasksRef.current.values()];
      return remaining.length ? remaining[remaining.length - 1] : null;
    });
  }, [clearTimers]);

  const startProcessing = useCallback((rawOptions = {}) => {
    const options = normalizeOptions(rawOptions);
    const id = `processing-${++sequenceRef.current}`;
    let settled = false;

    const task = {
      id,
      type: options.type,
      title: options.title,
      message: options.message,
      status: "processing",
      // Only actual values are shown. No fabricated percentage.
      progress: Number.isFinite(options.progress)
        ? Math.max(0, Math.min(100, options.progress))
        : null,
      progressLabel: options.progressLabel || null,
      startedAt: Date.now(),
      priority: Number.isFinite(options.priority) ? options.priority : 0,
    };

    tasksRef.current.set(id, task);

    const showTimer = setTimeout(() => {
      const current = tasksRef.current.get(id);
      if (!current || current.status !== "processing") return;

      // Foreground task selection: higher priority wins; newest wins ties.
      const candidates = [...tasksRef.current.values()].filter(
        (item) => item.status === "processing"
      );
      const selected = candidates.reduce((best, item) => {
        if (!best || item.priority > best.priority) return item;
        if (item.priority === best.priority && item.startedAt > best.startedAt) {
          return item;
        }
        return best;
      }, null);
      if (selected) publish(selected);
    }, options.showDelayMs);

    timersRef.current.set(id, { show: showTimer });

    const update = (next = {}) => {
      const current = tasksRef.current.get(id);
      if (!current || current.status !== "processing" || settled) return;

      const updated = {
        ...current,
        ...(typeof next.title === "string" ? { title: next.title } : {}),
        ...(typeof next.message === "string" ? { message: next.message } : {}),
        ...(typeof next.progressLabel === "string"
          ? { progressLabel: next.progressLabel }
          : {}),
        ...(next.progress === null
          ? { progress: null }
          : Number.isFinite(next.progress)
            ? { progress: Math.max(0, Math.min(100, next.progress)) }
            : {}),
      };
      tasksRef.current.set(id, updated);
      setVisibleTask((shown) => (shown?.id === id ? updated : shown));
    };

    const settle = (status, next = {}) => {
      if (settled || !TERMINAL_STATUSES.has(status)) return;
      settled = true;

      const current = tasksRef.current.get(id);
      if (!current) return;
      clearTimers(id);

      // Fast operations finish before the UI appears: no unnecessary flash.
      if (Date.now() - current.startedAt < options.showDelayMs) {
        tasksRef.current.delete(id);
        setVisibleTask((shown) => (shown?.id === id ? null : shown));
        return;
      }

      const updated = {
        ...current,
        status,
        title:
          next.title ||
          (status === "success"
            ? "Completed"
            : status === "cancelled"
              ? "Cancelled"
              : "Unable to complete"),
        message:
          next.message ||
          (status === "success"
            ? "Your request is ready."
            : status === "cancelled"
              ? "The operation was cancelled."
              : "Please try again."),
        progress: status === "success" ? 100 : current.progress,
        progressLabel: status === "success" ? "Complete" : current.progressLabel,
      };
      tasksRef.current.set(id, updated);
      setVisibleTask((shown) => (shown?.id === id ? updated : shown));

      const dismissAfter =
        Number.isFinite(next.dismissAfterMs) && next.dismissAfterMs >= 0
          ? next.dismissAfterMs
          : status === "success"
            ? DEFAULT_SUCCESS_VISIBLE_MS
            : DEFAULT_ERROR_VISIBLE_MS;

      const dismissTimer = setTimeout(() => removeTask(id), dismissAfter);
      timersRef.current.set(id, { dismiss: dismissTimer });
    };

    return {
      id,
      update,
      complete: (next = {}) => settle("success", next),
      fail: (next = {}) => settle("error", next),
      cancel: (next = {}) => settle("cancelled", next),
      dismiss: () => removeTask(id),
    };
  }, [clearTimers, publish, removeTask]);

  const startAI = useCallback(
    (options = {}) => startProcessing({ ...options, type: "ai" }),
    [startProcessing]
  );
  const startLoading = useCallback(
    (options = {}) => startProcessing({ ...options, type: "normal" }),
    [startProcessing]
  );

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      for (const taskId of timersRef.current.keys()) clearTimers(taskId);
      tasksRef.current.clear();
    };
  }, [clearTimers]);

  const actions = useMemo(
    () => ({ startProcessing, startAI, startLoading }),
    [startProcessing, startAI, startLoading]
  );

  return (
    <ProcessingActionsContext.Provider value={actions}>
      <ProcessingStateContext.Provider value={visibleTask}>
        {children}
      </ProcessingStateContext.Provider>
    </ProcessingActionsContext.Provider>
  );
}

export function useProcessingContext() {
  const context = useContext(ProcessingActionsContext);
  if (!context) {
    throw new Error("Processing hooks must be used inside <ProcessingProvider>.");
  }
  return context;
}

export function useVisibleProcessingTask() {
  return useContext(ProcessingStateContext);
}
