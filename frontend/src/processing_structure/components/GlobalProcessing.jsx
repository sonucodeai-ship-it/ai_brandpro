import { useVisibleProcessingTask } from "../ProcessingContext";
import ProcessingAnimation from "./ProcessingAnimation";
import "../styles/processing.css";

export default function GlobalProcessing() {
  const task = useVisibleProcessingTask();
  if (!task) return null;

  const isActive = task.status === "processing";
  const hasProgress = Number.isFinite(task.progress);
  const progress = hasProgress ? Math.max(0, Math.min(100, task.progress)) : null;

  return (
    <div className="global-processing" role="presentation">
      <section
        className={`global-processing__card global-processing__card--${task.type}`}
        role="status"
        aria-live="polite"
        aria-atomic="true"
        aria-busy={isActive}
      >
        <ProcessingAnimation type={task.type} />

        <div className="global-processing__copy">
          <h2 className="global-processing__title">{task.title}</h2>
          {task.message && <p className="global-processing__message">{task.message}</p>}
        </div>

        <div className="global-processing__progress-wrap">
          {hasProgress ? (
            <>
              <div className="global-processing__progress-meta">
                <span>{task.progressLabel || (isActive ? "Progress" : "Complete")}</span>
                <strong>{Math.round(progress)}%</strong>
              </div>
              <div
                className="global-processing__track"
                role="progressbar"
                aria-label="Processing progress"
                aria-valuemin={0}
                aria-valuemax={100}
                aria-valuenow={Math.round(progress)}
              >
                <span style={{ width: `${progress}%` }} />
              </div>
            </>
          ) : (
            <>
              <span className="global-processing__sr-only">
                {isActive ? "In progress" : task.status}
              </span>
              <div
                className="global-processing__track global-processing__track--indeterminate"
                role="progressbar"
                aria-label={task.type === "ai" ? "AI generation in progress" : "Loading"}
                aria-valuetext={isActive ? "In progress" : task.status}
              >
                <span />
              </div>
            </>
          )}
        </div>
      </section>
    </div>
  );
}
