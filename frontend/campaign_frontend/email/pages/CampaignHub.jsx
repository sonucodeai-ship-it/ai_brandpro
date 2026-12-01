import { Navigate, useNavigate } from "react-router-dom";
import { requireCampaignLogin } from "../services/email_api";
import "../styles/campaign_email.css";

const channels = [
  {
    key: "email",
    title: "Email Campaigns",
    description: "Create and schedule smaller, permission-based campaigns through a connected Gmail SMTP account.",
    eyebrow: "AVAILABLE",
    icon: "✉",
    active: true,
    path: "/campaign/email",
  },
  {
    key: "whatsapp",
    title: "WhatsApp Campaigns",
    description: "Reach customers through approved WhatsApp Business messaging workflows.",
    eyebrow: "COMING SOON",
    icon: "◉",
    active: false,
  },
  {
    key: "sms",
    title: "SMS Campaigns",
    description: "Plan and deliver customer notifications and text-message campaigns.",
    eyebrow: "COMING SOON",
    icon: "▤",
    active: false,
  },
];

export default function CampaignHub() {
  const navigate = useNavigate();
  if (!requireCampaignLogin()) {
    return <Navigate to="/login" replace />;
  }

  return (
    <main className="campaign-email-page campaign-hub-page">
      <section className="campaign-email-heading">
        <span className="campaign-email-eyebrow">AI BRANDPLUS · CAMPAIGN STUDIO</span>
        <h1>Campaigns</h1>
        <p>Choose a communication channel to plan, launch and measure customer campaigns.</p>
      </section>

      <section className="campaign-channel-grid" aria-label="Campaign channels">
        {channels.map((channel) => (
          <button
            type="button"
            key={channel.key}
            className={`campaign-channel-card ${channel.active ? "is-active" : "is-disabled"}`}
            onClick={() => channel.active && navigate(channel.path)}
            disabled={!channel.active}
          >
            <span className="campaign-channel-card-top">
              <span className={`campaign-channel-icon icon-${channel.key}`} aria-hidden="true">{channel.icon}</span>
              <span className={`campaign-channel-status ${channel.active ? "available" : "soon"}`}>{channel.eyebrow}</span>
            </span>
            <span className="campaign-channel-copy">
              <strong>{channel.title}</strong>
              <span>{channel.description}</span>
            </span>
            <span className="campaign-channel-action">{channel.active ? "Open workspace →" : "Not available yet"}</span>
          </button>
        ))}
      </section>

      <p className="campaign-email-note">
        Email uses Gmail SMTP and a MySQL-backed sending queue. Gmail account limits still apply; this is not a high-volume email delivery service.
      </p>
    </main>
  );
}
