import { useEffect, useRef, useState } from "react";
import { Link, Outlet, useLocation, useNavigate } from "react-router-dom";
import "./app_bar.css";
import AssistantLauncher from "../ai_assistant/AssistantLauncher";

/*
 * AppBar
 * ------
 * Shared application shell for authenticated/internal pages.
 *
 * The component uses <Outlet /> so every route placed inside AppBar's
 * route automatically renders below the navigation bar.
 *
 * Customer-facing pages such as CustomerDashboard and WebsitePreview
 * should remain outside this shell.
 */
function AppBar() {
  const navigate = useNavigate();
  const location = useLocation();

  const [menuOpen, setMenuOpen] = useState(false);
  const [businessName, setBusinessName] = useState("");
  const [coinBalance, setCoinBalance] = useState(null);
  const [coinLoading, setCoinLoading] = useState(true);
  const [coinOpen, setCoinOpen] = useState(false);
  const [coinManagement, setCoinManagement] = useState(null);
  const [coinManagementLoading, setCoinManagementLoading] = useState(false);
  const [subscriptionPurchasing, setSubscriptionPurchasing] = useState(false);
  const [rechargePackages, setRechargePackages] = useState([]);
  const [rechargeLoading, setRechargeLoading] = useState(false);
  const [rechargePurchasing, setRechargePurchasing] = useState("");
  const [coinMessage, setCoinMessage] = useState("");
  const [coinError, setCoinError] = useState("");
  const [transactionsVisible, setTransactionsVisible] = useState(false);
  const [transactions, setTransactions] = useState([]);
  const [transactionsTotal, setTransactionsTotal] = useState(0);
  const [transactionsNextOffset, setTransactionsNextOffset] = useState(null);
  const [transactionsHasMore, setTransactionsHasMore] = useState(false);
  const [transactionsLoading, setTransactionsLoading] = useState(false);
  const [transactionsLoadingMore, setTransactionsLoadingMore] = useState(false);
  const [transactionsError, setTransactionsError] = useState("");
  const [notificationOpen, setNotificationOpen] = useState(false);

  const menuRef = useRef(null);
  const coinRef = useRef(null);

  // Close the account menu when the user clicks outside it.
  useEffect(() => {
    const handlePointerDown = (event) => {
      if (menuRef.current && !menuRef.current.contains(event.target)) {
        setMenuOpen(false);
      }

      if (!event.target.closest(".app-bar-notifications")) {
        setNotificationOpen(false);
      }

      if (coinRef.current && !coinRef.current.contains(event.target)) {
        setCoinOpen(false);
      }
    };

    document.addEventListener("pointerdown", handlePointerDown);

    return () => {
      document.removeEventListener("pointerdown", handlePointerDown);
    };
  }, []);

  // Close the account menu whenever the route changes.
  useEffect(() => {
    setMenuOpen(false);
    setNotificationOpen(false);
    setCoinOpen(false);
  }, [location.pathname]);

  // Load business identity and current coin balance.
  // The backend remains the single source of truth.
  useEffect(() => {
    const loadAppBarData = async () => {
      const token = localStorage.getItem("access_token");

      if (!token) {
        setCoinLoading(false);
        return;
      }

      const headers = {
        Authorization: `Bearer ${token}`,
      };

      try {
        const [businessResponse, coinResponse] =
          await Promise.all([
            fetch(
              `${import.meta.env.VITE_API_BASE_URL}/api/business/info`,
              {
                method: "GET",
                headers,
              }
            ),
            fetch(
              `${import.meta.env.VITE_API_BASE_URL}/api/coins/balance`,
              {
                method: "GET",
                headers,
              }
            ),
          ]);

        if (businessResponse.ok) {
          const data = await businessResponse.json();

          setBusinessName(
            String(data.business_name || "").trim()
          );
        }

        if (coinResponse.ok) {
          const data = await coinResponse.json();

          setCoinBalance(
            Number(data.coin_balance ?? 0)
          );
        }
      } catch (error) {
        console.error(
          "App bar data loading failed:",
          error
        );
      } finally {
        setCoinLoading(false);
      }
    };

    loadAppBarData();
  }, []);

  const loadCoinManagement = async () => {
    const token = localStorage.getItem("access_token");
    if (!token) return;

    try {
      setCoinManagementLoading(true);
      setRechargeLoading(true);
      setCoinError("");

      const response = await fetch(
        `${import.meta.env.VITE_API_BASE_URL}/api/coins/management`,
        {
          method: "GET",
          headers: { Authorization: `Bearer ${token}` },
        }
      );

      const data = await response.json().catch(() => ({}));
      if (!response.ok) {
        throw new Error(data.detail || "Unable to load coin management.");
      }

      setCoinManagement(data);
      setCoinBalance(Number(data.coin_balance ?? 0));

      // Package prices and coin quantities are supplied by the backend.
      const packageResponse = await fetch(
        `${import.meta.env.VITE_API_BASE_URL}/api/coins/recharge/packages`,
        { method: "GET", headers: { Authorization: `Bearer ${token}` } }
      );
      const packageData = await packageResponse.json().catch(() => ({}));
      if (!packageResponse.ok) {
        throw new Error(packageData.detail || "Unable to load recharge packages.");
      }
      setRechargePackages(Array.isArray(packageData.packages) ? packageData.packages : []);
    } catch (error) {
      console.error("Coin management loading failed:", error);
      setCoinError(error.message || "Unable to load coin management.");
    } finally {
      setCoinManagementLoading(false);
      setRechargeLoading(false);
    }
  };

  const loadCoinTransactions = async ({ reset = false } = {}) => {
    const token = localStorage.getItem("access_token");
    if (!token) {
      navigate("/login", { replace: true });
      return;
    }

    const offset = reset ? 0 : transactions.length;
    if (transactionsLoading || transactionsLoadingMore) return;
    if (!reset && offset >= transactionsTotal) return;

    try {
      if (reset) setTransactionsLoading(true);
      else setTransactionsLoadingMore(true);
      setTransactionsError("");

      const response = await fetch(
        `${import.meta.env.VITE_API_BASE_URL}/api/coins/transactions?offset=${offset}`,
        {
          method: "GET",
          headers: { Authorization: `Bearer ${token}` },
        }
      );

      const data = await response.json().catch(() => ({}));
      if (!response.ok) {
        throw new Error(data.detail || "Unable to load coin transactions.");
      }

      const nextRows = Array.isArray(data.transactions) ? data.transactions : [];
      setTransactions((previous) => {
        if (reset) return nextRows;
        const knownIds = new Set(previous.map((row) => Number(row.coin_transaction_history_id)));
        return [
          ...previous,
          ...nextRows.filter((row) => !knownIds.has(Number(row.coin_transaction_history_id))),
        ];
      });
      setTransactionsTotal(Number(data.total) || 0);
      setTransactionsNextOffset(data.next_offset ?? null);
      setTransactionsHasMore(Boolean(data.has_next));
    } catch (error) {
      console.error("Coin transaction loading failed:", error);
      setTransactionsError(error.message || "Unable to load coin transactions.");
    } finally {
      setTransactionsLoading(false);
      setTransactionsLoadingMore(false);
    }
  };

  const toggleCoinManagement = () => {
    setCoinMessage("");
    setCoinError("");
    setTransactionsVisible(false);
    setTransactions([]);
    setTransactionsTotal(0);
    setTransactionsError("");
    setCoinOpen((current) => {
      const next = !current;
      if (next) loadCoinManagement();
      return next;
    });
  };

  const purchaseSubscription = async (ruleNo) => {
    const token = localStorage.getItem("access_token");
    if (!token) {
      navigate("/login", { replace: true });
      return;
    }

    const selectedRuleNo = Number(ruleNo);
    if (!Number.isInteger(selectedRuleNo) || selectedRuleNo <= 0) {
      setCoinError("Invalid membership plan.");
      return;
    }

    if (subscriptionPurchasing || rechargePurchasing) return;

    setSubscriptionPurchasing(true);
    setCoinError("");
    setCoinMessage("");

    try {
      const orderResponse = await fetch(
        `${import.meta.env.VITE_API_BASE_URL}/api/coins/subscription/create-order`,
        {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${token}`,
          },
          body: JSON.stringify({
            rule_no: selectedRuleNo,
            previous_order_id: sessionStorage.getItem("aibrandplus_pending_subscription_order_id"),
          }),
        }
      );
      const orderData = await orderResponse.json().catch(() => ({}));
      if (!orderResponse.ok) {
        throw new Error(orderData.detail || "Unable to start membership payment.");
      }

      sessionStorage.setItem(
        "aibrandplus_pending_subscription_order_id",
        String(orderData.razorpay_order_id)
      );

      await ensureRazorpayCheckout();

      // Razorpay may close its modal after a successful payment callback.
      // Do not send a cancellation request once verification has started.
      let paymentVerificationStarted = false;

      const handleSubscriptionCheckoutDismissal = async () => {
        if (paymentVerificationStarted) {
          setSubscriptionPurchasing(false);
          return;
        }

        try {
          const cancelResponse = await fetch(
            `${import.meta.env.VITE_API_BASE_URL}/api/coins/subscription/cancel`,
            {
              method: "POST",
              headers: {
                "Content-Type": "application/json",
                Authorization: `Bearer ${token}`,
              },
              body: JSON.stringify({ razorpay_order_id: orderData.razorpay_order_id }),
            }
          );
          const cancelData = await cancelResponse.json().catch(() => ({}));
          if (!cancelResponse.ok) {
            throw new Error(cancelData.detail || "Unable to confirm the checkout status.");
          }

          setCoinError("");
          if (cancelData.activated || cancelData.cancelled) {
            sessionStorage.removeItem("aibrandplus_pending_subscription_order_id");
          }
          if (cancelData.activated) {
            setCoinMessage(
              `${cancelData.plan_name || orderData.plan?.name || "Membership"} was paid successfully and is active.`
            );
            await loadCoinManagement();
          } else if (cancelData.cancelled) {
            setCoinMessage(
              "Checkout cancelled. No payment was captured. You can now choose another membership plan."
            );
          } else {
            setCoinMessage(
              "Razorpay is still processing the previous payment. Please wait for confirmation before choosing another plan."
            );
          }
        } catch (cancelError) {
          console.error("Membership checkout reconciliation failed:", cancelError);
          setCoinError(
            "Checkout closed, but its payment status could not be confirmed. Please refresh membership status before starting another payment."
          );
        } finally {
          setSubscriptionPurchasing(false);
        }
      };

      const checkout = new window.Razorpay({
        key: orderData.razorpay_key_id,
        amount: orderData.amount,
        currency: orderData.currency || "INR",
        name: "AI Brand Plus",
        description: orderData.plan?.name || "Membership plan",
        order_id: orderData.razorpay_order_id,
        image: "https://aibrandplus.com/favicon.ico",
        notes: {
          subscription_payment_order_id: String(orderData.subscription_payment_order_id),
          plan_code: String(orderData.plan?.code || ""),
        },
        theme: { color: "#5145f5" },
        handler: async (paymentResponse) => {
          paymentVerificationStarted = true;
          try {
            const verifyResponse = await fetch(
              `${import.meta.env.VITE_API_BASE_URL}/api/coins/subscription/verify`,
              {
                method: "POST",
                headers: {
                  "Content-Type": "application/json",
                  Authorization: `Bearer ${token}`,
                },
                body: JSON.stringify(paymentResponse),
              }
            );
            const verifyData = await verifyResponse.json().catch(() => ({}));
            if (!verifyResponse.ok) {
              throw new Error(
                verifyData.detail || "Payment verification is pending. Please refresh shortly."
              );
            }

            let latestStatus = verifyData;
            // Activation happens only after a captured payment. If Razorpay
            // reports authorization first, allow the signed webhook to finish
            // capture processing and refresh this UI from the status endpoint.
            for (
              let attempt = 0;
              attempt < 8 &&
              !latestStatus.activated &&
              !["failed", "refunded", "cancelled"].includes(String(latestStatus.status || "").toLowerCase());
              attempt += 1
            ) {
              await new Promise((resolve) => window.setTimeout(resolve, 1500));
              const statusResponse = await fetch(
                `${import.meta.env.VITE_API_BASE_URL}/api/coins/subscription/status/${encodeURIComponent(orderData.razorpay_order_id)}`,
                { method: "GET", headers: { Authorization: `Bearer ${token}` } }
              );
              const statusData = await statusResponse.json().catch(() => ({}));
              if (statusResponse.ok) latestStatus = statusData;
            }

            if (latestStatus.activated) {
              sessionStorage.removeItem("aibrandplus_pending_subscription_order_id");
              setCoinMessage(
                `${latestStatus.plan_name || orderData.plan?.name || "Membership"} activated successfully. Expires ${latestStatus.expires_at ? new Date(latestStatus.expires_at).toLocaleDateString("en-IN") : "as per your plan"}. Your coin balance was not used.`
              );
              await loadCoinManagement();
            } else if (["failed", "refunded", "cancelled"].includes(String(latestStatus.status || "").toLowerCase())) {
              sessionStorage.removeItem("aibrandplus_pending_subscription_order_id");
              setCoinError("Payment failed or was cancelled. Your membership has not been activated.");
            } else {
              setCoinMessage(
                "Payment received. Razorpay is confirming capture; your membership will activate automatically after confirmation. Refresh your membership status shortly."
              );
            }
          } catch (error) {
            console.error("Membership payment verification failed:", error);
            setCoinError(error.message || "Payment status is being confirmed. Please refresh shortly.");
          } finally {
            setSubscriptionPurchasing(false);
          }
        },
        modal: {
          ondismiss: handleSubscriptionCheckoutDismissal,
          confirm_close: true,
        },
      });

      checkout.on("payment.failed", (failure) => {
        const description = failure?.error?.description;
        setCoinError(description || "Payment attempt failed. You can retry in this checkout or close it to choose another plan.");
        // Keep the plan buttons locked until Razorpay Checkout is dismissed.
        // The modal.ondismiss callback performs server-side reconciliation.
      });

      checkout.open();
    } catch (error) {
      console.error("Membership payment initiation failed:", error);
      setCoinError(error.message || "Unable to start membership payment.");
      setSubscriptionPurchasing(false);
    }
  };

  const ensureRazorpayCheckout = () => {
    if (window.Razorpay) return Promise.resolve(true);

    return new Promise((resolve, reject) => {
      const existingScript = document.querySelector(
        'script[src="https://checkout.razorpay.com/v1/checkout.js"]'
      );
      if (existingScript) {
        existingScript.addEventListener("load", () => resolve(true), { once: true });
        existingScript.addEventListener("error", () => reject(new Error("Unable to load Razorpay Checkout.")), { once: true });
        return;
      }

      const script = document.createElement("script");
      script.src = "https://checkout.razorpay.com/v1/checkout.js";
      script.async = true;
      script.onload = () => resolve(true);
      script.onerror = () => reject(new Error("Unable to load Razorpay Checkout."));
      document.body.appendChild(script);
    });
  };

  const purchaseCoinPackage = async (packageCode) => {
    const token = localStorage.getItem("access_token");
    if (!token) {
      navigate("/login", { replace: true });
      return;
    }

    if (rechargePurchasing) return;
    setRechargePurchasing(packageCode);
    setCoinError("");
    setCoinMessage("");

    try {
      const orderResponse = await fetch(
        `${import.meta.env.VITE_API_BASE_URL}/api/coins/recharge/create-order`,
        {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${token}`,
          },
          body: JSON.stringify({ package_code: packageCode }),
        }
      );
      const orderData = await orderResponse.json().catch(() => ({}));
      if (!orderResponse.ok) {
        throw new Error(orderData.detail || "Unable to start coin recharge.");
      }

      await ensureRazorpayCheckout();
      const checkout = new window.Razorpay({
        key: orderData.razorpay_key_id,
        amount: orderData.amount,
        currency: orderData.currency || "INR",
        name: "AI Brand Plus",
        description: `${orderData.package?.total_coins || ""} coins wallet recharge`,
        order_id: orderData.razorpay_order_id,
        image: "https://aibrandplus.com/favicon.ico",
        notes: { recharge_order_id: String(orderData.recharge_order_id) },
        theme: { color: "#5145f5" },
        handler: async (paymentResponse) => {
          try {
            const verifyResponse = await fetch(
              `${import.meta.env.VITE_API_BASE_URL}/api/coins/recharge/verify`,
              {
                method: "POST",
                headers: {
                  "Content-Type": "application/json",
                  Authorization: `Bearer ${token}`,
                },
                body: JSON.stringify(paymentResponse),
              }
            );
            const verifyData = await verifyResponse.json().catch(() => ({}));
            if (!verifyResponse.ok) {
              throw new Error(verifyData.detail || "Payment verification is pending. Please refresh your balance shortly.");
            }

            if (verifyData.credited) {
              setCoinBalance(Number(verifyData.coin_balance ?? 0));
              setCoinMessage(`Payment successful. ${Number(verifyData.coins_added || 0).toLocaleString("en-IN")} coins added to your wallet.`);
            } else {
              // Payment may be authorized before the capture webhook arrives.
              // Poll briefly so the wallet refreshes automatically after capture.
              let latestStatus = verifyData;
              for (let attempt = 0; attempt < 5 && !latestStatus.credited; attempt += 1) {
                await new Promise((resolve) => window.setTimeout(resolve, 2000));
                const statusResponse = await fetch(
                  `${import.meta.env.VITE_API_BASE_URL}/api/coins/recharge/status/${encodeURIComponent(orderData.razorpay_order_id)}`,
                  { method: "GET", headers: { Authorization: `Bearer ${token}` } }
                );
                const statusData = await statusResponse.json().catch(() => ({}));
                if (statusResponse.ok) latestStatus = statusData;
                if (latestStatus.status === "failed") break;
              }

              if (latestStatus.credited) {
                setCoinBalance(Number(latestStatus.coin_balance ?? 0));
                setCoinMessage(`Payment successful. ${Number(latestStatus.coins_added || 0).toLocaleString("en-IN")} coins added to your wallet.`);
              } else {
                setCoinMessage(latestStatus.status === "failed"
                  ? "Payment failed. No coins were added to your wallet."
                  : "Payment received. Razorpay is confirming capture; your wallet will update automatically when confirmation arrives.");
              }
            }
            await loadCoinManagement();
            if (transactionsVisible) await loadCoinTransactions({ reset: true });
          } catch (error) {
            console.error("Coin recharge verification failed:", error);
            setCoinError(error.message || "Payment status is being confirmed. Please refresh shortly.");
          } finally {
            setRechargePurchasing("");
          }
        },
        modal: {
          ondismiss: () => setRechargePurchasing(""),
          confirm_close: true,
        },
      });

      checkout.on("payment.failed", (failure) => {
        const description = failure?.error?.description;
        setCoinError(description || "Payment failed. No coins were added to your wallet.");
        setRechargePurchasing("");
      });
      checkout.open();
    } catch (error) {
      console.error("Coin recharge initiation failed:", error);
      setCoinError(error.message || "Unable to start coin recharge.");
      setRechargePurchasing("");
    }
  };

  const goTo = (path) => {
    setMenuOpen(false);
    navigate(path);
  };

  const handleLogout = () => {
    setMenuOpen(false);

    /*
     * Keep authentication cleanup compatible with the existing application.
     * If your login implementation uses a different storage key, replace
     * only this cleanup section.
     */
    localStorage.removeItem("token");
    localStorage.removeItem("access_token");
    sessionStorage.removeItem("token");
    sessionStorage.removeItem("access_token");

    navigate("/login", { replace: true });
  };

  const isActive = (path) => {
    if (path === "/menu") {
      return location.pathname === "/menu";
    }

    return (
      location.pathname === path ||
      location.pathname.startsWith(`${path}/`)
    );
  };

  return (
    <div className="app-shell">
      <header className="app-bar">
        <div className="app-bar-inner">
          {/* Home */}
          <Link
            to="/menu"
            className={`app-bar-home ${
              isActive("/menu") ? "active" : ""
            }`}
            aria-label="Home"
            title="Home"
          >
            <svg
              className="app-bar-home-icon"
              viewBox="0 0 24 24"
              aria-hidden="true"
            >
              <path
                d="M3 10.8 12 3l9 7.8v9.1a1.6 1.6 0 0 1-1.6 1.6H4.6A1.6 1.6 0 0 1 3 19.9v-9.1Z"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.8"
                strokeLinejoin="round"
              />
              <path
                d="M9.1 21.5v-6.2h5.8v6.2"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.8"
                strokeLinejoin="round"
              />
            </svg>
          </Link>

          {/* Application identity */}
          <Link to="/menu" className="app-bar-brand" aria-label="AI Reviewer Home">
            <span className="app-bar-brand-mark" aria-hidden="true">
              AI
            </span>

            <span className="app-bar-brand-name">BrandPlus</span>
          </Link>

          <div className="app-bar-spacer" />

          {/* Coins + membership management */}
          <div className="app-bar-coin-management" ref={coinRef}>
            <button
              type="button"
              className={`app-bar-coins ${coinOpen ? "open" : ""}`}
              onClick={toggleCoinManagement}
              aria-label="Open coin management"
              aria-expanded={coinOpen}
              title="Coins and membership"
            >
              <span className="app-bar-coin-icon" aria-hidden="true">
                <svg viewBox="0 0 24 24">
                  <circle cx="12" cy="12" r="8.2" fill="none" stroke="currentColor" strokeWidth="1.8" />
                  <path d="M12 7.2v9.6M8.8 9.1c.6-1 1.7-1.5 3.2-1.5 1.8 0 3.2.9 3.2 2.3 0 1.3-1.1 1.9-3.1 2.2-2 .3-3.1.9-3.1 2.2 0 1.4 1.4 2.3 3.2 2.3 1.5 0 2.6-.5 3.2-1.5" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
                </svg>
              </span>
              <span className="app-bar-coins-value">
                {coinLoading ? "..." : Number(coinBalance ?? 0).toLocaleString("en-IN")}
              </span>
              <span className="app-bar-coins-label">Coins</span>
            </button>

            {coinOpen && (
              <div
                className="app-bar-coin-menu"
                role="dialog"
                aria-label="Coin balance and membership management"
              >
                <div className="app-bar-coin-menu-header">
                  <div>
                    <span>COIN MANAGEMENT</span>
                    <strong>{Number(coinBalance ?? 0).toLocaleString("en-IN")} coins</strong>
                  </div>
                  <span className="app-bar-coin-menu-balance">Balance</span>
                </div>

                {coinError && <div className="app-bar-coin-message error">{coinError}</div>}
                {coinMessage && <div className="app-bar-coin-message success">{coinMessage}</div>}

                {coinManagementLoading ? (
                  <div className="app-bar-coin-loading">Loading coin management...</div>
                ) : (
                  <>
                    <div className="app-bar-coin-section app-bar-recharge-section">
                      <div className="app-bar-coin-section-title">Add coins to your wallet</div>
                      <p className="app-bar-recharge-caption">Secure payment powered by Razorpay</p>
                      {rechargeLoading ? (
                        <div className="app-bar-coin-loading">Loading recharge packages...</div>
                      ) : (
                        <div className="app-bar-recharge-packages">
                          {rechargePackages.map((item) => (
                            <div className={`app-bar-recharge-card ${item.bonus_coins ? "featured" : ""}`} key={item.package_code}>
                              <div className="app-bar-recharge-card-copy">
                                <strong>{item.name}</strong>
                                <span>{Number(item.total_coins).toLocaleString("en-IN")} coins</span>
                                {Number(item.bonus_coins) > 0 && (
                                  <small>Includes {Number(item.bonus_coins).toLocaleString("en-IN")} bonus coins</small>
                                )}
                              </div>
                              <button
                                type="button"
                                className="app-bar-recharge-button"
                                onClick={() => purchaseCoinPackage(item.package_code)}
                                disabled={Boolean(rechargePurchasing) || subscriptionPurchasing || coinManagementLoading}
                              >
                                {rechargePurchasing === item.package_code
                                  ? "Opening..."
                                  : `Pay ₹${(Number(item.amount_paise) / 100).toLocaleString("en-IN")}`}
                              </button>
                            </div>
                          ))}
                        </div>
                      )}
                      <p className="app-bar-recharge-footnote">Coins are added only after payment is verified and captured.</p>
                    </div>

                    <div className="app-bar-coin-section">
                      <div className="app-bar-coin-section-title">Pay as you use</div>
                      <div className="app-bar-coin-rule"><span>Review generated</span><strong>−1 coin</strong></div>
                      <div className="app-bar-coin-rule"><span>Website published</span><strong>39 coins</strong></div>
                    </div>

                    <div className="app-bar-coin-section">
                      <div className="app-bar-coin-section-title">
                        Membership plans
                      </div>

                      <div className="app-bar-coin-plans">
                        {(coinManagement?.subscription_plans || []).map((plan) => {
                          const activePlan =
                            coinManagement?.subscription?.active &&
                            Number(coinManagement.subscription.rule_no) ===
                              Number(plan.rule_no);

                          const anotherPlanActive =
                            coinManagement?.subscription?.active && !activePlan;

                          const durationLabel =
                            Number(plan.duration_days) === 30
                              ? "30 days"
                              : Number(plan.duration_days) === 365
                                ? "1 year"
                                : `${plan.duration_days} days`;

                          return (
                            <div
                              className={`app-bar-coin-subscription ${
                                activePlan ? "active" : ""
                              }`}
                              key={plan.rule_no}
                            >
                              <div className="app-bar-coin-subscription-copy">
                                <span className="app-bar-coin-plan-label">
                                  {String(plan.name || "MEMBERSHIP").toUpperCase()}
                                </span>
                                <strong>Unlimited</strong>
                                <p>
                                  Unlimited website and review generation for{" "}
                                  {durationLabel}.
                                </p>

                                {activePlan ? (
                                  <small>
                                    Active until{" "}
                                    {new Date(
                                      coinManagement.subscription.expires_at
                                    ).toLocaleDateString("en-IN")}
                                  </small>
                                ) : (
                                  <small>
                                    ₹{(Number(plan.price_paise || 0) / 100).toLocaleString("en-IN")} / {durationLabel}
                                  </small>
                                )}
                              </div>

                              <button
                                type="button"
                                className="app-bar-coin-subscribe-button"
                                onClick={() => purchaseSubscription(plan.rule_no)}
                                disabled={
                                  subscriptionPurchasing ||
                                  Boolean(rechargePurchasing) ||
                                  Boolean(coinManagement?.subscription?.active)
                                }
                              >
                                {subscriptionPurchasing
                                  ? "Opening payment..."
                                  : activePlan
                                    ? "Active"
                                    : anotherPlanActive
                                      ? "Unavailable"
                                      : `Pay ₹${(Number(plan.price_paise || 0) / 100).toLocaleString("en-IN")}`}
                              </button>
                            </div>
                          );
                        })}
                      </div>
                    </div>

                    <div className="app-bar-coin-section app-bar-coin-history-section">
                      <div className="app-bar-coin-transactions-heading">
                        <div className="app-bar-coin-section-title">Recent transactions</div>
                        <button
                          type="button"
                          className="app-bar-coin-view-transactions"
                          onClick={() => {
                            const nextVisible = !transactionsVisible;
                            setTransactionsVisible(nextVisible);
                            if (nextVisible && transactions.length === 0) {
                              loadCoinTransactions({ reset: true });
                            }
                          }}
                          aria-expanded={transactionsVisible}
                        >
                          {transactionsVisible ? "Hide transactions" : "View transactions"}
                        </button>
                      </div>

                      {transactionsVisible && (
                        <>
                          {transactionsLoading ? (
                            <div className="app-bar-coin-loading">Loading transactions...</div>
                          ) : transactionsError ? (
                            <div className="app-bar-coin-message error">
                              {transactionsError}
                              <button
                                type="button"
                                className="app-bar-coin-view-transactions"
                                onClick={() => loadCoinTransactions({ reset: true })}
                              >
                                Retry
                              </button>
                            </div>
                          ) : transactions.length ? (
                            transactions.map((item) => (
                              <div className="app-bar-coin-history-row" key={item.coin_transaction_history_id}>
                                <span>
                                  <span>{item.description}</span>
                                  <small>{item.created_at ? new Date(item.created_at).toLocaleString("en-IN", {
                                    day: "2-digit", month: "short", year: "numeric",
                                    hour: "2-digit", minute: "2-digit"
                                  }) : ""}</small>
                                </span>
                                <strong className={String(item.transaction_type || "").toLowerCase() === "credit" ? "credit" : ""}>
                                  {String(item.transaction_type || "").toLowerCase() === "credit" ? "+" : "−"}
                                  {Number(item.coins || 0).toLocaleString("en-IN")}
                                </strong>
                              </div>
                            ))
                          ) : (
                            <div className="app-bar-coin-empty">No coin transactions yet.</div>
                          )}

                          {!transactionsLoading && !transactionsError && transactionsHasMore && (
                            <button
                              type="button"
                              className="app-bar-coin-view-more-transactions"
                              onClick={() => loadCoinTransactions()}
                              disabled={transactionsLoadingMore}
                            >
                              {transactionsLoadingMore ? "Loading more..." : "View more transactions"}
                            </button>
                          )}
                          <div className="app-bar-coin-transactions-count">
                            Showing {transactions.length} of {transactionsTotal}
                          </div>
                        </>
                      )}
                    </div>
                  </>
                )}
              </div>
            )}
          </div>

          {/* Notifications */}
          <div className="app-bar-notifications">
            <button
              type="button"
              className={`app-bar-notification-button ${
                notificationOpen ? "open" : ""
              }`}
              onClick={() =>
                setNotificationOpen((current) => !current)
              }
              aria-label="Notifications"
              aria-expanded={notificationOpen}
              title="Notifications"
            >
              <svg
                className="app-bar-notification-icon"
                viewBox="0 0 24 24"
                aria-hidden="true"
              >
                <path
                  d="M18 9.8c0-3.3-2.1-5.7-6-5.7s-6 2.4-6 5.7c0 6.1-2.4 6.2-2.4 7.4h16.8C20.4 16 18 15.9 18 9.8Z"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.8"
                  strokeLinejoin="round"
                />
                <path
                  d="M9.7 20h4.6"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.8"
                  strokeLinecap="round"
                />
              </svg>

              <span className="app-bar-notification-dot" />
            </button>

            {notificationOpen && (
              <div className="app-bar-notification-menu">
                <div className="app-bar-notification-header">
                  <strong>Notifications</strong>
                  <span>Updates</span>
                </div>

                <div className="app-bar-notification-empty">
                  <span
                    className="app-bar-notification-empty-icon"
                    aria-hidden="true"
                  >
                    ✓
                  </span>
                  <strong>No new notifications</strong>
                  <span>
                    You’re all caught up.
                  </span>
                </div>
              </div>
            )}
          </div>

          {/* Mount ROMA for authenticated pages; the launcher portals its floating button to document.body. */}
          <AssistantLauncher />

          {/* Account */}
          <div className="app-bar-account" ref={menuRef}>
            <button
              type="button"
              className={`app-bar-avatar-button ${
                menuOpen ? "open" : ""
              }`}
              onClick={() => setMenuOpen((current) => !current)}
              aria-label="Open account menu"
              aria-expanded={menuOpen}
              aria-haspopup="menu"
            >
              <span className="app-bar-avatar" aria-hidden="true">
                <svg viewBox="0 0 24 24">
                  <circle
                    cx="12"
                    cy="8"
                    r="3.25"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="1.8"
                  />
                  <path
                    d="M5.5 20c.7-3.25 3-5 6.5-5s5.8 1.75 6.5 5"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="1.8"
                    strokeLinecap="round"
                  />
                </svg>
              </span>

              <svg
                className="app-bar-chevron"
                viewBox="0 0 20 20"
                aria-hidden="true"
              >
                <path
                  d="m5.5 7.5 4.5 4.5 4.5-4.5"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.7"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
              </svg>
            </button>

            {menuOpen && (
              <div className="app-bar-account-menu" role="menu">
                <div className="app-bar-menu-heading">
                  <span className="app-bar-menu-avatar" aria-hidden="true">
                    <svg viewBox="0 0 24 24">
                      <circle
                        cx="12"
                        cy="8"
                        r="3.25"
                        fill="none"
                        stroke="currentColor"
                        strokeWidth="1.8"
                      />
                      <path
                        d="M5.5 20c.7-3.25 3-5 6.5-5s5.8 1.75 6.5 5"
                        fill="none"
                        stroke="currentColor"
                        strokeWidth="1.8"
                        strokeLinecap="round"
                      />
                    </svg>
                  </span>

                  <div>
                    <strong>
                      {businessName || "Business"}
                    </strong>
                    <span>Account</span>
                  </div>
                </div>

                <div className="app-bar-menu-divider" />

                <button
                  type="button"
                  className={`app-bar-menu-item ${
                    isActive("/menu") ? "active" : ""
                  }`}
                  onClick={() => goTo("/menu")}
                  role="menuitem"
                >
                  <span className="app-bar-menu-icon" aria-hidden="true">
                    <svg viewBox="0 0 24 24">
                      <path
                        d="M3 10.8 12 3l9 7.8v9.1a1.6 1.6 0 0 1-1.6 1.6H4.6A1.6 1.6 0 0 1 3 19.9v-9.1Z"
                        fill="none"
                        stroke="currentColor"
                        strokeWidth="1.8"
                        strokeLinejoin="round"
                      />
                      <path
                        d="M9.1 21.5v-6.2h5.8v6.2"
                        fill="none"
                        stroke="currentColor"
                        strokeWidth="1.8"
                        strokeLinejoin="round"
                      />
                    </svg>
                  </span>
                  <span>Home</span>
                </button>

                <button
                  type="button"
                  className={`app-bar-menu-item ${
                    isActive("/campaign") ? "active" : ""
                  }`}
                  onClick={() => goTo("/campaign")}
                  role="menuitem"
                >
                  <span className="app-bar-menu-icon" aria-hidden="true">
                    <svg viewBox="0 0 24 24">
                      <rect x="3" y="5" width="18" height="14" rx="2" fill="none" stroke="currentColor" strokeWidth="1.8" />
                      <path d="m4 7 8 6 8-6" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
                    </svg>
                  </span>
                  <span>Campaign</span>
                </button>

                <button
                  type="button"
                  className={`app-bar-menu-item ${
                    isActive("/your-website") ? "active" : ""
                  }`}
                  onClick={() => goTo("/your-website/history")}
                  role="menuitem"
                >
                  <span className="app-bar-menu-icon" aria-hidden="true">
                    <svg viewBox="0 0 24 24">
                      <rect
                        x="3.5"
                        y="4"
                        width="17"
                        height="16"
                        rx="2.2"
                        fill="none"
                        stroke="currentColor"
                        strokeWidth="1.8"
                      />
                      <path
                        d="M3.5 9h17M8 4v5M16 4v5"
                        fill="none"
                        stroke="currentColor"
                        strokeWidth="1.8"
                      />
                    </svg>
                  </span>
                  <span>Your Website</span>
                </button>

                <button
                  type="button"
                  className={`app-bar-menu-item ${
                    isActive("/dashboard") ? "active" : ""
                  }`}
                  onClick={() => goTo("/dashboard")}
                  role="menuitem"
                >
                  <span className="app-bar-menu-icon" aria-hidden="true">
                    <svg viewBox="0 0 24 24">
                      <rect
                        x="3.5"
                        y="3.5"
                        width="7"
                        height="7"
                        rx="1.2"
                        fill="none"
                        stroke="currentColor"
                        strokeWidth="1.8"
                      />
                      <rect
                        x="13.5"
                        y="3.5"
                        width="7"
                        height="7"
                        rx="1.2"
                        fill="none"
                        stroke="currentColor"
                        strokeWidth="1.8"
                      />
                      <rect
                        x="3.5"
                        y="13.5"
                        width="7"
                        height="7"
                        rx="1.2"
                        fill="none"
                        stroke="currentColor"
                        strokeWidth="1.8"
                      />
                      <rect
                        x="13.5"
                        y="13.5"
                        width="7"
                        height="7"
                        rx="1.2"
                        fill="none"
                        stroke="currentColor"
                        strokeWidth="1.8"
                      />
                    </svg>
                  </span>
                  <span>Dashboard</span>
                </button>

                <button
                  type="button"
                  className={`app-bar-menu-item ${
                    isActive("/qr-codes") ? "active" : ""
                  }`}
                  onClick={() => goTo("/qr-codes")}
                  role="menuitem"
                >
                  <span className="app-bar-menu-icon" aria-hidden="true">
                    <svg viewBox="0 0 24 24">
                      <path d="M3 3h7v7H3zM5.5 5.5v2h2v-2zM14 3h7v7h-7zM16.5 5.5v2h2v-2zM3 14h7v7H3zM5.5 16.5v2h2v-2zM13 13h3v3h-3zM18 13h3v3h-3zM13 18h3v3h-3zM18 18h3v3h-3z" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinejoin="round" />
                    </svg>
                  </span>
                  <span>Your QR&apos;s</span>
                </button>

                <div className="app-bar-menu-divider" />

                <button
                  type="button"
                  className="app-bar-menu-item logout"
                  onClick={handleLogout}
                  role="menuitem"
                >
                  <span className="app-bar-menu-icon" aria-hidden="true">
                    <svg viewBox="0 0 24 24">
                      <path
                        d="M10 4H5.5A1.5 1.5 0 0 0 4 5.5v13A1.5 1.5 0 0 0 5.5 20H10"
                        fill="none"
                        stroke="currentColor"
                        strokeWidth="1.8"
                        strokeLinecap="round"
                      />
                      <path
                        d="M13 8l4 4-4 4M17 12H9"
                        fill="none"
                        stroke="currentColor"
                        strokeWidth="1.8"
                        strokeLinecap="round"
                        strokeLinejoin="round"
                      />
                    </svg>
                  </span>
                  <span>Logout</span>
                </button>
              </div>
            )}
          </div>
        </div>
      </header>

      <main className="app-shell-content">
        <Outlet />
      </main>
    </div>
  );
}

export default AppBar;
