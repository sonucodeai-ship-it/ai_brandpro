import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { emailApi } from "../services/email_api";
import "../styles/campaign_email.css";

const number = (value) => Number(value || 0).toLocaleString("en-IN");

export default function EmailDashboard() {
  const [overview, setOverview] = useState(null);
  const [campaigns, setCampaigns] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    Promise.all([emailApi("/overview"), emailApi("/campaigns")])
      .then(([summary, data]) => { if (active) { setOverview(summary); setCampaigns(data.campaigns || []); } })
      .catch((err) => active && setError(err.message || "Unable to load email workspace."))
      .finally(() => active && setLoading(false));
    return () => { active = false; };
  }, []);
  const stats = [
    ["Campaigns", overview?.campaigns],
    ["Eligible contacts", overview?.subscribed_contacts],
    ["Connected Gmail accounts", overview?.connected_smtp_accounts],
    ["SMTP accepted", overview?.email_totals?.sent],
  ];
  return (
    <main className="campaign-email-page">
      <div className="campaign-email-topline"><div><span className="campaign-email-eyebrow">CAMPAIGN STUDIO / EMAIL</span><h1>Email workspace</h1><p>Create permission-based campaigns through a connected Gmail or Google Workspace mailbox.</p></div><Link className="campaign-primary-button" to="/campaign/email/campaigns/new">Create campaign</Link></div>
      <nav className="campaign-email-nav"><Link className="active" to="/campaign/email">Overview</Link><Link to="/campaign/email/senders">Gmail SMTP</Link><Link to="/campaign/email/contacts">Contacts</Link><Link to="/campaign/email/campaigns">Campaign history</Link><Link to="/campaign">All channels</Link></nav>
      {error && <div className="campaign-alert error" role="alert">{error}</div>}
      {loading ? <div className="campaign-loading">Loading email workspace…</div> : <>
        <section className="campaign-stat-grid">{stats.map(([label,value]) => <article className="campaign-stat-card" key={label}><span>{label}</span><strong>{number(value)}</strong></article>)}</section>
        <div className="campaign-alert warning">Gmail is designed for personal and business mailbox use, not high-volume email marketing. The default safety cap is {number(overview?.gmail_daily_soft_limit)} SMTP-accepted messages per account in a rolling 24-hour window. Gmail may enforce lower limits, and messages accepted by SMTP are not confirmed inbox deliveries.</div>
        <section className="campaign-email-panel"><div className="campaign-panel-heading"><div><h2>Recent campaigns</h2><p>Campaign status and messages accepted by Gmail SMTP.</p></div><Link to="/campaign/email/campaigns">View all</Link></div>
          {campaigns.length === 0 ? <div className="campaign-empty-state"><span className="campaign-empty-icon">✉</span><strong>Your first email campaign starts here</strong><p>Connect Gmail, add opted-in contacts and create a campaign.</p><div className="campaign-empty-actions"><Link to="/campaign/email/senders">Connect Gmail</Link><Link to="/campaign/email/contacts">Add contacts</Link></div></div> :
            <div className="campaign-table-wrap"><table className="campaign-table"><thead><tr><th>Campaign</th><th>Status</th><th>Recipients</th><th>SMTP accepted</th><th>Failed</th></tr></thead><tbody>{campaigns.slice(0,5).map((item) => <tr key={item.campaign_id}><td><strong>{item.name}</strong><small>{item.subject}</small></td><td><span className={`campaign-status status-${item.status}`}>{item.status}</span></td><td>{number(item.total_recipients)}</td><td>{number(item.sent_count)}</td><td>{number(item.failed_count)}</td></tr>)}</tbody></table></div>}
        </section>
        <section className="campaign-setup-grid"><Link to="/campaign/email/senders" className="campaign-setup-card"><span>01</span><strong>Connect Gmail SMTP</strong><p>Verify a Google App Password and securely save the connection.</p></Link><Link to="/campaign/email/contacts" className="campaign-setup-card"><span>02</span><strong>Build your contact list</strong><p>Import only recipients who have explicitly opted in.</p></Link><Link to="/campaign/email/campaigns/new" className="campaign-setup-card"><span>03</span><strong>Create a campaign</strong><p>Choose the audience, message and schedule.</p></Link></section>
      </>}
    </main>
  );
}
