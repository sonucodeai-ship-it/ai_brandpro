import { useCallback } from "react";
import { useProcessingContext } from "../ProcessingContext";

/**
 * Shared API for AI generation and ordinary data loading.
 *
 * processing.startAI(options)       -> AI robot GIF
 * processing.startLoading(options)  -> normal loading GIF
 * processing.runAI(options, fn)     -> auto complete/fail
 * processing.runLoading(options, fn) -> auto complete/fail
 *
 * `start` remains an alias for startAI to keep existing AI consumers compatible.
 */
export default function useProcessing() {
  const { startProcessing, startAI, startLoading } = useProcessingContext();

  const runWith = useCallback(
    async (starter, options = {}, operation) => {
      if (typeof operation !== "function") {
        throw new TypeError("processing.run requires an async operation function.");
      }

      const task = starter(options);
      try {
        const result = await operation(task);
        task.complete(options.success || {});
        return result;
      } catch (error) {
        task.fail({
          title: options.errorTitle || "Unable to complete this request",
          message: options.errorMessage || error?.message || "Please try again.",
        });
        throw error;
      }
    },
    []
  );

  const runAI = useCallback(
    (options, operation) => runWith(startAI, options, operation),
    [runWith, startAI]
  );

  const runLoading = useCallback(
    (options, operation) => runWith(startLoading, options, operation),
    [runWith, startLoading]
  );

  const start = useCallback(
    (options = {}) =>
      options.type === "normal"
        ? startLoading(options)
        : startAI(options),
    [startAI, startLoading]
  );

  const run = useCallback(
    (options, operation) =>
      options?.type === "normal"
        ? runLoading(options, operation)
        : runAI(options, operation),
    [runAI, runLoading]
  );

  return {
    start,
    startAI,
    startLoading,
    run,
    runAI,
    runLoading,
  };
}
