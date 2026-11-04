export default function ProcessingAnimation({ status = "processing" }) {
  return (
    <div className={`processing-robot processing-robot--${status}`} aria-hidden="true">
      <div className="processing-robot__spark processing-robot__spark--one">✦</div>
      <div className="processing-robot__spark processing-robot__spark--two">✧</div>
      <div className="processing-robot__steam processing-robot__steam--one" />
      <div className="processing-robot__steam processing-robot__steam--two" />
      <svg className="processing-robot__art" viewBox="0 0 280 210" role="img">
        <defs>
          <linearGradient id="robotShell" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stopColor="#ffffff" />
            <stop offset="1" stopColor="#c9c5ff" />
          </linearGradient>
          <linearGradient id="robotPot" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor="#bd78ff" />
            <stop offset="1" stopColor="#6527c9" />
          </linearGradient>
        </defs>
        {/* Soft work surface and pot */}
        <ellipse cx="145" cy="190" rx="112" ry="10" fill="#e9ddff" />
        <g className="processing-robot__pot">
          <path d="M167 116h91l-7 58q-2 13-15 13h-47q-13 0-15-13z" fill="url(#robotPot)" stroke="#7c36d2" strokeWidth="3" />
          <path d="M164 117q-12-1-13 8t14 9M260 117q13-1 14 8t-15 9" fill="none" stroke="#8b4be0" strokeWidth="7" strokeLinecap="round" />
          <ellipse cx="212" cy="117" rx="48" ry="10" fill="#e6caff" stroke="#9a58e8" strokeWidth="3" />
          <ellipse cx="212" cy="116" rx="39" ry="6" fill="#7d35d4" />
          <path d="M184 141h56" stroke="#d9b4ff" strokeWidth="2" opacity=".5" />
          <g className="processing-robot__pot-glow">
            <path d="M194 145h12v12h-12zM218 145h12v12h-12zM194 164h12v12h-12zM218 164h12v12h-12z" fill="none" stroke="#fff" strokeWidth="3" />
            <path d="M206 145v31M194 157h36" stroke="#fff" strokeWidth="2" opacity=".8" />
          </g>
        </g>
        {/* Robot body */}
        <path d="M73 119q0-18 19-18h58q20 0 23 20l-4 52q-2 15-17 15H91q-17 0-18-17z" fill="url(#robotShell)" stroke="#aaa4e9" strokeWidth="3" />
        <path d="M94 121h52v58H94z" fill="#7b35d1" />
        <text x="120" y="157" textAnchor="middle" fontSize="19" fontWeight="800" fill="#fff" fontFamily="Arial, sans-serif">AI</text>
        {/* Head and visor */}
        <g className="processing-robot__head">
          <path d="M78 40q0-23 25-25h55q25 2 28 26l-4 42q-3 22-25 23h-52q-23-2-26-24z" fill="url(#robotShell)" stroke="#aaa4e9" strokeWidth="3" />
          <rect x="88" y="45" width="88" height="43" rx="21" fill="#24113f" />
          <path d="M111 65q7-12 14 0M145 65q7-12 14 0" fill="none" stroke="#c7a5ff" strokeWidth="4" strokeLinecap="round" />
          <path d="M125 77q8 7 16 0" fill="none" stroke="#d8c4ff" strokeWidth="3" strokeLinecap="round" />
          <circle cx="76" cy="67" r="13" fill="#d9d5ff" stroke="#9188df" strokeWidth="3" />
          <circle cx="183" cy="67" r="13" fill="#d9d5ff" stroke="#9188df" strokeWidth="3" />
          {/* Chef hat */}
          <path d="M91 24q-9-16 7-19 8-13 22-3 12-12 24-1 17-3 19 14 11 13-4 18H99q-14 0-8-9z" fill="#fff" stroke="#d5d0f4" strokeWidth="3" />
        </g>
        {/* Left arm */}
        <path d="M83 126q-18 3-23 22l-10 18q-5 10 5 14 8 3 13-7l17-22" fill="none" stroke="#c9c5ff" strokeWidth="14" strokeLinecap="round" />
        <circle cx="53" cy="178" r="9" fill="#f8f7ff" stroke="#aaa4e9" strokeWidth="2" />
        {/* Stirring arm + spoon */}
        <g className="processing-robot__stir-arm">
          <path d="M151 119q19 3 25 17l20-17" fill="none" stroke="#c9c5ff" strokeWidth="14" strokeLinecap="round" />
          <circle cx="196" cy="119" r="8" fill="#f8f7ff" stroke="#aaa4e9" strokeWidth="2" />
          <path d="M198 118l19-37" stroke="#553080" strokeWidth="5" strokeLinecap="round" />
          <ellipse cx="219" cy="77" rx="5" ry="9" transform="rotate(25 219 77)" fill="#8e5ad8" />
        </g>
        <path d="M103 187v7M143 187v7" stroke="#817b9b" strokeWidth="5" strokeLinecap="round" />
      </svg>
      <div className="processing-robot__base-glow" />
      {status !== "processing" && (
        <div className={`processing-robot__status processing-robot__status--${status}`}>
          {status === "success" ? "✓" : "!"}
        </div>
      )}
    </div>
  );
}
