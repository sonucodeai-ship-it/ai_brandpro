import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { emailApi } from "../services/email_api";
import "../styles/campaign_email.css";
const count = (value) => Number(value || 0).toLocaleString("en-IN");

export default function Campaigns() {
  const [campaigns,setCampaigns] = useState([]);
  const [loading,setLoading] = useState(true);
  const [busyId,setBusyId] = useState(null);
  const [error,setError] = useState("");
  const [notice,setNotice] = useState("");
  const [params] = useSearchParams();
  async function load() { const result = await emailApi("/campaigns"); setCampaigns(result.campaigns || []); }
  useEffect(() => { load().catch((e)=>setError(e.message)).finally(()=>setLoading(false)); if(params.get("created")) setNotice(`Campaign #${params.get("created")} has been queued or scheduled.`); }, []);
  async function action(id,kind) {
    setBusyId(id); setError(""); setNotice("");
    try { await emailApi(`/campaigns/${id}/${kind}`,{method:"POST"}); setNotice(`Campaign ${kind === "cancel" ? "cancelled" : kind === "pause" ? "paused" : "resumed"}.`); await load(); }
    catch(e){setError(e.message);} finally{setBusyId(null);}
  }
  return (
    <main className="campaign-email-page">
      <div className="campaign-email-topline"><div><span className="campaign-email-eyebrow">EMAIL WORKSPACE / HISTORY</span><h1>Campaign history</h1><p>Review campaign progress and Gmail SMTP acceptance results.</p></div><Link className="campaign-primary-button" to="/campaign/email/campaigns/new">Create campaign</Link></div>
      <nav className="campaign-email-nav"><Link to="/campaign/email">Overview</Link><Link to="/campaign/email/senders">Gmail SMTP</Link><Link to="/campaign/email/contacts">Contacts</Link><Link className="active" to="/campaign/email/campaigns">Campaign history</Link></nav>
      {error && <div className="campaign-alert error" role="alert">{error}</div>}{notice && <div className="campaign-alert success" role="status">{notice}</div>}
      <section className="campaign-email-panel">
        {loading ? <div className="campaign-loading">Loading campaigns…</div> : campaigns.length === 0 ? <div className="campaign-empty-state"><strong>No campaigns yet</strong><p>Your campaigns will appear here.</p><Link to="/campaign/email/campaigns/new">Create your first campaign</Link></div> :
          <div className="campaign-table-wrap"><table className="campaign-table"><thead><tr><th>Campaign</th><th>State</th><th>Recipients</th><th>SMTP accepted</th><th>Failed</th><th>Skipped</th><th>Actions</th></tr></thead><tbody>{campaigns.map((item)=><tr key={item.campaign_id}>
            <td><strong>{item.name}</strong><small>{item.subject}</small><small>{item.from_email}</small></td>
            <td><span className={`campaign-status status-${item.status}`}>{item.status}</span>{item.pause_reason && <small>{item.pause_reason.replaceAll("_"," ")}</small>}</td>
            <td>{count(item.total_recipients)}</td><td>{count(item.sent_count)}</td><td>{count(item.failed_count)}</td><td>{count(item.skipped_count)}</td>
            <td className="campaign-action-cell">{["scheduled","sending"].includes(item.status) && <><button className="campaign-text-button" onClick={()=>action(item.campaign_id,"pause")} disabled={busyId===item.campaign_id}>Pause</button><button className="campaign-text-button" onClick={()=>action(item.campaign_id,"cancel")} disabled={busyId===item.campaign_id}>Cancel</button></>}{item.status==="paused" && <><button className="campaign-text-button" onClick={()=>action(item.campaign_id,"resume")} disabled={busyId===item.campaign_id}>Resume</button><button className="campaign-text-button" onClick={()=>action(item.campaign_id,"cancel")} disabled={busyId===item.campaign_id}>Cancel</button></>}</td>
          </tr>)}</tbody></table></div>}
      </section>
      <p className="campaign-muted">“SMTP accepted” means Gmail accepted the message for relay. Gmail SMTP does not provide the delivery, bounce, complaint, open or click event webhooks needed to verify final inbox delivery.</p>
    </main>
  );
}
