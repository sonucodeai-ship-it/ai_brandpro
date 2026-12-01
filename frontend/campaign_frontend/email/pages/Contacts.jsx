import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { emailApi } from "../services/email_api";
import "../styles/campaign_email.css";

const EMPTY_CONTACT = {
  email: "",
  phone_number: "",
  first_name: "",
  last_name: "",
  contact_group_id: "",
  consent_source: "Website signup form",
  consent_confirmed: false,
};

export default function Contacts() {
  const [contacts, setContacts] = useState([]);
  const [groups, setGroups] = useState([]);
  const [form, setForm] = useState(EMPTY_CONTACT);
  const [newGroup, setNewGroup] = useState({ group_name: "", description: "" });
  const [filterGroupId, setFilterGroupId] = useState("");
  const [searchInput, setSearchInput] = useState("");
  const [searchTerm, setSearchTerm] = useState("");
  const [page, setPage] = useState(0);
  const [totalContacts, setTotalContacts] = useState(0);
  const PAGE_SIZE = 100;
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [groupBusy, setGroupBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [importFile, setImportFile] = useState(null);
  const [importGroupId, setImportGroupId] = useState("");
  const [importConsent, setImportConsent] = useState(false);
  const [importSource, setImportSource] = useState("Existing customer opt-in records");
  const [busyContact, setBusyContact] = useState(null);
  const [movingContact, setMovingContact] = useState(null);

  async function loadGroups() {
    const result = await emailApi("/contact-groups");
    setGroups(result.groups || []);
    return result.groups || [];
  }

  async function loadContacts(groupId = filterGroupId, search = searchTerm, pageNumber = page) {
    const query = new URLSearchParams({
      limit: String(PAGE_SIZE),
      offset: String(pageNumber * PAGE_SIZE),
    });
    if (groupId) query.set("contact_group_id", groupId);
    if (search) query.set("search", search);
    const result = await emailApi(`/contacts?${query.toString()}`);
    setContacts(result.contacts || []);
    setTotalContacts(Number(result.total_count || 0));
  }

  async function refreshData(groupId = filterGroupId) {
    await Promise.all([loadGroups(), loadContacts(groupId, searchTerm, page)]);
  }

  useEffect(() => {
    let active = true;
    const query = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(page * PAGE_SIZE) });
    if (filterGroupId) query.set("contact_group_id", filterGroupId);
    if (searchTerm) query.set("search", searchTerm);
    Promise.all([
      emailApi("/contact-groups"),
      emailApi(`/contacts?${query.toString()}`),
    ])
      .then(([groupData, contactData]) => {
        if (!active) return;
        setGroups(groupData.groups || []);
        setContacts(contactData.contacts || []);
        setTotalContacts(Number(contactData.total_count || 0));
      })
      .catch((e) => active && setError(e.message))
      .finally(() => active && setLoading(false));
    return () => { active = false; };
  }, [filterGroupId, searchTerm, page]);

  async function handleCreateGroup(event) {
    event.preventDefault();
    setGroupBusy(true); setError(""); setNotice("");
    try {
      const result = await emailApi("/contact-groups", {
        method: "POST",
        body: JSON.stringify(newGroup),
      });
      await loadGroups();
      setForm((s) => ({ ...s, contact_group_id: String(result.contact_group_id) }));
      setImportGroupId(String(result.contact_group_id));
      setFilterGroupId(String(result.contact_group_id));
      setPage(0);
      setNewGroup({ group_name: "", description: "" });
      setNotice(`Group “${result.group_name}” created.`);
    } catch (e) { setError(e.message); }
    finally { setGroupBusy(false); }
  }

  async function handleDeleteGroup(group) {
    if (!window.confirm(`Delete the empty group “${group.group_name}”?`)) return;
    setError(""); setNotice("");
    try {
      await emailApi(`/contact-groups/${group.contact_group_id}`, { method: "DELETE" });
      if (filterGroupId === String(group.contact_group_id)) {
        setFilterGroupId("");
        setPage(0);
      }
      await loadGroups();
      setNotice("Contact group deleted.");
    } catch (e) { setError(e.message); }
  }

  async function handleSubmit(event) {
    event.preventDefault();
    const email = form.email.trim();
    const phone = form.phone_number.trim();
    if (!email && !phone) {
      setError("Enter at least an email address or a phone number.");
      return;
    }
    if (!form.contact_group_id) {
      setError("Select a contact group before saving this contact.");
      return;
    }
    if (email && (!form.consent_confirmed || !form.consent_source.trim())) {
      setError("For email contacts, confirm marketing permission and provide its consent source.");
      return;
    }

    setBusy(true); setError(""); setNotice("");
    try {
      await emailApi("/contacts", {
        method: "POST",
        body: JSON.stringify({ contacts: [{
          ...form,
          email: email || null,
          phone_number: phone || null,
          contact_group_id: Number(form.contact_group_id),
        }] }),
      });
      setNotice("Contact saved to the selected group.");
      setForm({ ...EMPTY_CONTACT, contact_group_id: form.contact_group_id });
      setPage(0);
      await refreshData();
    } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }

  async function handleImport(event) {
    event.preventDefault();
    if (!importFile || !importGroupId) return;
    setBusy(true); setError(""); setNotice("");
    try {
      const body = new FormData();
      body.append("file", importFile);
      body.append("contact_group_id", importGroupId);
      body.append("consent_confirmed", importConsent ? "true" : "false");
      body.append("consent_source", importSource);
      const result = await emailApi("/contacts/import", { method: "POST", body });
      setNotice(`Import complete: ${result.inserted} new, ${result.updated} updated, ${result.skipped} skipped.`);
      setImportFile(null);
      setImportConsent(false);
      setPage(0);
      await refreshData(filterGroupId);
    } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }

  async function moveContact(contactId, nextGroupId) {
    if (!nextGroupId) return;
    setMovingContact(contactId); setError(""); setNotice("");
    try {
      await emailApi(`/contacts/${contactId}/group`, {
        method: "PATCH",
        body: JSON.stringify({ contact_group_id: Number(nextGroupId) }),
      });
      setNotice("Contact moved to the selected group.");
      await refreshData();
    } catch (e) { setError(e.message); }
    finally { setMovingContact(null); }
  }

  async function unsubscribeContact(contactId) {
    if (!window.confirm("Revoke this contact’s email marketing consent? They will be excluded from future email campaigns.")) return;
    setBusyContact(contactId); setError(""); setNotice("");
    try {
      await emailApi(`/contacts/${contactId}`, { method: "DELETE" });
      setNotice("Email consent revoked. The universal contact record has been retained.");
      await loadContacts();
    } catch (e) { setError(e.message); }
    finally { setBusyContact(null); }
  }

  return (
    <main className="campaign-email-page">
      <div className="campaign-email-topline">
        <div><span className="campaign-email-eyebrow">CAMPAIGN WORKSPACE / UNIVERSAL AUDIENCE</span><h1>Contacts</h1><p>One shared contact book for email today and WhatsApp or SMS channels later.</p></div>
        <Link className="campaign-secondary-button" to="/campaign/email">Back to overview</Link>
      </div>
      <nav className="campaign-email-nav"><Link to="/campaign/email">Overview</Link><Link to="/campaign/email/senders">Gmail SMTP</Link><Link className="active" to="/campaign/email/contacts">Contacts</Link><Link to="/campaign/email/campaigns">Campaign history</Link></nav>
      {error && <div className="campaign-alert error" role="alert">{error}</div>}
      {notice && <div className="campaign-alert success" role="status">{notice}</div>}

      <section className="campaign-email-panel">
        <div className="campaign-panel-heading"><div><h2>Contact groups</h2><p>Create groups such as Customers, Leads, VIP Clients or Event Registrations. Each contact belongs to one group.</p></div></div>
        <form className="campaign-form-grid" onSubmit={handleCreateGroup}>
          <label>Group name<input value={newGroup.group_name} onChange={(e) => setNewGroup((s) => ({ ...s, group_name: e.target.value }))} placeholder="e.g. Existing Customers" minLength={2} maxLength={120} required /></label>
          <label>Group description (optional)<input value={newGroup.description} onChange={(e) => setNewGroup((s) => ({ ...s, description: e.target.value }))} placeholder="Describe who belongs in this group" maxLength={500} /></label>
          <div className="campaign-form-actions"><button className="campaign-primary-button" disabled={groupBusy}>{groupBusy ? "Creating…" : "Create group"}</button></div>
        </form>
        {groups.length > 0 && <div className="campaign-contact-picker" style={{ marginTop: 16 }}>
          {groups.map((group) => <div key={group.contact_group_id} className="campaign-contact-option" style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <span><strong>{group.group_name}</strong><small>{Number(group.contact_count || 0).toLocaleString("en-IN")} contacts · {Number(group.eligible_email_count || 0).toLocaleString("en-IN")} eligible email contacts</small></span>
            <button type="button" className="campaign-text-button" onClick={() => handleDeleteGroup(group)} disabled={Number(group.contact_count || 0) > 0}>Delete empty group</button>
          </div>)}
        </div>}
      </section>

      <section className="campaign-email-panel">
        <div className="campaign-panel-heading"><div><h2>Add an individual contact</h2><p>At least one channel identifier is required. Email marketing consent is collected separately from phone details.</p></div></div>
        {groups.length === 0 && <div className="campaign-alert warning">Create a contact group above before adding contacts.</div>}
        <form className="campaign-form-grid" onSubmit={handleSubmit}>
          <label>Email address (optional)<input type="email" value={form.email} onChange={(e) => setForm((s) => ({ ...s, email: e.target.value }))} placeholder="customer@example.com" /></label>
          <label>Phone number (optional)<input type="tel" value={form.phone_number} onChange={(e) => setForm((s) => ({ ...s, phone_number: e.target.value }))} placeholder="+919876543210" /></label>
          <label>First name<input value={form.first_name} onChange={(e) => setForm((s) => ({ ...s, first_name: e.target.value }))} maxLength={120} /></label>
          <label>Last name<input value={form.last_name} onChange={(e) => setForm((s) => ({ ...s, last_name: e.target.value }))} maxLength={120} /></label>
          <label>Contact group<select value={form.contact_group_id} onChange={(e) => setForm((s) => ({ ...s, contact_group_id: e.target.value }))} required><option value="">Choose a group</option>{groups.map((g) => <option key={g.contact_group_id} value={g.contact_group_id}>{g.group_name}</option>)}</select></label>
          {form.email.trim() && <>
            <label>Consent source<input value={form.consent_source} onChange={(e) => setForm((s) => ({ ...s, consent_source: e.target.value }))} placeholder="Website signup, event registration, etc." required /></label>
            <label className="campaign-consent-check"><input type="checkbox" checked={form.consent_confirmed} onChange={(e) => setForm((s) => ({ ...s, consent_confirmed: e.target.checked }))} required /><span>I confirm this person has permission to receive marketing emails.</span></label>
          </>}
          <div className="campaign-form-actions"><button className="campaign-primary-button" disabled={busy || groups.length === 0}>{busy ? "Saving…" : "Save contact"}</button></div>
        </form>
      </section>

      <section className="campaign-email-panel">
        <div className="campaign-panel-heading"><div><h2>Import contacts from Excel or CSV</h2><p>Supported columns: <code>email</code>, <code>phone_number</code> (or <code>phone</code> / <code>mobile</code>), <code>first_name</code>, <code>last_name</code>. At least email or phone is required per row.</p></div></div>
        <form className="campaign-form-grid" onSubmit={handleImport}>
          <label>Excel or CSV file<input type="file" accept=".csv,.xlsx,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" onChange={(e) => setImportFile(e.target.files?.[0] || null)} required /></label>
          <label>Assign all imported rows to<select value={importGroupId} onChange={(e) => setImportGroupId(e.target.value)} required><option value="">Choose a group</option>{groups.map((g) => <option key={g.contact_group_id} value={g.contact_group_id}>{g.group_name}</option>)}</select></label>
          <label>Consent source for rows containing email<input value={importSource} onChange={(e) => setImportSource(e.target.value)} placeholder="Existing customer opt-in records" /></label>
          <label className="campaign-consent-check"><input type="checkbox" checked={importConsent} onChange={(e) => setImportConsent(e.target.checked)} /><span>I confirm that every email address in this file has valid marketing permission. Required when the file contains email addresses.</span></label>
          <div className="campaign-form-actions"><button className="campaign-primary-button" disabled={busy || !importFile || !importGroupId}>{busy ? "Importing…" : "Import contacts"}</button></div>
        </form>
        <p className="campaign-muted" style={{ marginTop: 10 }}>Maximum 5 MB and 10,000 rows. For Excel, format phone-number cells as Text to preserve leading zeros and country codes.</p>
      </section>

      <section className="campaign-email-panel">
        <div className="campaign-panel-heading"><div><h2>Universal contact list</h2><p>Showing {contacts.length.toLocaleString("en-IN")} of {totalContacts.toLocaleString("en-IN")} matching contacts.</p></div>
          <label>Filter by group<select value={filterGroupId} onChange={(e) => { setFilterGroupId(e.target.value); setPage(0); }}><option value="">All groups</option>{groups.map((g) => <option key={g.contact_group_id} value={g.contact_group_id}>{g.group_name}</option>)}</select></label>
        </div>
        <form className="campaign-form-grid" onSubmit={(e) => { e.preventDefault(); setPage(0); setSearchTerm(searchInput.trim()); }}>
          <label>Search contacts<input value={searchInput} onChange={(e) => setSearchInput(e.target.value)} placeholder="Search name, email or phone" /></label>
          <div className="campaign-form-actions" style={{ display: "flex", gap: 8, alignItems: "end" }}>
            <button className="campaign-primary-button" type="submit">Search</button>
            <button className="campaign-secondary-button" type="button" onClick={() => { setSearchInput(""); setSearchTerm(""); setPage(0); }}>Clear</button>
          </div>
        </form>
        {loading ? <div className="campaign-loading">Loading contacts…</div> : contacts.length === 0 ? <p className="campaign-muted">No contacts match this search and group filter.</p> : <div className="campaign-table-wrap"><table className="campaign-table"><thead><tr><th>Contact</th><th>Group</th><th>Email permission</th><th>Added</th><th>Action</th></tr></thead><tbody>{contacts.map((c) => <tr key={c.contact_id}>
          <td><strong>{[c.first_name, c.last_name].filter(Boolean).join(" ") || "Unnamed contact"}</strong><small>{c.email || "No email address"}</small><small>{c.phone_number || "No phone number"}</small></td>
          <td><select aria-label={`Group for ${c.email || c.phone_number || `contact ${c.contact_id}`}`} value={c.contact_group_id} disabled={movingContact === c.contact_id} onChange={(e) => moveContact(c.contact_id, e.target.value)}>{groups.map((g) => <option key={g.contact_group_id} value={g.contact_group_id}>{g.group_name}</option>)}</select></td><td>{c.email ? <><span className={`campaign-status status-${c.consent_status}`}>{c.consent_status}</span><small>{c.consent_source}</small></> : <span className="campaign-muted">Not applicable</span>}</td>
          <td>{c.created_at_formatted || "—"}</td><td>{c.email && c.consent_status === "subscribed" ? <button className="campaign-text-button" onClick={() => unsubscribeContact(c.contact_id)} disabled={busyContact === c.contact_id}>{busyContact === c.contact_id ? "Updating…" : "Unsubscribe"}</button> : "—"}</td>
        </tr>)}</tbody></table></div>}
        {totalContacts > PAGE_SIZE && <div className="campaign-composer-footer" style={{ justifyContent: "space-between" }}>
          <p>Page {page + 1} of {Math.max(1, Math.ceil(totalContacts / PAGE_SIZE))}</p>
          <div style={{ display: "flex", gap: 8 }}>
            <button type="button" className="campaign-secondary-button" disabled={page === 0 || loading} onClick={() => setPage((current) => Math.max(0, current - 1))}>Previous</button>
            <button type="button" className="campaign-secondary-button" disabled={(page + 1) * PAGE_SIZE >= totalContacts || loading} onClick={() => setPage((current) => current + 1)}>Next</button>
          </div>
        </div>}
      </section>
    </main>
  );
}
