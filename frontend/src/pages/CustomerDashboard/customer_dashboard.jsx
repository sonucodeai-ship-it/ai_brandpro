import { useEffect, useRef, useState } from "react";
import { useParams } from "react-router-dom";
import "./customer_dashboard.css";

const API_BASE_URL = String(import.meta.env.VITE_API_BASE_URL || import.meta.env.VITE_BACKEND_URL || "http://127.0.0.1:8000").replace(/\/$/, "");

function CustomerDashboard({ navigateToReview, navigateToQueryMaker }) {
  const { publicUrlId } = useParams();

  const [selectedDashboard, setSelectedDashboard] = useState(null);
  const [questions, setQuestions] = useState([]);
  const [selectedOptions, setSelectedOptions] = useState({});
  const [business, setBusiness] = useState(null);
  const [loading, setLoading] = useState(true);
  const [working, setWorking] = useState(false);
  const [error, setError] = useState("");
  const [voiceMode, setVoiceMode] = useState(false);
  const [voiceTranscript, setVoiceTranscript] = useState("");
  const [voiceStatus, setVoiceStatus] = useState("starting");
  const [voiceSupported, setVoiceSupported] = useState(true);
  const recognitionRef = useRef(null);
  const finalTranscriptRef = useRef("");
  const shouldKeepListeningRef = useRef(false);

  const loadDashboard = async (id) => {
    const response = await fetch(
      `${API_BASE_URL}/api/dashboard/public/${id}`
    );

    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || "Unable to load dashboard.");
    setSelectedDashboard(data.dashboard);
    const currentBusinessName = data.dashboard.business_name || "Your Business";
    setBusiness((current) => ({
      ...current,
      business_name: currentBusinessName,
      year_established: data.dashboard.year_established || current?.year_established,
    }));

  };

  const loadQuestions = async (id) => {
    const response = await fetch(
      `${API_BASE_URL}/api/dashboard/public/${id}/questions`
    );
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || "Unable to load questions.");
    setQuestions(data.questions || []);
  };

  useEffect(() => {
    const initialize = async () => {
      if (!publicUrlId) { setError("Invalid dashboard link."); setLoading(false); return; }
      setLoading(true); setError("");
      try { await loadDashboard(publicUrlId); await loadQuestions(publicUrlId); }
      catch (err) { console.error("Customer dashboard initialization failed:", err); setError(err.message || "Unable to load this dashboard."); }
      finally { setLoading(false); }
    };
    initialize();
  }, [publicUrlId]);

  const toggleOption = (queryId, optionText) => {
    setSelectedOptions((current) => {
      const existing = current[queryId] || [];
      return { ...current, [queryId]: existing.includes(optionText) ? existing.filter((item) => item !== optionText) : [...existing, optionText] };
    });
    setError("");
  };

  const selectedOptionCount = Object.values(selectedOptions).reduce((total, selected) => total + selected.length, 0);
 
  // Speech recognition is browser-native. It converts the customer's speech to
  // editable text without uploading raw audio to the application backend.
  const startVoiceReview = () => {
    const SpeechRecognition =
      window.SpeechRecognition || window.webkitSpeechRecognition;

    if (!SpeechRecognition) {
      setVoiceSupported(false);
      setError("Voice review is not supported in this browser. Please use Chrome or Edge, or select review options.");
      return;
    }

    setError("");
    setVoiceTranscript("");
    finalTranscriptRef.current = "";
    shouldKeepListeningRef.current = true;
    setVoiceMode(true);
    setVoiceStatus("starting");

    try {
      const recognition = new SpeechRecognition();
      recognition.lang = navigator.language || "en-IN";
      recognition.continuous = true;
      recognition.interimResults = true;

      recognition.onstart = () => setVoiceStatus("listening");
      recognition.onresult = (event) => {
        let interim = "";
        let finalized = finalTranscriptRef.current;

        for (let i = event.resultIndex; i < event.results.length; i += 1) {
          const text = event.results[i][0]?.transcript || "";
          if (event.results[i].isFinal) finalized += `${text} `;
          else interim += text;
        }

        finalTranscriptRef.current = finalized.trim();
        setVoiceTranscript(`${finalized} ${interim}`.trim());
      };

      recognition.onerror = (event) => {
        if (event.error === "not-allowed" || event.error === "service-not-allowed") {
          shouldKeepListeningRef.current = false;
          setVoiceStatus("error");
          setError("Microphone permission was denied. Please allow microphone access and try again.");
        } else if (event.error !== "no-speech" && event.error !== "aborted") {
          setVoiceStatus("error");
          setError("Voice recognition stopped unexpectedly. You can try recording again.");
        }
      };

      recognition.onend = () => {
        if (shouldKeepListeningRef.current) {
          try {
            recognition.start();
          } catch {
            // Browser may reject a quick restart; the Finish button remains available.
          }
        } else {
          setVoiceStatus("stopped");
        }
      };

      recognitionRef.current = recognition;
      recognition.start();
    } catch (err) {
      shouldKeepListeningRef.current = false;
      setVoiceMode(false);
      setVoiceStatus("error");
      setError("Unable to start voice recognition. Please check microphone access.");
      console.error("Voice review start failed:", err);
    }
  };

  const finishVoiceReview = async () => {
    shouldKeepListeningRef.current = false;

    const recognition = recognitionRef.current;
    recognitionRef.current = null;

    if (recognition) {
      recognition.onend = null;
      try {
        recognition.stop();
      } catch {
        // Recognition may already have stopped.
      }
    }

    const transcript = (finalTranscriptRef.current || voiceTranscript).trim();
    setVoiceTranscript(transcript);
    setVoiceMode(false);
    setVoiceStatus("stopped");
    setError("");

    if (!transcript) {
      setError("We couldn't detect any speech. Please try again or select review options.");
      return;
    }

    const dashboardId = selectedDashboard?.dashboard_id;
    if (!dashboardId) {
      setError("This dashboard is unavailable. Please reload and try again.");
      return;
    }

    setWorking(true);

    try {
      // Voice input uses the same review-generation endpoint, AI service,
      // persistence path, and coin authorization as questionnaire reviews.
      const response = await fetch(`${API_BASE_URL}/api/reviews/generate`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          answers: [],
          dashboard_id: dashboardId,
          regenerate_status: 0,
          recording_prompt: transcript,
        }),
      });

      const data = await response.json().catch(() => ({}));

      if (!response.ok) {
        const detail = Array.isArray(data.detail)
          ? data.detail
              .map((item) => {
                const field = Array.isArray(item.loc) ? item.loc.join(".") : "request";
                return `${field}: ${item.msg || "Invalid value"}`;
              })
              .join("; ")
          : typeof data.detail === "string"
            ? data.detail
            : data.detail
              ? JSON.stringify(data.detail)
              : `Request failed (${response.status}).`;

        console.error("Voice review API error:", {
          status: response.status,
          response: data,
        });
        throw new Error(detail);
      }

      if (!data.review) {
        throw new Error("The review service returned an empty review.");
      }

      navigateToReview({
        review: data.review,
        reviewId: data.review_id ?? null,
        answers: [],
        dashboard: selectedDashboard,
        source: "voice",
        voiceTranscript: transcript,
      });
    } catch (err) {
      console.error("Voice review generation failed:", err);
      setError(err.message || "Unable to generate the review from your recording.");
    } finally {
      setWorking(false);
    }
  };

  const cancelVoiceReview = () => {
    shouldKeepListeningRef.current = false;
    if (recognitionRef.current) {
      recognitionRef.current.onend = null;
      try { recognitionRef.current.abort(); } catch { /* already stopped */ }
      recognitionRef.current = null;
    }
    setVoiceMode(false);
    setVoiceStatus("stopped");
    setVoiceTranscript("");
    finalTranscriptRef.current = "";
    setError("");
  };

  useEffect(() => () => {
    shouldKeepListeningRef.current = false;
    if (recognitionRef.current) {
      try { recognitionRef.current.abort(); } catch { /* unmount cleanup */ }
      recognitionRef.current = null;
    }
  }, []);


  const generateReview = async () => {
    if (!questions.length) { setError("This dashboard does not have a questionnaire yet."); return; }
    const answers = questions.map((question) => ({ query_id: question.query_id, question: question.question, selected_options: selectedOptions[question.query_id] || [] }));
    if (!answers.some((answer) => answer.selected_options.length > 0)) { setError("Please select at least one option to create your review."); return; }
    setWorking(true); setError("");
    try {
      // Customer review generation is intentionally public.
      // Do not send or require the business owner's authentication token.
      const response = await fetch(
        `${API_BASE_URL}/api/reviews/generate`,
        {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
          },
          body: JSON.stringify({
            answers,
            dashboard_id: selectedDashboard?.dashboard_id || null,
            regenerate_status: 0,
          }),
        }
      );
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Unable to generate the review.");
      navigateToReview({ review: data.review, reviewId: data.review_id, answers, dashboard: selectedDashboard });
    } catch (err) { console.error("Review generation failed:", err); setError(err.message || "Unable to generate the review."); }
    finally { setWorking(false); }
  };

  return (
    <main className="dashboard-customer-page">
      <div className="dashboard-customer-background-circle dashboard-customer-circle-one" />
      <div className="dashboard-customer-background-circle dashboard-customer-circle-two" />

      <div className="dashboard-customer-container dashboard-customer-detail">
        <header className="dashboard-customer-business-header">
          <div className="dashboard-customer-business-heading">
            <div className="dashboard-customer-business-logo" aria-hidden="true">
              <svg viewBox="0 0 48 48" className="dashboard-customer-google-mark">
                <path fill="#4285F4" d="M43.6 24.5c0-1.4-.1-2.8-.4-4.1H24v7.8h11a9.4 9.4 0 0 1-4.1 6.2v5.1h6.6c3.9-3.6 6.1-8.8 6.1-15Z" />
                <path fill="#34A853" d="M24 44c5.5 0 10.1-1.8 13.5-4.9l-6.6-5.1c-1.8 1.2-4.1 2-6.9 2-5.3 0-9.8-3.6-11.4-8.4H5.8v5.3A20 20 0 0 0 24 44Z" />
                <path fill="#FBBC05" d="M12.6 27.6a12 12 0 0 1 0-7.2v-5.3H5.8a20 20 0 0 0 0 17.8l6.8-5.3Z" />
                <path fill="#EA4335" d="M24 12c3 0 5.7 1 7.8 3.1l5.8-5.8C34.1 6 29.5 4 24 4A20 20 0 0 0 5.8 15.1l6.8 5.3C14.2 15.6 18.7 12 24 12Z" />
              </svg>
            </div>

            <div className="dashboard-customer-business-title">
              <h1>
                {selectedDashboard?.business_name ||
                  business?.business_name ||
                  "Your Business"}
              </h1>
              {(selectedDashboard?.year_established || business?.year_established) && (
                <span>
                  Established {selectedDashboard?.year_established || business?.year_established}
                </span>
              )}
            </div>
          </div>

          {(selectedDashboard?.year_established || business?.year_established) && (
            <div className="dashboard-customer-established-badge">
              <span className="dashboard-customer-established-icon">✓</span>
              <div>
                <small>Serving since</small>
                <strong>
                  {selectedDashboard?.year_established || business?.year_established}
                </strong>
              </div>
            </div>
          )}
        </header>

        <section className="dashboard-customer-intro">
          <div className="dashboard-google-brand" aria-label="Google reviews">
            <svg className="dashboard-google-g" viewBox="0 0 48 48" role="img" aria-label="Google G">
              <path fill="#4285F4" d="M43.6 24.5c0-1.4-.1-2.8-.4-4.1H24v7.8h11a9.4 9.4 0 0 1-4.1 6.2v5.1h6.6c3.9-3.6 6.1-8.8 6.1-15Z" />
              <path fill="#34A853" d="M24 44c5.5 0 10.1-1.8 13.5-4.9l-6.6-5.1c-1.8 1.2-4.1 2-6.9 2-5.3 0-9.8-3.6-11.4-8.4H5.8v5.3A20 20 0 0 0 24 44Z" />
              <path fill="#FBBC05" d="M12.6 27.6a12 12 0 0 1 0-7.2v-5.3H5.8a20 20 0 0 0 0 17.8l6.8-5.3Z" />
              <path fill="#EA4335" d="M24 12c3 0 5.7 1 7.8 3.1l5.8-5.8C34.1 6 29.5 4 24 4A20 20 0 0 0 5.8 15.1l6.8 5.3C14.2 15.6 18.7 12 24 12Z" />
            </svg>
            <span>Google</span>
            <span className="dashboard-google-brand-divider">·</span>
            <span className="dashboard-google-brand-subtitle">Review</span>
          </div>
          <div className="dashboard-customer-intro-title-row">
            <h2>Share your experience</h2>
            <button
              type="button"
              className="dashboard-customer-voice-entry"
              onClick={startVoiceReview}
              disabled={working || loading}
              aria-label="Speak your review"
              title="Speak your review"
            >
              <svg viewBox="0 0 24 24" aria-hidden="true">
                <path d="M12 14.5a3.5 3.5 0 0 0 3.5-3.5V5a3.5 3.5 0 0 0-7 0v6a3.5 3.5 0 0 0 3.5 3.5Z" />
                <path d="M19 11a7 7 0 0 1-14 0M12 18v3m-4 0h8" />
              </svg>
            </button>
          </div>
          <p>Answer a few quick questions or share your experience by voice.</p>
        </section>

        {error && (
          <div className="dashboard-message error dashboard-customer-error">
            {error}
          </div>
        )}

        {loading ? (
          <section className="dashboard-empty dashboard-customer-empty" role="status">
            <div className="dashboard-empty-icon">…</div>
            <h3>Loading questions</h3>
            <p>Please wait while we prepare the questionnaire.</p>
          </section>
        ) : questions.length === 0 ? (
          <section className="dashboard-empty dashboard-customer-empty">
            <div className="dashboard-empty-icon">?</div>
            <h3>No questions available</h3>
            <p>
              Create your customer questions before generating a review.
            </p>
            <button
              type="button"
              onClick={() => navigateToQueryMaker(selectedDashboard?.dashboard_id)}
            >
              Open Query Maker
              <span>→</span>
            </button>
          </section>
        ) : (
          <section className="dashboard-customer-questions-card">
            {questions.map((question, questionIndex) => {
              const questionKey = question.query_id;
              const selected = selectedOptions[questionKey] || [];

              return (
                <div
                  className="dashboard-customer-question-section"
                  key={questionKey}
                >
                  <div className="dashboard-customer-question-heading">
                    <div className="dashboard-customer-question-number">
                      {String(questionIndex + 1).padStart(2, "0")}
                    </div>

                    <div>
                      <h3>{question.question}</h3>
                    </div>
                  </div>

                  <div className="dashboard-customer-options-grid">
                    {question.options.map((option, optionIndex) => {
                      const isSelected = selected.includes(option.text);

                      return (
                        <button
                          key={
                            option.option_id ??
                            `${questionKey}-${optionIndex}`
                          }
                          type="button"
                          className={`dashboard-customer-option-card ${
                            isSelected ? "selected" : ""
                          }`}
                          onClick={() =>
                            toggleOption(question.query_id, option.text)
                          }
                          disabled={working}
                        >
                          <span className="dashboard-customer-option-icon">
                            {isSelected ? "✓" : "+"}
                          </span>
                          <span className="dashboard-customer-option-text">
                            {option.text}
                          </span>
                          <span className="dashboard-customer-selection-check">✓</span>
                        </button>
                      );
                    })}
                  </div>

                  {questionIndex < questions.length - 1 && (
                    <div className="dashboard-customer-divider" />
                  )}
                </div>
              );
            })}

            <div className="dashboard-customer-action dashboard-customer-sticky-action">
              <button
                type="button"
                className="dashboard-customer-continue-button"
                disabled={working}
                onClick={generateReview}
              >
                <span>{working ? "Creating review…" : "Create review"}</span>
                <span className="dashboard-customer-arrow" aria-hidden="true">
                  {working ? "…" : "→"}
                </span>
              </button>
            </div>
          </section>
        )}

        {voiceMode && (
          <section
            className="dashboard-customer-voice-overlay"
            role="dialog"
            aria-modal="true"
            aria-labelledby="dashboard-customer-voice-title"
          >
            <button
              type="button"
              className="dashboard-customer-voice-close"
              onClick={cancelVoiceReview}
              aria-label="Cancel voice review"
            >×</button>
            <div className={`dashboard-customer-voice-orb ${voiceStatus === "listening" ? "is-listening" : ""}`}>
              <span className="dashboard-customer-voice-ripple" />
              <span className="dashboard-customer-voice-ripple voice-ripple-two" />
              <svg viewBox="0 0 24 24" aria-hidden="true">
                <path d="M12 14.5a3.5 3.5 0 0 0 3.5-3.5V5a3.5 3.5 0 0 0-7 0v6a3.5 3.5 0 0 0 3.5 3.5Z" />
                <path d="M19 11a7 7 0 0 1-14 0M12 18v3m-4 0h8" />
              </svg>
            </div>
            <h2 id="dashboard-customer-voice-title">
              {voiceStatus === "starting" ? "Starting microphone…" : voiceStatus === "error" ? "Microphone needs attention" : "Tell us about your experience"}
            </h2>
            <p className="dashboard-customer-voice-instruction">
              Speak naturally. Your words will appear below as we recognize them.
            </p>
            <div className="dashboard-customer-voice-transcript" aria-live="polite">
              {voiceTranscript || "Your spoken review will appear here…"}
            </div>
            <div className="dashboard-customer-voice-controls">
              <button type="button" className="dashboard-customer-voice-cancel" onClick={cancelVoiceReview}>
                Cancel
              </button>
              <button type="button" className="dashboard-customer-voice-finish" onClick={finishVoiceReview}>
                Finish Recording
              </button>
            </div>
          </section>
        )}

        <footer className="dashboard-customer-footer">
          <span className="dashboard-customer-footer-google">G</span>
          <span>Review created with Google-style review assistance</span>
        </footer>
      </div>
    </main>
  );
}

export default CustomerDashboard;
