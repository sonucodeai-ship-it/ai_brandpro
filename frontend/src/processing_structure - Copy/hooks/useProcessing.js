import { useCallback } from "react";
import { useProcessingContext } from "../ProcessingContext";

/**
 * Shared API for all pages. Always settle the returned task on success/failure.
 */
export default function useProcessing() {
  const { startProcessing } = useProcessingContext();

  const run = useCallback(async (options, operation) => {
    const task = startProcessing(options);
    try {
      const result = await operation(task);
      task.complete(options?.success || {});
      return result;
    } catch (error) {
      task.fail({
        title: options?.errorTitle || "Unable to complete this request",
        message: options?.errorMessage || error?.message || "Please try again.",
      });
      throw error;
    }
  }, [startProcessing]);

  return { start: startProcessing, run };
}
