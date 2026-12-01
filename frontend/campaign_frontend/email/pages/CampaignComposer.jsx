import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { emailApi } from "../services/email_api";
import "../styles/campaign_email.css";

export default function CampaignComposer() {
  const navigate = useNavigate();
  const [senders, setSenders] = useState([]);
  const [groups, setGroups] = useState([]);
  const [contacts, setContacts] = useState([]);
  const [selected, setSelected] = useState([]);
  const [selectedGroupId, setSelectedGroupId] = useState("");
  const [allSubscribedContacts, setAllSubscribedContacts] = useState(false);
  const [eligibleTotal, setEligibleTotal] = useState(0);
  const [idempotencyKey, setIdempotencyKey] = useState(() => window.crypto.randomUUID());
  const [form, setForm] = useState({ name: "", sender_id: "", subject: "", content_text: "", postal_address: "", scheduled_at: "" });
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    Promise.all([emailApi("/senders"), emailApi("/contact-groups")])
      .then(([senderData, groupData]) => {
        if (!active) return;
        setSenders((senderData.senders || []).filter((s) => s.account_status === "connected"));
        setGroups(groupData.groups || []);
      })
      .catch((e) => active && setError(e.message));
    return () => { active = false; };
  }, []);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setSelected([]);
    setAllSubscribedContacts(false);
    const query = new URLSearchParams({ limit: "500", offset: "0" });
    if (selectedGroupId) query.set("contact_group_id", selectedGroupId);
    emailApi(`/contacts?${query.toString()}`)
      .then((contactData) => {
        if (!active) return;
        setContacts((contactData.contacts || []).filter((c) => c.email && c.email_eligible));
        setEligibleTotal(Number(contactData.eligible_total || 0));
      })
      .catch((e) => active && setError(e.message))
      .finally(() => active && setLoading(false));
    return () => { active = false; };
  }, [selectedGroupId]);

  const selectedCount = allSubscribedContacts ? eligibleTotal : selected.length;
  const allVisibleSelected = useMemo(
    () => contacts.length > 0 && selected.length === contacts.length,
    [contacts.length, selected.length],
  );

  const toggleContact = (id) => {
    setAllSubscribedContacts(false);
    setSelected((prev) => prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]);
  };

  async function submit(event) {
    event.preventDefault(); setBusy(true); setError("");
    try {
      const scheduledAt = form.scheduled_at ? new Date(form.scheduled_at).toISOString() : null;
      const result = await emailApi("/campaigns", {
        method: "POST",
        body: JSON.stringify({
          ...form,
          idempotency_key: idempotencyKey,
          sender_id: Number(form.sender_id),
          contact_group_id: selectedGroupId ? Number(selectedGroupId) : null,
          contact_ids: allSubscribedContacts ? [] : selected,
          all_subscribed_contacts: allSubscribedContacts,
          scheduled_at: scheduledAt,
        }),
      });
      navigate(`/campaign/email/campaigns?created=${result.campaign_id}`);
    } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }

  return (
    <main className="campaign-email-page">
      <div className="campaign-email-topline"><div><span className="campaign-email-eyebrow">EMAIL WORKSPACE / NEW CAMPAIGN</span><h1>Create campaign</h1><p>Choose a contact group or individual eligible email contacts.</p></div><Link className="campaign-secondary-button" to="/campaign/email">Cancel</Link></div>
      <nav className="campaign-email-nav"><Link to="/campaign/email">Overview</Link><Link to="/campaign/email/senders">Gmail SMTP</Link><Link to="/campaign/email/contacts">Contacts</Link><Link className="active" to="/campaign/email/campaigns">Campaign history</Link></nav>
      {error && <div className="campaign-alert error" role="alert">{error}</div>}
      {loading ? <div className="campaign-loading">Loading senders, groups and eligible email contacts…</div> : (
        <form className="campaign-email-panel campaign-composer" onSubmit={submit}>
          <div className="campaign-panel-heading"><div><h2>Campaign details</h2><p>Only contacts with an email address, active email marketing consent and no suppression are eligible.</p></div></div>
          {senders.length === 0 && <div className="campaign-alert warning">You need a connected Gmail SMTP account before creating a campaign. <Link to="/campaign/email/senders">Connect Gmail</Link>.</div>}
          {contacts.length === 0 && <div className="campaign-alert warning">No eligible email contacts were found for this audience. <Link to="/campaign/email/contacts">Manage contacts and groups</Link>.</div>}
          <div className="campaign-form-grid">
            <label>Internal campaign name<input value={form.name} onChange={(e) => setForm((s) => ({ ...s, name: e.target.value }))} placeholder="November product update" required minLength={2} /></label>
            <label>Gmail sending account<select value={form.sender_id} onChange={(e) => setForm((s) => ({ ...s, sender_id: e.target.value }))} required><option value="">Choose sender</option>{senders.map((s) => <option key={s.sender_id} value={s.sender_id}>{s.from_name ? `${s.from_name} · ` : ""}{s.from_email}</option>)}</select></label>
            <label className="campaign-form-wide">Email subject<input value={form.subject} onChange={(e) => setForm((s) => ({ ...s, subject: e.target.value }))} placeholder="A new update from our team" required maxLength={200} /></label>
            <label className="campaign-form-wide">Message<textarea value={form.content_text} onChange={(e) => setForm((s) => ({ ...s, content_text: e.target.value }))} placeholder="Write your email message here. You can personalize it with {{first_name}}, {{last_name}} and {{email}}." required rows={9} /></label>
            <label className="campaign-form-wide">Business postal address<input value={form.postal_address} onChange={(e) => setForm((s) => ({ ...s, postal_address: e.target.value }))} placeholder="Full business postal address" required /></label>
            <label className="campaign-form-wide">Schedule (optional)<input type="datetime-local" value={form.scheduled_at} onChange={(e) => setForm((s) => ({ ...s, scheduled_at: e.target.value }))} /></label>
          </div>

          <div className="campaign-audience-heading"><div><h2>Choose recipients</h2><p>Contacts are shared across channels, but this email campaign only includes eligible email addresses.</p></div><strong>{selectedCount.toLocaleString("en-IN")} selected</strong></div>
          <label className="campaign-form-wide">Select contact group
            <select value={selectedGroupId} onChange={(e) => setSelectedGroupId(e.target.value)}>
              <option value="">All contact groups</option>
              {groups.map((group) => <option key={group.contact_group_id} value={group.contact_group_id}>{group.group_name} ({Number(group.eligible_email_count || 0).toLocaleString("en-IN")} eligible)</option>)}
            </select>
          </label>
          <label className="campaign-consent-check campaign-select-all-eligible">
            <input type="checkbox" checked={allSubscribedContacts} onChange={(e) => { setAllSubscribedContacts(e.target.checked); setSelected([]); }} />
            <span><strong>Send to all eligible subscribed contacts in {selectedGroupId ? (groups.find((g) => String(g.contact_group_id) === selectedGroupId)?.group_name || "selected group") : "all groups"}</strong><small>Includes eligible contacts beyond the 500 shown below. Eligible in this audience: {eligibleTotal.toLocaleString("en-IN")}.</small></span>
          </label>
          {contacts.length > 0 && <div className="campaign-contact-select-all"><label><input type="checkbox" checked={!allSubscribedContacts && allVisibleSelected} onChange={(e) => { setAllSubscribedContacts(false); setSelected(e.target.checked ? contacts.map((c) => c.contact_id) : []); }} /> Select all visible contacts (up to 500)</label></div>}
          <div className="campaign-contact-picker">{contacts.map((contact) => <label key={contact.contact_id} className="campaign-contact-option"><input type="checkbox" checked={selected.includes(contact.contact_id)} onChange={() => toggleContact(contact.contact_id)} /><span><strong>{[contact.first_name, contact.last_name].filter(Boolean).join(" ") || contact.email}</strong><small>{contact.email}</small></span></label>)}</div>
          <div className="campaign-composer-footer"><p>Unsubscribe links and the business postal address will be added automatically.</p><button className="campaign-primary-button" type="submit" disabled={busy || !senders.length || eligibleTotal === 0 || selectedCount === 0}>{busy ? "Saving campaign…" : form.scheduled_at ? "Schedule campaign" : "Queue campaign now"}</button></div>
        </form>
      )}
    </main>
  );
}
