import {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useRef,
  useState,
} from "react";

const ProcessingActionsContext = createContext(null);
const ProcessingStateContext = createContext(null);

const SHOW_DELAY_MS = 400;
const SUCCESS_VISIBLE_MS = 900;
const ERROR_VISIBLE_MS = 2200;
const DEFAULT_STAGES = [
  { progress: 12, title: "Getting things ready", message: "Preparing the information for this task." },
  { progress: 34, title: "Working on your request", message: "The main processing is underway." },
  { progress: 59, title: "Putting everything together", message: "Organising the generated results." },
  { progress: 82, title: "Finishing the details", message: "Checking the result and preparing it for you." },
];

export function ProcessingProvider({ children }) {
  const [visibleTask, setVisibleTask] = useState(null);
  const tasksRef = useRef(new Map());
  const timersRef = useRef(new Map());
  const shownIdsRef = useRef(new Set());
  const sequenceRef = useRef(0);

  const clearTaskTimers = useCallback((id) => {
    const timers = timersRef.current.get(id);
    if (!timers) return;
    if (timers.show) clearTimeout(timers.show);
    if (timers.progress) clearInterval(timers.progress);
    if (timers.dismiss) clearTimeout(timers.dismiss);
    timersRef.current.delete(id);
  }, []);

  const removeTask = useCallback((id) => {
    clearTaskTimers(id);
    tasksRef.current.delete(id);
    shownIdsRef.current.delete(id);
    setVisibleTask((current) => {
      if (current?.id !== id) return current;
      const remaining = Array.from(tasksRef.current.values());
      return remaining.length ? remaining[remaining.length - 1] : null;
    });
  }, [clearTaskTimers]);

  const startProcessing = useCallback((options = {}) => {
    const id = `processing-${++sequenceRef.current}`;
    const stages = Array.isArray(options.stages) && options.stages.length
      ? options.stages
      : DEFAULT_STAGES;
    const stageIntervalMs = Math.max(1200, Number(options.stageIntervalMs) || 6500);

    const task = {
      id,
      title: options.title || "Working on it",
      message: options.message || "Please wait while we complete your request.",
      status: "processing",
      progress: 5,
      progressLabel: "Estimated progress",
    };
    tasksRef.current.set(id, task);

    const showTimer = setTimeout(() => {
      const current = tasksRef.current.get(id);
      if (current?.status === "processing") {
        shownIdsRef.current.add(id);
        setVisibleTask(current);
      }
    }, SHOW_DELAY_MS);

    let stageIndex = -1;
    const progressTimer = setInterval(() => {
      const current = tasksRef.current.get(id);
      if (!current || current.status !== "processing") return;
      stageIndex = Math.min(stageIndex + 1, stages.length - 1);
      const stage = stages[stageIndex];
      const updated = {
        ...current,
        title: stage.title || current.title,
        message: stage.message || current.message,
        progress: Math.max(current.progress, Math.min(92, Number(stage.progress) || 0)),
      };
      tasksRef.current.set(id, updated);
      setVisibleTask((shown) => shown?.id === id ? updated : shown);
    }, stageIntervalMs);

    timersRef.current.set(id, { show: showTimer, progress: progressTimer });
    let settled = false;

    const update = (next = {}) => {
      const current = tasksRef.current.get(id);
      if (!current || current.status !== "processing") return;
      const updated = {
        ...current,
        ...(typeof next.title === "string" ? { title: next.title } : {}),
        ...(typeof next.message === "string" ? { message: next.message } : {}),
        ...(Number.isFinite(next.progress)
          ? { progress: Math.max(current.progress, Math.min(95, Math.max(0, next.progress))) }
          : {}),
        ...(typeof next.progressLabel === "string" ? { progressLabel: next.progressLabel } : {}),
      };
      tasksRef.current.set(id, updated);
      setVisibleTask((shown) => shown?.id === id ? updated : shown);
    };

    const settle = (status, next = {}) => {
      if (settled) return;
      settled = true;
      const current = tasksRef.current.get(id);
      if (!current) return;
      clearTaskTimers(id);

      // Avoid flashing the processing UI for quick requests that finish before it appears.
      if (!shownIdsRef.current.has(id)) {
        tasksRef.current.delete(id);
        return;
      }

      const updated = {
        ...current,
        status,
        title: next.title || (status === "success" ? "All done" : "Something went wrong"),
        message: next.message || (status === "success"
          ? "Your request has been completed."
          : "We couldn't complete that request. Please try again."),
        progress: status === "success" ? 100 : current.progress,
        progressLabel: status === "success" ? "Complete" : "Estimated progress",
      };
      tasksRef.current.set(id, updated);
      setVisibleTask((shown) => shown?.id === id ? updated : shown);
      const dismissTimer = setTimeout(
        () => removeTask(id),
        status === "success" ? SUCCESS_VISIBLE_MS : ERROR_VISIBLE_MS
      );
      timersRef.current.set(id, { dismiss: dismissTimer });
    };

    return {
      id,
      update,
      complete: (next) => settle("success", next),
      fail: (next) => settle("error", next),
      dismiss: () => removeTask(id),
    };
  }, [clearTaskTimers, removeTask]);

  const actions = useMemo(() => ({ startProcessing }), [startProcessing]);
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
  if (!context) throw new Error("useProcessing must be used inside ProcessingProvider.");
  return context;
}

export function useVisibleProcessingTask() {
  return useContext(ProcessingStateContext);
}
