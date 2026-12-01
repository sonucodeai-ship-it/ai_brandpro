import { useCallback, useEffect, useMemo, useState } from "react";
import QRCode from "qrcode";
import html2canvas from "html2canvas";
import { qrApi } from "./qrApi";
import "./your_qr.css";

const initialForm = { qr_name: "", dashboard_id: "", website_version_id: "" };
const POSTER_SCHEMA_VERSION = 11;

function escapeHTML(value) {
  return String(value ?? "").replace(/[&<>"']/g, (character) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  }[character]));
}

function qrFilename(qr) {
  const safeName = String(qr?.qr_name || "qr-code")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-|-$/g, "");
  return `ai-brand-plus-qr-${safeName || qr?.qr_id || "code"}.png`;
}

function formatDate(value) {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" });
}

function downloadBlobUrl(url, filename) {
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
}

export default function YourQRs({ getQrLandingUrl }) {
  const [qrCodes, setQrCodes] = useState([]);
  const [resources, setResources] = useState({ dashboards: [], website_versions: [], business: {} });
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [modalOpen, setModalOpen] = useState(false);
  const [editingQR, setEditingQR] = useState(null);
  const [form, setForm] = useState(initialForm);
  const [deletingId, setDeletingId] = useState(null);
  const [downloadingId, setDownloadingId] = useState(null);
  const [designQR, setDesignQR] = useState(null);
  const [animatedDesign, setAnimatedDesign] = useState(null);
  const [designLoading, setDesignLoading] = useState(false);
  const [designError, setDesignError] = useState("");
  const [posterOrientation, setPosterOrientation] = useState("landscape");
  const [plainQR, setPlainQR] = useState(null);
  const [qrPreviewDataUrl, setQrPreviewDataUrl] = useState("");
  const [qrPreviewLoading, setQrPreviewLoading] = useState(false);
  const [qrPreviewError, setQrPreviewError] = useState("");

  const loadData = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const [resourceData, qrData] = await Promise.all([qrApi.resources(), qrApi.list()]);
      setResources(resourceData);
      setQrCodes(qrData.qr_codes || []);
    } catch (err) {
      setError(err.message || "Unable to load your QR codes.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { loadData(); }, [loadData]);

  const websiteOptions = useMemo(() => resources.website_versions || [], [resources.website_versions]);
  const savedPosterOrientation = animatedDesign?.orientation || "landscape";
  const orientationChanged = Boolean(animatedDesign && posterOrientation !== savedPosterOrientation);

  const openCreate = () => {
    setEditingQR(null);
    setForm({
      ...initialForm,
      dashboard_id: resources.dashboards?.[0]?.dashboard_id ? String(resources.dashboards[0].dashboard_id) : "",
      website_version_id: websiteOptions[0]?.website_version_id ? String(websiteOptions[0].website_version_id) : "",
    });
    setError("");
    setNotice("");
    setModalOpen(true);
  };

  const openManage = (qr) => {
    setEditingQR(qr);
    setForm({ qr_name: qr.qr_name || "", dashboard_id: String(qr.dashboard_id), website_version_id: String(qr.website_version_id) });
    setError("");
    setNotice("");
    setModalOpen(true);
  };

  const saveQR = async (event) => {
    event.preventDefault();
    setError("");
    setNotice("");
    if (!form.dashboard_id || !form.website_version_id) {
      setError("Choose a review dashboard and a specific showcase version.");
      return;
    }
    setSaving(true);
    try {
      const payload = {
        qr_name: form.qr_name.trim(),
        dashboard_id: Number(form.dashboard_id),
        website_version_id: Number(form.website_version_id),
      };
      if (editingQR) {
        await qrApi.update(editingQR.qr_id, payload);
        setNotice("QR configuration updated. Your existing printed QR remains valid.");
      } else {
        await qrApi.create(payload);
        setNotice("QR created successfully. You can download it from its card.");
      }
      setModalOpen(false);
      await loadData();
    } catch (err) {
      setError(err.message || "Unable to save QR configuration.");
    } finally {
      setSaving(false);
    }
  };

  const buildQRDataUrl = async (qr, width = 1200) => {
    if (!qr?.qr_token) throw new Error("This QR code does not have a valid token.");
    const publicUrl = getQrLandingUrl(
      qr.business_name || resources.business?.business_name,
      qr.qr_token
    );
    return QRCode.toDataURL(publicUrl, {
      errorCorrectionLevel: "H",
      margin: 3,
      width,
      color: { dark: "#101828", light: "#FFFFFF" },
    });
  };

  const openQROptions = async (qr) => {
    setPlainQR(qr);
    setQrPreviewDataUrl("");
    setQrPreviewError("");
    setQrPreviewLoading(true);
    try {
      const dataUrl = await buildQRDataUrl(qr, 900);
      setQrPreviewDataUrl(dataUrl);
    } catch (err) {
      setQrPreviewError(err.message || "Unable to prepare the QR preview.");
    } finally {
      setQrPreviewLoading(false);
    }
  };

  const viewQR = async () => {
    if (!plainQR) return;

    // Open synchronously in the click gesture to avoid popup blockers.
    const previewWindow = window.open("about:blank", "_blank");
    if (!previewWindow) {
      setQrPreviewError("Your browser blocked the QR preview. Allow popups and try again.");
      return;
    }

    try {
      const dataUrl = qrPreviewDataUrl || await buildQRDataUrl(plainQR, 1200);
      const businessName = escapeHTML(
        plainQR.business_name || resources.business?.business_name || "Our Business"
      );
      const qrName = escapeHTML(plainQR.qr_name || "Business QR code");
      previewWindow.document.open();
      previewWindow.document.write(`<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <meta name="color-scheme" content="light">
  <title>${qrName} — QR Code</title>
  <style>
    *{box-sizing:border-box}html,body{margin:0;min-height:100%;font-family:Inter,Arial,sans-serif}
    body{display:grid;place-items:center;padding:28px;background:#f4f6fb;color:#172033}
    main{width:min(100%,520px);padding:32px;border:1px solid #e4e8f0;border-radius:22px;background:#fff;text-align:center;box-shadow:0 18px 55px #17203312}
    h1{margin:0 0 8px;font-size:24px;letter-spacing:-.5px}p{margin:0;color:#667085;font-size:14px;line-height:1.6}
    img{display:block;width:min(100%,360px);height:auto;margin:26px auto 18px;image-rendering:pixelated}
    .hint{font-size:12px}
    @media print{body{padding:0;background:#fff}main{border:0;box-shadow:none;width:100%;padding:0}img{width:320px}}
  </style>
</head>
<body><main><h1>${qrName}</h1><p>${businessName}</p><img src="${dataUrl}" alt="Scannable QR code for ${qrName}"><p class="hint">Scan this QR code with your phone camera.</p></main></body>
</html>`);
      previewWindow.document.close();
    } catch (err) {
      previewWindow.close();
      setQrPreviewError(err.message || "Unable to open the QR preview.");
    }
  };

  const downloadQR = async (qr) => {
    setDownloadingId(qr.qr_id);
    setQrPreviewError("");
    setError("");
    try {
      const dataUrl = await buildQRDataUrl(qr, 1024);
      downloadBlobUrl(dataUrl, qrFilename(qr));
    } catch (err) {
      setQrPreviewError(err.message || "Unable to download QR image.");
    } finally {
      setDownloadingId(null);
    }
  };

  const openAnimatedQR = async (qr) => {
    setDesignQR(qr);
    setAnimatedDesign(null);
    setPosterOrientation("landscape");
    setDesignError("");
    setDesignLoading(true);
    try {
      const result = await qrApi.getAnimatedDesign(qr.qr_id);
      let savedDesign = result.animated_qr || null;

      // Upgrade any saved poster from an older schema to the current
      // application-owned deterministic template.
      if (Number(savedDesign?.schema_version) !== POSTER_SCHEMA_VERSION) {
        const preferredOrientation = savedDesign?.orientation === "portrait" ? "portrait" : "landscape";
        const generated = await qrApi.generateAnimatedDesign(qr.qr_id, preferredOrientation);
        savedDesign = generated.animated_qr || null;
      }

      if (!savedDesign?.html || !savedDesign?.css) {
        throw new Error("The QR poster template could not be prepared. Please try again.");
      }
      setAnimatedDesign(savedDesign);
      setPosterOrientation(savedDesign.orientation === "portrait" ? "portrait" : "landscape");
    } catch (err) {
      setDesignError(err.message || "Unable to load the QR poster.");
    } finally {
      setDesignLoading(false);
    }
  };

  const generateAnimatedQR = async () => {
    if (!designQR || designLoading) return;
    setDesignLoading(true);
    setDesignError("");
    try {
      const result = await qrApi.generateAnimatedDesign(designQR.qr_id, posterOrientation);
      setAnimatedDesign(result.animated_qr);
      setPosterOrientation(result.animated_qr?.orientation || posterOrientation);
      await loadData();
    } catch (err) {
      setDesignError(err.message || "Unable to generate the QR poster.");
    } finally {
      setDesignLoading(false);
    }
  };

  const buildAnimatedPosterHTML = async () => {
    if (!designQR || !animatedDesign?.html || !animatedDesign?.css) {
      throw new Error("Prepare the business QR poster first.");
    }
    const orientation = animatedDesign.orientation === "portrait" ? "portrait" : "landscape";
    const isPortrait = orientation === "portrait";
    const pageWidth = isPortrait ? 210 : 297;
    const pageHeight = isPortrait ? 297 : 210;
    const businessName = designQR.business_name || resources.business?.business_name || "Our Business";
    const publicUrl = getQrLandingUrl(businessName, designQR.qr_token);
    const qrDataUrl = await QRCode.toDataURL(publicUrl, {
      errorCorrectionLevel: "H", margin: 4, width: 1200,
      color: { dark: "#111111", light: "#FFFFFF" },
    });
    const escapeHTML = (value) => String(value ?? "").replace(/[&<>"']/g, (c) => ({
      "&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;",
    }[c]));
    const qrImage = `<img class="qr-poster-code" src="${qrDataUrl}" alt="Scan to connect with ${escapeHTML(businessName)}">`;
    // Match the trusted QR slot structurally so HTML serialization differences
    // do not break poster rendering.
    const slotPattern = /<div\b(?=[^>]*\bdata-qr-code-slot(?:\s*=\s*(?:""|''))?(?=\s|\/?>))[^>]*>\s*<\/div>/i;
    if (!slotPattern.test(animatedDesign.html)) {
      throw new Error("The poster template is missing its QR placement. Please regenerate the poster.");
    }
    const orientationClass = animatedDesign.orientation === "portrait" ? "qr-poster-portrait" : "qr-poster-landscape";
    const posterMarkup = animatedDesign.html
      .replace(slotPattern, `<div class="qr-poster-qr-slot">${qrImage}</div>`)
      .replace(/<main\b([^>]*)class="([^"]*)"/, (_match, before, classes) => `<main${before}class="${classes} ${orientationClass}"`);
    const title = escapeHTML(businessName);
    return `<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light"><title>${title} — QR Poster</title>
<style>
*{box-sizing:border-box}
html,body{margin:0;min-height:100%;font-family:Arial,Helvetica,sans-serif}
body{min-height:100vh;padding:28px 16px;background:#eef0f5;display:flex;align-items:center;justify-content:center}
.qr-print-stage{width:100%;display:flex;justify-content:center;align-items:center}
${animatedDesign.css}
/* The backend owns the reference composition. Keep only QR image sizing and A4 canvas rules here. */
.qr-poster .qr-poster-qr-slot{display:grid!important;width:100%!important;height:100%!important;max-width:none!important;aspect-ratio:1/1!important;min-width:0!important;min-height:0!important;place-items:center!important;padding:7%!important;background:#fff!important;border:0!important;border-radius:0!important;box-shadow:none!important;overflow:hidden!important;box-sizing:border-box!important}
.qr-poster .qr-poster-code{display:block!important;width:100%!important;height:100%!important;max-width:100%!important;max-height:100%!important;object-fit:contain!important;image-rendering:pixelated!important}
/* Preview and print canvas follow the selected A4 orientation. */
.qr-poster{display:block!important;position:relative!important;width:min(${isPortrait ? 793.7 : 1122.52}px,calc(100vw - 48px))!important;height:auto!important;min-height:0!important;max-height:none!important;aspect-ratio:${pageWidth} / ${pageHeight}!important;overflow:hidden!important;margin:0 auto!important;box-sizing:border-box!important}
@page{size:A4 ${orientation};margin:8mm}
@media print{
  html,body{width:${isPortrait ? 194 : 281}mm!important;height:${isPortrait ? 281 : 194}mm!important;min-height:${isPortrait ? 281 : 194}mm!important;margin:0!important;padding:0!important;background:#fff!important;display:block!important;overflow:hidden!important;-webkit-print-color-adjust:exact!important;print-color-adjust:exact!important}
  .qr-print-stage{display:block!important;width:${isPortrait ? 194 : 281}mm!important;height:${isPortrait ? 281 : 194}mm!important;margin:0!important;padding:0!important;overflow:hidden!important}
  .qr-poster{width:${isPortrait ? 194 : 281}mm!important;height:${isPortrait ? 281 : 194}mm!important;min-height:${isPortrait ? 281 : 194}mm!important;max-height:${isPortrait ? 281 : 194}mm!important;max-width:none!important;aspect-ratio:auto!important;margin:0!important;overflow:hidden!important;box-shadow:none!important;break-inside:avoid!important;page-break-inside:avoid!important}
}
</style></head><body><div class="qr-print-stage">${posterMarkup}</div></body></html>`;
  };

  const viewAnimatedQR = async () => {
    // Open synchronously from the click handler so browser popup blockers do not
    // block the preview while the QR image is being prepared asynchronously.
    const previewWindow = window.open("about:blank", "_blank");
    if (!previewWindow) {
      setDesignError("Your browser blocked the preview popup. Allow popups and try again.");
      return;
    }
    try {
      const html = await buildAnimatedPosterHTML();
      previewWindow.document.open();
      previewWindow.document.write(html);
      previewWindow.document.close();
    } catch (err) {
      previewWindow.close();
      setDesignError(err.message || "Unable to preview the QR poster.");
    }
  };

  const downloadAnimatedQR = async () => {
    if (!designQR || downloadingId === designQR.qr_id) return;
    setDownloadingId(designQR.qr_id);
    setDesignError("");

    let renderFrame;
    try {
      const html = await buildAnimatedPosterHTML();

      // A4 at 300 DPI. Swap dimensions for portrait while preserving the fixed application template.
      const isPortrait = animatedDesign.orientation === "portrait";
      const cssWidth = isPortrait ? 793.70 : 1122.52;
      const cssHeight = isPortrait ? 1122.52 : 793.70;
      const outputWidth = isPortrait ? 2480 : 3508;
      const outputHeight = isPortrait ? 3508 : 2480;
      const scale = outputWidth / cssWidth;

      renderFrame = document.createElement("iframe");
      renderFrame.setAttribute("aria-hidden", "true");
      renderFrame.tabIndex = -1;
      Object.assign(renderFrame.style, {
        position: "fixed",
        left: "-12000px",
        top: "0",
        width: "1170px",
        height: "850px",
        border: "0",
        visibility: "hidden",
        pointerEvents: "none",
      });
      document.body.appendChild(renderFrame);

      const frameDocument = renderFrame.contentDocument;
      if (!frameDocument) throw new Error("Unable to prepare the poster renderer.");
      frameDocument.open();
      frameDocument.write(html);
      frameDocument.close();

      await new Promise((resolve, reject) => {
        const frameWindow = renderFrame.contentWindow;
        if (!frameWindow) {
          reject(new Error("The poster renderer is unavailable."));
          return;
        }
        if (frameDocument.readyState === "complete") resolve();
        else {
          frameWindow.addEventListener("load", resolve, { once: true });
          window.setTimeout(() => reject(new Error("The poster took too long to render.")), 15000);
        }
      });

      // Wait for fonts and image decoding before taking the high-resolution capture.
      if (frameDocument.fonts?.ready) await frameDocument.fonts.ready;
      const images = Array.from(frameDocument.images || []);
      await Promise.all(images.map((image) => {
        if (image.complete && image.naturalWidth > 0) return Promise.resolve();
        if (typeof image.decode === "function") return image.decode().catch(() => undefined);
        return new Promise((resolve) => {
          image.addEventListener("load", resolve, { once: true });
          image.addEventListener("error", resolve, { once: true });
        });
      }));

      const poster = frameDocument.querySelector(".qr-poster");
      if (!poster) throw new Error("The poster template does not contain a poster canvas.");

      // Override preview-only sizing. Keep the fixed poster composition intact while
      // giving it a deterministic A4 landscape canvas for rasterization.
      const frameWidth = Math.ceil(cssWidth + 48);
      const frameHeight = Math.ceil(cssHeight + 48);
      Object.assign(renderFrame.style, { width: `${frameWidth}px`, height: `${frameHeight}px` });
      const sizingStyle = frameDocument.createElement("style");
      sizingStyle.textContent = `
        html,body{width:${frameWidth}px!important;height:${frameHeight}px!important;min-height:${frameHeight}px!important;overflow:hidden!important}
        .qr-print-stage{width:${frameWidth}px!important;height:${frameHeight}px!important;display:flex!important;align-items:center!important;justify-content:center!important;overflow:hidden!important}
        .qr-poster{width:${cssWidth}px!important;height:${cssHeight}px!important;min-height:${cssHeight}px!important;max-height:${cssHeight}px!important;max-width:none!important;aspect-ratio:auto!important;margin:0!important;overflow:hidden!important;box-sizing:border-box!important}
      `;
      frameDocument.head.appendChild(sizingStyle);

      // Force layout and allow the browser two paint frames to apply the final dimensions.
      poster.getBoundingClientRect();
      await new Promise((resolve) => frameDocument.defaultView.requestAnimationFrame(
        () => frameDocument.defaultView.requestAnimationFrame(resolve)
      ));

      const canvas = await html2canvas(poster, {
        backgroundColor: "#ffffff",
        scale,
        width: cssWidth,
        height: cssHeight,
        windowWidth: frameWidth,
        windowHeight: frameHeight,
        useCORS: true,
        allowTaint: false,
        logging: false,
        imageTimeout: 15000,
        removeContainer: true,
      });

      // html2canvas rounds fractional CSS-pixel dimensions internally. This is
      // especially visible in A4 portrait because 793.70 × 1122.52 CSS px do
      // not both map to integer pixel dimensions at the same floating scale.
      // Normalize a one/two-pixel rounding difference onto the exact A4 output
      // canvas instead of failing an otherwise successful poster render.
      const widthDelta = Math.abs(canvas.width - outputWidth);
      const heightDelta = Math.abs(canvas.height - outputHeight);
      if (!canvas.width || !canvas.height || widthDelta > 2 || heightDelta > 2) {
        throw new Error(
          `The poster renderer produced ${canvas.width} × ${canvas.height}px; ` +
          `expected ${outputWidth} × ${outputHeight}px. Please try again.`
        );
      }

      let exportCanvas = canvas;
      if (canvas.width !== outputWidth || canvas.height !== outputHeight) {
        const normalizedCanvas = document.createElement("canvas");
        normalizedCanvas.width = outputWidth;
        normalizedCanvas.height = outputHeight;
        const context = normalizedCanvas.getContext("2d", { alpha: false });
        if (!context) throw new Error("Unable to prepare the final A4 PNG canvas.");
        context.fillStyle = "#ffffff";
        context.fillRect(0, 0, outputWidth, outputHeight);
        context.imageSmoothingEnabled = true;
        context.imageSmoothingQuality = "high";
        context.drawImage(canvas, 0, 0, outputWidth, outputHeight);
        exportCanvas = normalizedCanvas;
      }

      const pngBlob = await new Promise((resolve, reject) => {
        exportCanvas.toBlob((blob) => {
          if (blob) resolve(blob);
          else reject(new Error("Unable to encode the poster as a PNG image."));
        }, "image/png");
      });

      const objectUrl = URL.createObjectURL(pngBlob);
      const anchor = document.createElement("a");
      anchor.href = objectUrl;
      anchor.download = `business-qr-poster-a4-${animatedDesign.orientation || "landscape"}-${designQR.qr_id}.png`;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      window.setTimeout(() => URL.revokeObjectURL(objectUrl), 30000);
    } catch (err) {
      setDesignError(err.message || "Unable to download the A4 QR poster PNG.");
    } finally {
      renderFrame?.remove();
      setDownloadingId(null);
    }
  };

  const toggleStatus = async (qr) => {
    setError("");
    setNotice("");
    try {
      await qrApi.setStatus(qr.qr_id, !qr.is_active);
      setNotice(qr.is_active ? "QR disabled. Its landing page is no longer available." : "QR enabled.");
      await loadData();
    } catch (err) { setError(err.message || "Unable to update QR status."); }
  };

  const deleteQR = async (qr) => {
    const confirmed = window.confirm(`Delete “${qr.qr_name}”? Printed copies will stop working. Analytics history is retained.`);
    if (!confirmed) return;
    setDeletingId(qr.qr_id);
    setError("");
    setNotice("");
    try {
      await qrApi.remove(qr.qr_id);
      setNotice("QR deleted. Existing printed copies will show an unavailable page.");
      await loadData();
    } catch (err) { setError(err.message || "Unable to delete QR."); }
    finally { setDeletingId(null); }
  };

  return (
    <div className="qr-page">
      <div className="qr-page-header">
        <div>
          <div className="qr-eyebrow">AI REVIEWER · CUSTOMER ACCESS</div>
          <h1>Your QR&apos;s</h1>
          <p>Create and manage QR codes that connect customers to your review questionnaire and digital showcase.</p>
        </div>
        <button className="qr-primary-button" type="button" onClick={openCreate}><span aria-hidden="true">＋</span> Create new QR</button>
      </div>

      <div className="qr-free-note"><span className="qr-free-check">✓</span><div><strong>Free to create and download</strong><span>QR codes stay the same when you edit their linked destinations.</span></div></div>

      {error && !modalOpen && <div className="qr-alert qr-alert-error" role="alert">{error}</div>}
      {notice && <div className="qr-alert qr-alert-success" role="status">{notice}<button type="button" onClick={() => setNotice("")} aria-label="Dismiss">×</button></div>}

      {loading ? <div className="qr-state"><span className="qr-spinner" /> Loading your QR codes…</div> : qrCodes.length === 0 ? (
        <div className="qr-empty-state">
          <div className="qr-empty-icon" aria-hidden="true">▦</div>
          <h2>No QR codes yet</h2>
          <p>Create your first QR code and let customers choose between reviewing your business and viewing your digital showcase.</p>
          <button className="qr-primary-button" type="button" onClick={openCreate}>Create your first QR</button>
          {(!resources.dashboards?.length || !websiteOptions.length) && <p className="qr-requirements">You need at least one review dashboard and one saved digital showcase version before creating a QR.</p>}
        </div>
      ) : (
        <div className="qr-card-grid">
          {qrCodes.map((qr) => (
            <article className="qr-card" key={qr.qr_id}>
              <div className="qr-card-top">
                <div className="qr-card-symbol" aria-hidden="true"><svg viewBox="0 0 48 48"><path d="M4 4h15v15H4zM9 9v5h5V9zM29 4h15v15H29zM34 9v5h5V9zM4 29h15v15H4zM9 34v5h5v-5zM25 25h6v6h-6zM35 25h9v5h-9zM25 36h5v8h-5zM34 35h5v4h-5zM41 36h3v8h-3z" fill="currentColor"/></svg></div>
                <span className={`qr-status ${qr.is_active ? "is-active" : "is-disabled"}`}><span />{qr.is_active ? "Active" : "Disabled"}</span>
              </div>
              <h2>{qr.qr_name}</h2>
              <div className="qr-card-date">Created {formatDate(qr.created_at)}</div>
              <div className="qr-destination-list">
                <div><span className="qr-destination-icon">★</span><div><small>Review destination</small><strong>{qr.dashboard_name || "Review dashboard"}</strong></div></div>
                <div><span className="qr-destination-icon">⌂</span><div><small>Digital showcase</small><strong>Version {qr.version_number ?? "—"}</strong></div></div>
              </div>
              <div className="qr-metrics">
                <div><strong>{Number(qr.scans || 0).toLocaleString("en-IN")}</strong><span>Scans</span></div>
                <div><strong>{Number(qr.review_clicks || 0).toLocaleString("en-IN")}</strong><span>Review clicks</span></div>
                <div><strong>{Number(qr.showcase_clicks || 0).toLocaleString("en-IN")}</strong><span>Showcase clicks</span></div>
              </div>
              <div className="qr-card-actions">
                <button className="qr-primary-button qr-download-button" type="button" onClick={() => openQROptions(qr)} disabled={!qr.is_active}>
                  ↓ Download Simple QR Image
                </button>
                <button className="qr-secondary-button qr-animated-download-button" type="button" onClick={() => openAnimatedQR(qr)} disabled={!qr.is_active}>
                  ✦ Download Designed QR poster
                </button>
                <button className="qr-secondary-button" type="button" onClick={() => openManage(qr)}>Manage QR</button>
                <button className="qr-icon-button" type="button" title={qr.is_active ? "Disable QR" : "Enable QR"} aria-label={qr.is_active ? "Disable QR" : "Enable QR"} onClick={() => toggleStatus(qr)}>{qr.is_active ? "Ⅱ" : "▶"}</button>
                <button className="qr-icon-button qr-delete-button" type="button" title="Delete QR" aria-label="Delete QR" disabled={deletingId === qr.qr_id} onClick={() => deleteQR(qr)}>⌫</button>
              </div>
            </article>
          ))}
        </div>
      )}


      {plainQR && <div className="qr-modal-backdrop" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget && !qrPreviewLoading && downloadingId !== plainQR.qr_id) setPlainQR(null); }}>
        <section className="qr-modal qr-design-modal qr-plain-modal" role="dialog" aria-modal="true" aria-labelledby="qr-plain-title">
          <div className="qr-modal-header">
            <div>
              <div className="qr-eyebrow">STANDARD QR IMAGE</div>
              <h2 id="qr-plain-title">{plainQR.qr_name || "Your QR code"}</h2>
              <p>View the scannable QR code or download it as a high-resolution PNG. The QR destination remains unchanged.</p>
            </div>
            <button type="button" className="qr-modal-close" aria-label="Close" disabled={qrPreviewLoading || downloadingId === plainQR.qr_id} onClick={() => setPlainQR(null)}>×</button>
          </div>
          <div className="qr-plain-preview" aria-live="polite">
            {qrPreviewLoading ? <><span className="qr-spinner" /> Preparing QR preview…</> :
              qrPreviewDataUrl ? <img src={qrPreviewDataUrl} alt={`QR code for ${plainQR.qr_name || "business"}`} /> :
              <span>QR preview is not available.</span>}
          </div>
          {qrPreviewError && <div className="qr-alert qr-alert-error" role="alert">{qrPreviewError}</div>}
          <div className="qr-design-actions qr-plain-actions">
            <button className="qr-secondary-button" type="button" onClick={viewQR} disabled={qrPreviewLoading}>View QR</button>
            <button className="qr-primary-button" type="button" onClick={() => downloadQR(plainQR)} disabled={qrPreviewLoading || downloadingId === plainQR.qr_id}>
              {downloadingId === plainQR.qr_id ? "Preparing download…" : "Download QR"}
            </button>
          </div>
          <p className="qr-design-footnote">PNG export uses high error correction and a white quiet zone to help preserve scan reliability. Keep the QR square and avoid cropping its edges.</p>
        </section>
      </div>}

      {designQR && <div className="qr-modal-backdrop" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget && !designLoading) setDesignQR(null); }}>
        <section className="qr-modal qr-design-modal" role="dialog" aria-modal="true" aria-labelledby="qr-design-title">
          <div className="qr-modal-header">
            <div>
              <div className="qr-eyebrow">BUSINESS QR POSTER</div>
              <h2 id="qr-design-title">Your business QR poster</h2>
              <p>Creates a consistent A4 poster from a fixed, application-designed template with your real QR code. No AI is used, and your scan destination stays the same.</p>
            </div>
            <button type="button" className="qr-modal-close" aria-label="Close" onClick={() => !designLoading && setDesignQR(null)}>×</button>
          </div>
          <label className="qr-field qr-poster-orientation-field">
            <span>Paper orientation</span>
            <select value={posterOrientation} onChange={(event) => setPosterOrientation(event.target.value)} disabled={designLoading}>
              <option value="landscape">A4 Landscape</option>
              <option value="portrait">A4 Portrait</option>
            </select>
            <small>A4 Landscape is the recommended reference layout: sparse business details on the left and a large QR phone on the right.</small>
          </label>
          <div className="qr-design-status">
            {designLoading ? <><span className="qr-spinner" /> {animatedDesign ? "Refreshing the poster template…" : "Preparing your poster…"}</> :
              animatedDesign ? <><span className="qr-design-dot" /> A4 {savedPosterOrientation} poster ready</> : "Your poster is not available yet."}
          </div>
          {orientationChanged && <div className="qr-alert qr-alert-success" role="status">You've selected A4 {posterOrientation}. Generate or regenerate the poster to apply this orientation before viewing or downloading.</div>}
          {designError && <div className="qr-alert qr-alert-error" role="alert">{designError}</div>}
          {animatedDesign && <div className="qr-design-summary">
            <span className="qr-design-swatch" aria-hidden="true">✦</span>
            <div><strong>Application-designed poster</strong><small>{animatedDesign.design_notes || "A fixed, deterministic poster template with your business details."}</small></div>
          </div>}
          <div className="qr-design-actions">
            <button className="qr-secondary-button" type="button" onClick={viewAnimatedQR} disabled={!animatedDesign || designLoading || orientationChanged}>View poster</button>
            <button className="qr-secondary-button" type="button" onClick={downloadAnimatedQR} disabled={!animatedDesign || designLoading || orientationChanged || downloadingId === designQR.qr_id}>Download poster</button>
            <button className="qr-primary-button" type="button" onClick={generateAnimatedQR} disabled={designLoading}>
              {designLoading ? "Please wait…" : animatedDesign ? "Refresh poster" : "Generate poster"}
            </button>
          </div>
          <p className="qr-design-footnote">Each QR stores its own fixed-template poster and selected orientation. Download exports a 300-DPI A4 PNG; refreshing replaces only this QR's saved poster.</p>
        </section>
      </div>}

      {modalOpen && <div className="qr-modal-backdrop" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget && !saving) setModalOpen(false); }}>
        <section className="qr-modal" role="dialog" aria-modal="true" aria-labelledby="qr-modal-title">
          <div className="qr-modal-header"><div><div className="qr-eyebrow">QR CONFIGURATION</div><h2 id="qr-modal-title">{editingQR ? "Manage QR" : "Create new QR"}</h2><p>{editingQR ? "Change destinations without changing the printed QR code." : "Choose where customers go after scanning this QR."}</p></div><button type="button" className="qr-modal-close" aria-label="Close" onClick={() => !saving && setModalOpen(false)}>×</button></div>
          <form onSubmit={saveQR}>
            <label className="qr-field"><span>QR name</span><input value={form.qr_name} onChange={(event) => setForm((prev) => ({ ...prev, qr_name: event.target.value }))} placeholder="e.g. Clinic reception" minLength={2} maxLength={120} required /></label>
            <label className="qr-field"><span>Review dashboard</span><select value={form.dashboard_id} onChange={(event) => setForm((prev) => ({ ...prev, dashboard_id: event.target.value }))} required><option value="">Select a dashboard</option>{(resources.dashboards || []).map((item) => <option key={item.dashboard_id} value={item.dashboard_id}>{item.dashboard_name}</option>)}</select></label>
            <label className="qr-field"><span>Digital showcase version</span><select value={form.website_version_id} onChange={(event) => setForm((prev) => ({ ...prev, website_version_id: event.target.value }))} required><option value="">Select a saved version</option>{websiteOptions.map((item) => <option key={item.website_version_id} value={item.website_version_id}>Version {item.version_number} {item.is_active ? "· Current" : ""}</option>)}</select><small>The selected version is pinned. Publishing another version will not change this QR destination.</small></label>
            {error && <div className="qr-alert qr-alert-error" role="alert">{error}</div>}
            <div className="qr-modal-note"><strong>Stable printed QR</strong><span>Editing this setup preserves the same QR token and printed QR image.</span></div>
            <div className="qr-modal-actions"><button className="qr-secondary-button" type="button" onClick={() => setModalOpen(false)} disabled={saving}>Cancel</button><button className="qr-primary-button" type="submit" disabled={saving || !resources.dashboards?.length || !websiteOptions.length}>{saving ? "Saving…" : editingQR ? "Save changes" : "Create QR"}</button></div>
          </form>
        </section>
      </div>}
    </div>
  );
}
