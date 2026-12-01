import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { emailApi } from "../services/email_api";
import "../styles/campaign_email.css";

export default function SenderDomains() {
  const [accounts, setAccounts] = useState([]);
  const [form, setForm] = useState({ gmail_email: "", app_password: "", from_name: "" });
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  async function load() {
    const result = await emailApi("/senders");
    setAccounts(result.senders || []);
  }
  useEffect(() => { load().catch((e) => setError(e.message)).finally(() => setLoading(false)); }, []);

  async function testConnection(event) {
    event.preventDefault(); setBusy(true); setError(""); setNotice("");
    try {
      const result = await emailApi("/senders/test", { method: "POST", body: JSON.stringify(form) });
      setNotice(result.message || "Gmail SMTP test succeeded.");
    } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }

  async function saveAccount(event) {
    event.preventDefault(); setBusy(true); setError(""); setNotice("");
    try {
      const result = await emailApi("/senders", { method: "POST", body: JSON.stringify(form) });
      setNotice(result.message || "Gmail account connected.");
      setForm({ gmail_email: "", app_password: "", from_name: "" });
      await load();
    } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }

  async function disconnect(id) {
    if (!window.confirm("Disconnect this Gmail account? Campaigns currently using it will be paused.")) return;
    setBusy(true); setError(""); setNotice("");
    try { await emailApi(`/senders/${id}`, { method: "DELETE" }); setNotice("Gmail account disconnected."); await load(); }
    catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }

  return (
    <main className="campaign-email-page">
      <div className="campaign-email-topline"><div><span className="campaign-email-eyebrow">EMAIL WORKSPACE / SENDER CONNECTION</span><h1>Gmail SMTP settings</h1><p>Connect a Gmail or Google Workspace mailbox using a Google App Password.</p></div><Link className="campaign-secondary-button" to="/campaign/email">Back to overview</Link></div>
      <nav className="campaign-email-nav"><Link to="/campaign/email">Overview</Link><Link className="active" to="/campaign/email/senders">Gmail SMTP</Link><Link to="/campaign/email/contacts">Contacts</Link><Link to="/campaign/email/campaigns">Campaign history</Link></nav>
      {error && <div className="campaign-alert error" role="alert">{error}</div>}
      {notice && <div className="campaign-alert success" role="status">{notice}</div>}

      <section className="campaign-email-panel">
        <div className="campaign-panel-heading"><div><h2>Connect a Gmail account</h2><p>Use the mailbox that should appear in the From address. AI BrandPlus will send through Google's SMTP server.</p></div></div>
        <div className="campaign-alert warning">Use a Google App Password, not your normal Google Account password. App Passwords require 2-Step Verification and may be disabled by some Workspace administrators or account security settings.</div>
        <form className="campaign-form-grid" onSubmit={saveAccount}>
          <label>Gmail / Workspace email<input type="email" autoComplete="email" value={form.gmail_email} onChange={(e) => setForm((s) => ({ ...s, gmail_email: e.target.value }))} placeholder="you@gmail.com" required /></label>
          <label>Google App Password<input type="password" autoComplete="new-password" value={form.app_password} onChange={(e) => setForm((s) => ({ ...s, app_password: e.target.value }))} placeholder="16-character App Password" required /></label>
          <label>Sender display name<input value={form.from_name} onChange={(e) => setForm((s) => ({ ...s, from_name: e.target.value }))} placeholder="Your Business" /></label>
          <p className="campaign-muted campaign-form-wide">SMTP server: smtp.gmail.com · Port: 587 · STARTTLS. The sender address is fixed to the authenticated Gmail account for this version.</p>
          <div className="campaign-form-actions campaign-form-wide campaign-smtp-actions">
            <button type="button" className="campaign-secondary-button" onClick={testConnection} disabled={busy || !form.gmail_email || !form.app_password}>{busy ? "Checking…" : "Test connection"}</button>
            <button type="submit" className="campaign-primary-button" disabled={busy || !form.gmail_email || !form.app_password}>{busy ? "Connecting…" : "Verify and save"}</button>
          </div>
        </form>
      </section>

      <section className="campaign-email-panel">
        <div className="campaign-panel-heading"><div><h2>Connected accounts</h2><p>App Passwords are encrypted before being stored in the campaign database. They are never returned to the browser.</p></div></div>
        {loading ? <div className="campaign-loading">Loading connected accounts…</div> : accounts.length === 0 ? <p className="campaign-muted">No Gmail accounts connected yet.</p> : <div className="campaign-domain-list">{accounts.map((account) => <article className="campaign-domain-row" key={account.sender_id}><div><strong>{account.from_name || account.from_email}</strong><small>{account.from_email} · Last checked: {account.last_tested_at_formatted || "—"}</small></div><span className={`campaign-status ${account.account_status === "connected" ? "status-verified" : "status-failed"}`}>{account.account_status}</span><button className="campaign-text-button" onClick={() => disconnect(account.sender_id)} disabled={busy}>Disconnect</button></article>)}</div>}
      </section>

      <section className="campaign-email-panel">
        <div className="campaign-panel-heading"><div><h2>Google App Password setup</h2><p>Generate an App Password from the Google Account that owns the sending mailbox.</p></div></div>
        <ol className="campaign-steps-list">
          <li>Open <a href="https://myaccount.google.com/security" target="_blank" rel="noreferrer">Google Account Security</a>.</li>
          <li>Enable 2-Step Verification if it is not already enabled.</li>
          <li>Open <a href="https://myaccount.google.com/apppasswords" target="_blank" rel="noreferrer">App Passwords</a>, create one for AI BrandPlus, and copy it.</li>
          <li>Paste that App Password above, test the connection, and save it.</li>
        </ol>
        <p className="campaign-muted">If App Passwords are unavailable, use a supported Google OAuth 2.0 integration or a dedicated email provider instead. Do not enter your regular Google password.</p>
      </section>
    </main>
  );
}
