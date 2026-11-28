import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import "./business_info.css";
import useProcessing from "../../processing_structure/hooks/useProcessing";

const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL ||
  import.meta.env.VITE_BACKEND_URL ||
  "http://127.0.0.1:8000";

const DEMO_START_PENDING_PREFIX = "aibrandplus_demo_start_pending";

function getDemoStartPendingKey() {
  let accountId = "current-account";

  try {
    const rawUser = localStorage.getItem("auth_user");
    if (rawUser) {
      const user = JSON.parse(rawUser);
      const id =
        user?.user_id ??
        user?.id ??
        user?.user?.user_id ??
        user?.user?.id;
      if (id !== undefined && id !== null && String(id).trim()) {
        accountId = String(id).trim();
      }
    }
  } catch (error) {
    console.warn("Could not read the signed-in user for onboarding state:", error);
  }

  return `${DEMO_START_PENDING_PREFIX}:${accountId}`;
}

async function readApiResponse(response, fallbackMessage) {
  let data = {};
  try {
    data = await response.json();
  } catch {
    data = {};
  }

  if (response.status === 401) {
    const error = new Error("Your session has expired. Please sign in again.");
    error.status = 401;
    throw error;
  }

  if (!response.ok) {
    const detail = data?.detail;
    const message =
      typeof detail === "string"
        ? detail
        : Array.isArray(detail)
          ? detail.map((item) => item?.msg || String(item)).join("; ")
          : fallbackMessage;
    const error = new Error(message || fallbackMessage);
    error.status = response.status;
    throw error;
  }

  return data;
}

