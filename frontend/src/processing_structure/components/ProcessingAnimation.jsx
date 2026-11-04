const ASSETS = {
  ai: "/processing_robot.gif",
  normal: "/processing_normal.gif",
};

export default function ProcessingAnimation({ type = "normal" }) {
  const asset = type === "ai" ? ASSETS.ai : ASSETS.normal;
  const alt = type === "ai" ? "AI robot working" : "Loading";

  return (
    <div className={`processing-visual processing-visual--${type}`} aria-hidden="true">
      <img
        className="processing-visual__gif"
        src={asset}
        alt={alt}
        draggable="false"
        loading="eager"
      />
    </div>
  );
}
