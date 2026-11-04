import { useVisibleProcessingTask } from "../ProcessingContext";
import ProcessingAnimation from "./ProcessingAnimation";
import "../styles/processing.css";

export default function GlobalProcessing() {
  const task = useVisibleProcessingTask();
  if (!task) return null;

  const isProcessing = task.status === "processing";
  const progress = Math.max(0, Math.min(100, Number(task.progress) || 0));

  return (
    <div className="global-processing" role="presentation">
      <section
        className="global-processing__card"
        role="status"
        aria-live="polite"
        aria-atomic="true"
        aria-busy={isProcessing}
      >
        <ProcessingAnimation status={task.status} />
        <div className="global-processing__copy">
          <h2 className="global-processing__title">{task.title}</h2>
          <p className="global-processing__message">{task.message}</p>
        </div>
        <div className="global-processing__progress-wrap">
          <div className="global-processing__progress-meta">
            <span>{task.progressLabel || (isProcessing ? "Estimated progress" : "Complete")}</span>
            <strong>{Math.round(progress)}%</strong>
          </div>
          <div
            className="global-processing__track"
            role="progressbar"
            aria-label="Task progress"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={Math.round(progress)}
          >
            <span style={{ width: `${progress}%` }} />
          </div>
        </div>
      </section>
    </div>
  );
}