function BusinessInfo() {
  const navigate = useNavigate();
  const formRef = useRef(null);
  const processing = useProcessing();
  const hasSavedBusinessInfoRef = useRef(false);
  const workspaceSetupCompleteRef = useRef(false);

  const [formData, setFormData] = useState({
    owner_name: "",
    phone_number: "",
    staff_members: [],
    business_name: "",
    business_type: "",
    about_business: "",
    year_established: "",
    google_review_link: "",
    instagram_link: "",
    facebook_link: "",
  });
  const [updatedAtFormatted, setUpdatedAtFormatted] = useState("");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");

  useEffect(() => {
    let cancelled = false;

    const loadBusinessInfo = async () => {
      const token = localStorage.getItem("access_token");
      if (!token) {
        navigate("/login", { replace: true });
        return;
      }

      try {
        const response = await fetch(`${API_BASE_URL}/api/business/info`, {
          method: "GET",
          headers: { Authorization: `Bearer ${token}` },
        });

        if (response.status === 401) {
          localStorage.removeItem("access_token");
          localStorage.removeItem("auth_user");
          navigate("/login", { replace: true });
          return;
        }

        if (response.status === 404) {
          // A new account may not have a Business Info row yet.
          return;
        }

        const data = await readApiResponse(response, "Unable to load business information.");

        if (!cancelled && data.business_id) {
          hasSavedBusinessInfoRef.current = true;
          setFormData({
            owner_name: data.owner_name || "",
            phone_number: data.phone_number || "",
            staff_members: Array.isArray(data.staff_members)
              ? data.staff_members.map((staff) => ({
                  business_staff_id: staff.business_staff_id ?? null,
                  role: staff.role || "",
                  name: staff.name || "",
                }))
              : [],
            business_name: data.business_name || "",
            business_type: data.business_type || "",
            about_business: data.about_business || "",
            year_established: data.year_established ? String(data.year_established) : "",
            google_review_link: data.google_review_link || "",
            instagram_link: data.instagram_link || "",
            facebook_link: data.facebook_link || "",
          });
          setUpdatedAtFormatted(data.updated_at_formatted || "");

          // Check durable setup state on the server. This makes retry detection
          // work even after a browser change or local-storage cleanup.
          try {
            const statusResponse = await fetch(
              `${API_BASE_URL}/api/demo-start/status`,
              { headers: { Authorization: `Bearer ${token}` } }
            );
            const statusData = await readApiResponse(
              statusResponse,
              "Unable to check your starter workspace status."
            );
            workspaceSetupCompleteRef.current = statusData.complete === true;
          } catch (statusError) {
            if (statusError?.status === 401) {
              localStorage.removeItem("access_token");
              localStorage.removeItem("auth_user");
              navigate("/login", { replace: true });
              return;
            }
            // Do not block the Business Info screen. The next Save changes
            // invokes the idempotent initializer and safely checks each asset.
            workspaceSetupCompleteRef.current = false;
            console.warn("Starter workspace status check failed:", statusError);
          }
        }
      } catch (loadError) {
        console.error("Business information loading failed:", loadError);
        if (!cancelled) setError(loadError.message || "Unable to load business information.");
      } finally {
        if (!cancelled) setLoading(false);
      }
    };

    loadBusinessInfo();
    return () => {
      cancelled = true;
    };
  }, [navigate]);

  const handleChange = (event) => {
    const { name, value } = event.target;
    setFormData((current) => ({ ...current, [name]: value }));
    setError("");
    setSuccess("");
  };

  // Add an editable staff row; it is persisted when the main form is saved.
  const handleAddStaff = () => {
    setFormData((current) => ({
      ...current,
      staff_members: [...current.staff_members, {
        business_staff_id: null,
        role: "",
        name: "",
      }],
    }));
    setError("");
    setSuccess("");
  };

  const handleStaffChange = (index, field, value) => {
    setFormData((current) => ({
      ...current,
      staff_members: current.staff_members.map((staff, staffIndex) =>
        staffIndex === index ? { ...staff, [field]: value } : staff
      ),
    }));
    setError("");
    setSuccess("");
  };

  const handleRemoveStaff = (index) => {
    setFormData((current) => ({
      ...current,
      staff_members: current.staff_members.filter((_, staffIndex) => staffIndex !== index),
    }));
    setError("");
    setSuccess("");
  };

  const handleSubmit = async (event) => {
    event.preventDefault();
    if (!formRef.current?.reportValidity()) return;

    const token = localStorage.getItem("access_token");
    if (!token) {
      navigate("/login", { replace: true });
      return;
    }

    const pendingKey = getDemoStartPendingKey();
    let hasPendingSetup = false;
    try {
      hasPendingSetup = localStorage.getItem(pendingKey) === "pending";
    } catch (storageError) {
      console.warn("Could not read the onboarding retry marker:", storageError);
    }
    const shouldInitializeWorkspace =
      !hasSavedBusinessInfoRef.current ||
      hasPendingSetup ||
      !workspaceSetupCompleteRef.current;

    setSaving(true);
    setError("");
    setSuccess("");

    let businessWasSaved = false;
    let setupResult = null;

    const saveBusinessInformation = async () => {
      const response = await fetch(`${API_BASE_URL}/api/business/info`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({
          owner_name: formData.owner_name.trim(),
          phone_number: formData.phone_number.trim(),
          staff_members: formData.staff_members.map((staff) => ({
            ...(staff.business_staff_id
              ? { business_staff_id: staff.business_staff_id }
              : {}),
            role: staff.role.trim(),
            name: staff.name.trim(),
          })),
          business_name: formData.business_name.trim(),
          business_type: formData.business_type.trim(),
          about_business: formData.about_business.trim(),
          year_established: Number(formData.year_established),
          google_review_link: formData.google_review_link.trim(),
          instagram_link: formData.instagram_link.trim() || null,
          facebook_link: formData.facebook_link.trim() || null,
        }),
      });

      const data = await readApiResponse(
        response,
        "Unable to save business information."
      );

      businessWasSaved = true;
      hasSavedBusinessInfoRef.current = true;
      setUpdatedAtFormatted(data.updated_at_formatted || "");
      return data;
    };

    const initializeFirstSaveWorkspace = async () => {
      const response = await fetch(
        `${API_BASE_URL}/api/demo-start/initialize`,
        {
          method: "POST",
          headers: {
            Authorization: `Bearer ${token}`,
          },
        }
      );

      return readApiResponse(
        response,
        "Unable to create your starter dashboard, website, and QR code."
      );
    };

    try {
      if (shouldInitializeWorkspace) {
        // Persist the retry marker before the first network write. If the browser
        // closes or a later stage fails, the next Save changes resumes setup.
        try {
          localStorage.setItem(pendingKey, "pending");
        } catch (storageError) {
          console.warn("Could not persist the onboarding retry marker:", storageError);
        }

        await processing.runAI(
          {
            title: "Setting up your business workspace",
            message:
              "Saving your business information and preparing your review dashboard, website, and QR code.",
            stages: [
              {
                title: "Preparing your starter workspace",
                message:
                  "Your business profile, review dashboard, website, and QR code are being connected.",
                progress: 5,
              },
            ],
            success: {
              title: "Your workspace is ready",
              message:
                "Your review dashboard, customer website, and connected QR code are ready.",
            },
            errorTitle: "Your workspace setup is incomplete",
            errorMessage:
              "Your business information may already be saved. Select Save changes again to safely resume the setup.",
          },
          async (task) => {
            await saveBusinessInformation();

            task.update({
              title: "Adding your 50 starter coins",
              message:
                "Your one-time 50-coin welcome bonus will be credited first. The existing dashboard, website, and QR creation workflows will run next.",
              progress: 15,
            });

            setupResult = await initializeFirstSaveWorkspace();
            const setup = setupResult;

            if (!setup?.success || !setup?.dashboard?.dashboard_id ||
                !setup?.website?.website_version_id || !setup?.qr?.qr_id) {
              throw new Error(
                "The setup service did not confirm all three assets. Save changes again to resume safely."
              );
            }

            workspaceSetupCompleteRef.current = true;
            return setup;
          }
        );

        try {
          localStorage.removeItem(pendingKey);
        } catch (storageError) {
          console.warn("Could not clear the onboarding retry marker:", storageError);
        }

        const walletBalanceValue = setupResult?.wallet?.coin_balance;
        const remainingCoins =
          walletBalanceValue === null || walletBalanceValue === undefined
            ? null
            : Number(walletBalanceValue);
        const hasWalletBalance =
          remainingCoins !== null && Number.isFinite(remainingCoins);
        const starterCoins = Number(setupResult?.starter_credit?.coins || 50);
        const starterCreditMessage = setupResult?.starter_credit?.granted
          ? ` You also received ${starterCoins} free starter coins${
              hasWalletBalance
                ? `; ${remainingCoins} coins remain in your wallet after setup.`
                : "."
            }`
          : setupResult?.starter_credit?.already_granted
            ? ` Your one-time ${starterCoins}-coin welcome bonus was already applied${
                hasWalletBalance
                  ? `; your current balance is ${remainingCoins} coins.`
                  : "."
              }`
            : "";

        setSuccess(
          `Business information saved. Your review dashboard, customer website, and connected QR code are ready.${starterCreditMessage}`
        );
      } else {
        await saveBusinessInformation();
        setSuccess("Business information saved successfully.");
      }
    } catch (saveError) {
      console.error("Business information save/setup failed:", saveError);

      if (saveError?.status === 401) {
        localStorage.removeItem("access_token");
        localStorage.removeItem("auth_user");
        navigate("/login", { replace: true });
        return;
      }

      if (shouldInitializeWorkspace && businessWasSaved) {
        setError(
          `Business information was saved, but the starter workspace is not complete: ${saveError.message || "Unknown error"} Click Save changes again to resume. Completed assets will be reused.`
        );
      } else {
        setError(saveError.message || "Unable to save business information.");
      }
    } finally {
      setSaving(false);
    }
  };

  if (loading) {
    return (
      <main className="business-info-page">
        <div className="business-info-loading" role="status" aria-live="polite">
          <span className="business-info-spinner" />
          <p>Loading business information…</p>
        </div>
      </main>
    );
  }

  return (
    <main className="business-info-page">
      <div className="business-info-container">
        <header className="business-info-header">
          <div className="business-info-heading-copy">
            <span className="business-info-eyebrow">BUSINESS SETTINGS</span>
            <h1>Business information</h1>
            <p>Manage the details customers see and use when interacting with your business.</p>
          </div>
          {updatedAtFormatted && (
            <div className="business-info-updated">
              <span>Last saved</span>
              <strong>{updatedAtFormatted}</strong>
            </div>
          )}
        </header>

        <section className="business-info-card" aria-labelledby="business-details-title">
          <div className="business-info-card-header">
            <div className="business-info-card-icon" aria-hidden="true">
              <svg viewBox="0 0 24 24" fill="none">
                <path d="M4 21h16M6.5 21V9.5h11V21M9 9.5V6.5h6v3" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
                <path d="M8.5 13h1M8.5 16.5h1M14.5 13h1M14.5 16.5h1" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
              </svg>
            </div>
            <div>
              <h2 id="business-details-title">Business details</h2>
              <p>Keep your business profile accurate and up to date.</p>
            </div>
          </div>

          <form ref={formRef} onSubmit={handleSubmit}>
            {/* OWNER NAME */}
            <div className="business-info-field">
              <label htmlFor="owner_name">Owner Name<span className="required-mark">*</span></label>
              <div className="business-info-input-wrap">
                <svg viewBox="0 0 24 24" fill="none" aria-hidden="true">
                  <circle cx="12" cy="8" r="3.5" stroke="currentColor" strokeWidth="1.8" />
                  <path d="M5 20c.5-3.5 3.2-5.5 7-5.5s6.5 2 7 5.5" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
                </svg>
                <input id="owner_name" name="owner_name" type="text" placeholder="Enter the owner's full name"
                  value={formData.owner_name} onChange={handleChange} maxLength={255} autoComplete="name" required />
              </div>

              <div className="business-info-staff-heading">
                <div>
                  <h3>Staff members</h3>
                  <p>Add the people who work at your business.</p>
                </div>
                <button type="button" className="business-info-add-staff-button" onClick={handleAddStaff}>
                  <span aria-hidden="true">＋</span> Add staff member
                </button>
              </div>

              {formData.staff_members.length > 0 && (
                <div className="business-info-staff-list">
                  {formData.staff_members.map((staff, index) => (
                    <fieldset className="business-info-staff-row" key={staff.business_staff_id ?? `new-${index}`}>
                      <legend>Staff member {index + 1}</legend>
                      <div className="business-info-staff-fields">
                        <div className="business-info-field business-info-staff-field">
                          <label htmlFor={`staff-role-${index}`}>Role<span className="required-mark">*</span></label>
                          <div className="business-info-input-wrap">
                            <input id={`staff-role-${index}`} type="text" value={staff.role}
                              onChange={(event) => handleStaffChange(index, "role", event.target.value)}
                              placeholder="e.g. Dentist, Manager" maxLength={100} required />
                          </div>
                        </div>
                        <div className="business-info-field business-info-staff-field">
                          <label htmlFor={`staff-name-${index}`}>Name<span className="required-mark">*</span></label>
                          <div className="business-info-input-wrap">
                            <input id={`staff-name-${index}`} type="text" value={staff.name}
                              onChange={(event) => handleStaffChange(index, "name", event.target.value)}
                              placeholder="Enter staff member's name" maxLength={255} required />
                          </div>
                        </div>
                      </div>
                      <button type="button" className="business-info-remove-staff-button"
                        onClick={() => handleRemoveStaff(index)} aria-label={`Remove staff member ${index + 1}`}>
                        Remove
                      </button>
                    </fieldset>
                  ))}
                </div>
              )}
              <span className="business-info-hint">Staff changes are saved when you select Save changes.</span>
            </div>

            {/* BUSINESS CONTACT PHONE */}
            <div className="business-info-field">
              <label htmlFor="phone_number">Phone Number<span className="required-mark">*</span></label>
              <div className="business-info-input-wrap">
                <svg viewBox="0 0 24 24" fill="none" aria-hidden="true">
                  <path d="M7 3.8h10A1.8 1.8 0 0 1 18.8 5.6v12.8a1.8 1.8 0 0 1-1.8 1.8H7a1.8 1.8 0 0 1-1.8-1.8V5.6A1.8 1.8 0 0 1 7 3.8Z" stroke="currentColor" strokeWidth="1.8" />
                  <path d="M10 17.2h4" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
                </svg>
                <input id="phone_number" name="phone_number" type="tel" inputMode="tel"
                  placeholder="Enter business contact number" value={formData.phone_number}
                  onChange={handleChange} maxLength={30} autoComplete="tel" required />
              </div>
              <span className="business-info-hint">Include the country code when appropriate, for example +91.</span>
            </div>

            {/* =================================================
                BUSINESS NAME
                ================================================= */}

            <div className="business-info-field">

              <label htmlFor="business_name">
                Business Name
                <span className="required-mark">
                  *
                </span>
              </label>

              <div className="business-info-input-wrap">

                <svg
                  viewBox="0 0 24 24"
                  fill="none"
                >
                  <path
                    d="M4 21h16M6.5 21V9.5h11V21M9 9.5V6.5h6v3"
                    stroke="currentColor"
                    strokeWidth="1.8"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                  />
                </svg>

                <input
                  id="business_name"
                  name="business_name"
                  type="text"
                  placeholder="Enter your business name"
                  value={
                    formData.business_name
                  }
                  onChange={handleChange}
                  maxLength={255}
                  required
                />

              </div>

            </div>

            {/* =================================================
                BUSINESS TYPE
                ================================================= */}

            <div className="business-info-field">

              <label htmlFor="business_type">
                Business Type
                <span className="required-mark">
                  *
                </span>
              </label>

              <div className="business-info-input-wrap">

                <svg
                  viewBox="0 0 24 24"
                  fill="none"
                >
                  <path
                    d="M5 20V9h14v11M8 9V5h8v4M8 13h2M14 13h2M8 16.5h2M14 16.5h2"
                    stroke="currentColor"
                    strokeWidth="1.8"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                  />
                </svg>

                <input
                  id="business_type"
                  name="business_type"
                  type="text"
                  placeholder="e.g. Dental Clinic, Restaurant, Salon"
                  value={
                    formData.business_type
                  }
                  onChange={handleChange}
                  maxLength={100}
                  required
                />

              </div>

              <span className="business-info-hint">
                What type of business do you operate?
              </span>

            </div>

            {/* =================================================
                ABOUT BUSINESS
                ================================================= */}

            <div className="business-info-field">

              <div className="business-info-label-row">

                <label htmlFor="about_business">
                  About Business
                  <span className="required-mark">
                    *
                  </span>
                </label>

                <span className="business-info-counter">
                  {
                    formData.about_business
                      .length
                  }
                  /2000
                </span>

              </div>

              <div className="business-info-textarea-wrap">

                <svg
                  viewBox="0 0 24 24"
                  fill="none"
                >
                  <path
                    d="M5 5.5A2.5 2.5 0 0 1 7.5 3h9A2.5 2.5 0 0 1 19 5.5v13a2.5 2.5 0 0 1-2.5 2.5h-9A2.5 2.5 0 0 1 5 18.5v-13Z"
                    stroke="currentColor"
                    strokeWidth="1.8"
                  />

                  <path
                    d="M8.5 8h7M8.5 12h7M8.5 16h4"
                    stroke="currentColor"
                    strokeWidth="1.8"
                    strokeLinecap="round"
                  />
                </svg>

                <textarea
                  id="about_business"
                  name="about_business"
                  placeholder="Tell us briefly about your business, the services you provide, and what makes your business unique..."
                  value={
                    formData.about_business
                  }
                  onChange={handleChange}
                  maxLength={2000}
                  rows={5}
                  required
                />

              </div>

              <span className="business-info-hint">
                A clear description helps AI Reviewer
                understand your business better.
              </span>

            </div>

            {/* =================================================
                YEAR ESTABLISHED
                ================================================= */}

            <div className="business-info-field">

              <label htmlFor="year_established">
                Year Established
                <span className="required-mark">
                  *
                </span>
              </label>

              <div className="business-info-input-wrap">

                <svg
                  viewBox="0 0 24 24"
                  fill="none"
                >
                  <rect
                    x="4"
                    y="5"
                    width="16"
                    height="15"
                    rx="2"
                    stroke="currentColor"
                    strokeWidth="1.8"
                  />

                  <path
                    d="M8 3v4M16 3v4M4 9h16"
                    stroke="currentColor"
                    strokeWidth="1.8"
                    strokeLinecap="round"
                  />

                  <path
                    d="M8 13h.01M12 13h.01M16 13h.01M8 16.5h.01M12 16.5h.01"
                    stroke="currentColor"
                    strokeWidth="2.2"
                    strokeLinecap="round"
                  />
                </svg>

                <input
                  id="year_established"
                  name="year_established"
                  type="number"
                  placeholder="e.g. 2018"
                  value={
                    formData.year_established
                  }
                  onChange={handleChange}
                  min="1800"
                  max="2100"
                  required
                />

              </div>

            </div>

            {/* =================================================
                GOOGLE BUSINESS REVIEW LINK
                ================================================= */}

            <div className="business-info-field">
              <label htmlFor="google_review_link">
                Google Business Review Link
                <span className="required-mark">
                  *
                </span>
              </label>

              <div className="business-info-input-wrap">
                <svg
                  viewBox="0 0 24 24"
                  fill="none"
                  aria-hidden="true"
                >
                  <path
                    d="M10 13a5 5 0 0 0 7.1.1l2-2a5 5 0 0 0-7.1-7.1l-1.1 1.1"
                    stroke="currentColor"
                    strokeWidth="1.8"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                  />

                  <path
                    d="M14 11a5 5 0 0 0-7.1-.1l-2 2A5 5 0 0 0 12 20l1.1-1.1"
                    stroke="currentColor"
                    strokeWidth="1.8"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                  />
                </svg>

                <input
                  id="google_review_link"
                  name="google_review_link"
                  type="url"
                  inputMode="url"
                  placeholder="https://g.page/r/..."
                  value={formData.google_review_link}
                  onChange={handleChange}
                  maxLength={1000}
                  required
                />
              </div>

              <span className="business-info-hint">
                Add the Google link customers should use to leave a review.
              </span>
            </div>


            {/* OPTIONAL SOCIAL MEDIA LINKS */}
            <section className="business-info-social-section" aria-labelledby="business-social-title">
              <div className="business-info-social-heading">
                <h3 id="business-social-title">Social media profiles</h3>
                <p>Add your business profile links. Leave either field empty if you do not use that platform.</p>
              </div>

              <div className="business-info-field">
                <label htmlFor="instagram_link">Instagram profile link</label>
                <div className="business-info-input-wrap">
                  <svg viewBox="0 0 24 24" fill="none" aria-hidden="true">
                    <rect x="3" y="3" width="18" height="18" rx="5" stroke="currentColor" strokeWidth="1.8" />
                    <circle cx="12" cy="12" r="4" stroke="currentColor" strokeWidth="1.8" />
                    <circle cx="17.5" cy="6.5" r="1" fill="currentColor" />
                  </svg>
                  <input id="instagram_link" name="instagram_link" type="url" inputMode="url"
                    placeholder="https://www.instagram.com/yourbusiness"
                    value={formData.instagram_link} onChange={handleChange} maxLength={1000} />
                </div>
              </div>

              <div className="business-info-field">
                <label htmlFor="facebook_link">Facebook page link</label>
                <div className="business-info-input-wrap">
                  <svg viewBox="0 0 24 24" fill="none" aria-hidden="true">
                    <path d="M14 21v-8h3l.5-3H14V8.2c0-.9.3-1.5 1.7-1.5h1.9V4c-.3 0-1.4-.2-2.7-.2-2.8 0-4.6 1.7-4.6 4.7V10H7.5v3H10v8H14Z" fill="currentColor" />
                  </svg>
                  <input id="facebook_link" name="facebook_link" type="url" inputMode="url"
                    placeholder="https://www.facebook.com/yourbusiness"
                    value={formData.facebook_link} onChange={handleChange} maxLength={1000} />
                </div>
              </div>
              <span className="business-info-hint">Only saved social links will appear as buttons on your public website.</span>
            </section>

            {error && (
              <div className="business-info-message error" role="alert">
                <span className="business-info-message-icon" aria-hidden="true">!</span>
                <span>{error}</span>
              </div>
            )}

            {success && (
              <div className="business-info-message success" role="status" aria-live="polite">
                <span className="business-info-message-icon" aria-hidden="true">✓</span>
                <span>{success}</span>
              </div>
            )}

            <div className="business-info-actions">
              <button type="submit" className="business-info-save-button" disabled={saving}>
                {saving ? (
                  <>
                    <span className="business-info-button-spinner" aria-hidden="true" />
                    Saving changes…
                  </>
                ) : (
                  "Save changes"
                )}
              </button>
            </div>
            <p className="business-info-footer-text">Your changes are saved to your business profile.</p>
          </form>
        </section>
      </div>
    </main>
  );
}

export default BusinessInfo;
