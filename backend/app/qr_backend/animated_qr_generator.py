"""Deterministic reference-matched QR poster generator.

AI is used only for short, factual business microcopy. The HTML/CSS composition is
owned by the application so that every generated poster follows the supplied
purple/lilac/yellow, left-copy + large-phone reference consistently.
The genuine QR image is injected by the frontend into data-qr-code-slot.
"""
from __future__ import annotations

import html
import json
import re
from typing import Any

from fastapi import HTTPException

from app.ai_management import generate_ai_text

SCHEMA_VERSION = 10


def _clean(value: Any, limit: int, fallback: str = "") -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    return text[:limit] if text else fallback


def _e(value: Any, limit: int, fallback: str = "") -> str:
    return html.escape(_clean(value, limit, fallback), quote=True)


def _json_from_ai(raw: Any) -> dict:
    if not isinstance(raw, str):
        raise ValueError("AI copy response must be text.")
    text = raw.strip().lstrip("\ufeff")
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.I)
    start = text.find("{")
    if start < 0:
        raise ValueError("AI copy response did not contain JSON.")
    result, _ = json.JSONDecoder().raw_decode(text[start:])
    if not isinstance(result, dict):
        raise ValueError("AI copy response must be a JSON object.")
    return result


def _copy_prompt(
    business_name: str,
    business_type: str | None,
    qr_name: str | None,
    dashboard_name: str | None,
    about_business: str | None,
    year_established: int | None,
) -> str:
    """Prompt AI for concise copy only; never ask it to design the layout."""
    return f"""
You are a premium brand copywriter writing microcopy for a QR scanner poster.
Do NOT design HTML, CSS, layout, colours, images, icons or a phone. The application
renders a fixed reference-matched template. Your only task is to provide very short
business-specific text that fits the exact fields below.

REFERENCE LAYOUT:
- compact top navigation: Home | About us | Service | Contact
- left panel: business name, large heading 'QR CODE', subtitle 'VERIFICATION',
  2 short tiny supporting lines and a yellow 'Read more' style CTA
- right panel: a large smartphone with the actual QR inside its screen

BUSINESS FACTS (the only source of facts; do not infer or invent):
Business name: {business_name}
Business category: {business_type or 'Not supplied'}
QR name/purpose: {qr_name or 'Not supplied'}
Destination/dashboard: {dashboard_name or 'Not supplied'}
Description: {about_business or 'Not supplied'}
Established year: {year_established or 'Not supplied'}

Return ONLY valid JSON with exactly these keys:
{{
  "headline": "QR CODE",
  "subtitle": "VERIFICATION",
  "description_line_1": "maximum 52 characters",
  "description_line_2": "maximum 52 characters",
  "cta": "Read more"
}}

Rules:
- Keep headline exactly 'QR CODE' and subtitle exactly 'VERIFICATION'.
- Keep CTA exactly 'Read more'.
- Description lines must be concise, plain, factual, and suitable for a small poster.
- If no usable description is supplied, use neutral scan guidance, not invented claims.
- Never invent address, phone, opening hours, prices, services, awards, ratings or guarantees.
- Do not repeat the business name in the description lines.
"""


def _get_microcopy(
    business_name: str,
    business_type: str | None,
    qr_name: str | None,
    dashboard_name: str | None,
    about_business: str | None,
    year_established: int | None,
) -> dict[str, str]:
    fallback = {
        "headline": "QR CODE",
        "subtitle": "VERIFICATION",
        "description_line_1": "Scan to explore {purpose}.",
        "description_line_2": "Quick access from your phone.",
        "cta": "Read more",
    }
    purpose = _clean(qr_name or dashboard_name, 34, "our business")
    fallback["description_line_1"] = f"Scan to explore {purpose}."
    try:
        raw = generate_ai_text(
            prompt=_copy_prompt(
                business_name, business_type, qr_name, dashboard_name,
                about_business, year_established,
            ),
            temperature=0.25,
            max_output_tokens=350,
        )
        copy = _json_from_ai(raw)
        line1 = _clean(copy.get("description_line_1"), 52, fallback["description_line_1"])
        line2 = _clean(copy.get("description_line_2"), 52, fallback["description_line_2"])
        return {
            "headline": "QR CODE",
            "subtitle": "VERIFICATION",
            "description_line_1": line1,
            "description_line_2": line2,
            "cta": "Read more",
        }
    except Exception as exc:
        print(f"QR poster copy generation failed; using safe fallback: {type(exc).__name__}: {exc}")
        return fallback


def _build_reference_html(business_name: str, copy: dict[str, str], business_type: str | None) -> str:
    name = _e(business_name, 80, "Our Business")
    category = _e(business_type, 32, "")
    line1 = _e(copy.get("description_line_1"), 52, "Scan to connect with our business.")
    line2 = _e(copy.get("description_line_2"), 52, "Quick access from your phone.")
    category_html = f'<span class="business-category">{category}</span>' if category else ""
    # The abstract mosaic is intentionally decorative and is NOT a QR code.
    return f'''<main class="qr-poster reference-qr-poster">
  <div class="background-orchid"></div>
  <div class="background-lilac-sweep"></div>
  <div class="background-soft-panel"></div>
  <div class="qr-ornament" aria-hidden="true"><span></span><span></span><span></span><span></span><span></span><span></span><span></span><span></span><span></span><span></span><span></span><span></span></div>
  <header class="site-header">
    <nav class="reference-nav"><span>Home</span><span>About us</span><span>Service</span><span>Contact</span></nav>
  </header>
  <section class="hero-section">
    <section class="copy-panel">
      <div class="business-lockup"><span class="business-name">{name}</span>{category_html}</div>
      <div class="copy-heading"><h1>QR CODE</h1><h2>VERIFICATION</h2></div>
      <div class="business-copy"><p>{line1}</p><p>{line2}</p></div>
      <div class="scan-cta"><span>Read more</span></div>
    </section>
    <section class="phone-stage" aria-label="QR code scanner phone">
      <div class="phone-shell">
        <div class="phone-speaker"></div>
        <div class="phone-camera"></div>
        <div class="phone-screen">
          <div class="phone-status"><span class="status-time">9:41</span><span class="status-icons"><i></i><i></i><i></i></span></div>
          <div class="phone-header"><span class="phone-back">‹</span><span class="phone-title">Scan QR Code</span><span class="phone-menu">☰</span></div>
          <div class="phone-qr-area">
            <div class="scan-corners"><i></i><i></i><i></i><i></i></div>
            <div class="qr-code-frame"><div data-qr-code-slot></div></div>
            <div class="scan-line"></div>
          </div>
          <div class="phone-bottom-bar"><span class="gallery-icon"><i></i></span><span class="shutter-icon"></span><span class="flash-icon">ϟ</span></div>
        </div>
        <div class="phone-side-key phone-side-key-top"></div><div class="phone-side-key phone-side-key-bottom"></div>
      </div>
    </section>
  </section>
  <footer class="site-footer"><span>SCAN • CONNECT • EXPLORE</span></footer>
</main>'''


def _build_reference_css() -> str:
    # All selectors are scoped to .qr-poster. Dimensions are relative to an A4
    # landscape canvas; frontend print code sets the exact A4 pixel dimensions.
    return r'''
.qr-poster{position:relative;width:100%;height:100%;overflow:hidden;box-sizing:border-box;background:linear-gradient(112deg,#8b4697 0%,#93469f 27%,#c45bc7 55%,#f5eff8 55.2%,#f3edf6 100%);font-family:Arial,Helvetica,sans-serif;color:#fff}
.qr-poster *{box-sizing:border-box}
.qr-poster .background-orchid{position:absolute;left:27%;top:-20%;width:31%;height:145%;background:linear-gradient(145deg,#d36bd4,#a23da9 58%,#e5b4e6);transform:skewX(-23deg);opacity:.96;z-index:0}
.qr-poster .background-lilac-sweep{position:absolute;left:39%;top:-15%;width:35%;height:130%;background:linear-gradient(135deg,#fbf7fc 0%,#e9ddec 58%,#d6b8dc 100%);clip-path:polygon(48% 0,100% 0,100% 100%,0 100%,31% 72%,0 48%,30% 30%);z-index:1}
.qr-poster .background-soft-panel{position:absolute;right:0;top:0;width:13%;height:100%;background:linear-gradient(180deg,#f8f4fa,#e6dce9);opacity:.9;z-index:0}
.qr-poster .site-header{position:absolute;left:4.5%;top:7.5%;width:43%;z-index:8}
.qr-poster .reference-nav{display:flex;align-items:center;justify-content:space-between;gap:2%;width:100%;font-size:clamp(8px,1.08vw,15px);font-weight:700;letter-spacing:.01em;color:#fff;white-space:nowrap}
.qr-poster .reference-nav span{display:inline-block;text-shadow:0 1px 2px #56205a22}
.qr-poster .hero-section{position:absolute;inset:0;display:grid;grid-template-columns:49% 51%;width:100%;height:100%;z-index:2}
.qr-poster .copy-panel{position:relative;display:flex;flex-direction:column;align-items:flex-start;justify-content:center;gap:2.2%;padding:8% 5% 3% 4.6%;min-width:0;z-index:5;color:#fff}
.qr-poster .business-lockup{display:flex;flex-direction:column;gap:3px;max-width:90%;margin-bottom:3.2%;}
.qr-poster .business-name{font-family:Georgia,'Times New Roman',serif;font-size:clamp(17px,2.35vw,34px);line-height:1.02;font-weight:700;letter-spacing:-.035em;overflow-wrap:anywhere;text-shadow:0 1px 2px #4e185b22}
.qr-poster .business-category{font-size:clamp(7px,.8vw,11px);letter-spacing:.22em;text-transform:uppercase;opacity:.88}
.qr-poster .copy-heading{display:flex;flex-direction:column;gap:1px;margin-top:1%;}
.qr-poster .copy-heading h1{margin:0;font-family:Impact,'Arial Narrow',Arial,sans-serif;font-size:clamp(34px,5.4vw,78px);line-height:.9;font-weight:900;letter-spacing:-.035em;color:#fff;text-shadow:0 2px 1px #5b1f6322}
.qr-poster .copy-heading h2{margin:3px 0 0;font-size:clamp(15px,2.05vw,29px);line-height:1.05;font-weight:400;letter-spacing:.045em;color:#fff}
.qr-poster .business-copy{display:flex;flex-direction:column;gap:5px;margin-top:1.2%;max-width:83%;}
.qr-poster .business-copy p{margin:0;font-size:clamp(7px,.9vw,12px);line-height:1.55;font-weight:400;color:#fff;opacity:.94;overflow-wrap:anywhere}
.qr-poster .scan-cta{display:flex;align-items:center;justify-content:center;margin-top:2.1%;min-width:clamp(76px,11.8vw,150px);height:clamp(19px,2.7vw,32px);padding:0 16px;border-radius:99px;background:linear-gradient(180deg,#ffd12b,#ffb800);color:#7a4a19;font-size:clamp(8px,.95vw,13px);font-weight:500;box-shadow:0 3px 9px #4d1b5b28,inset 0 1px 0 #fff7a4}
.qr-poster .scan-cta span{white-space:nowrap}
.qr-poster .phone-stage{position:relative;display:flex;align-items:center;justify-content:center;height:100%;min-width:0;z-index:4;}
.qr-poster .phone-shell{position:relative;display:block;height:87%;width:auto;max-width:61%;aspect-ratio:.49;border:4px solid #28252a;border-radius:clamp(13px,2.1vw,25px);padding:clamp(4px,.75vw,9px);background:linear-gradient(100deg,#3b3940,#17171a 18%,#29272c 80%,#09090b);box-shadow:0 13px 26px #24122d66,inset 0 0 0 1px #8d8990,inset 0 0 0 3px #101014;overflow:visible;z-index:6}
.qr-poster .phone-speaker{position:absolute;left:34%;top:1.2%;width:32%;height:1.4%;border-radius:0 0 8px 8px;background:#0c0c0f;border:1px solid #5b5960;z-index:10}
.qr-poster .phone-camera{position:absolute;right:13%;top:1.25%;width:2.2%;aspect-ratio:1;border-radius:50%;background:radial-gradient(circle at 35% 35%,#6f7c8c 0 18%,#111 42%,#030303 70%);z-index:10}
.qr-poster .phone-screen{position:absolute;inset:clamp(5px,.8vw,9px);display:grid;grid-template-rows:5% 10% 1fr 27%;min-height:0;overflow:hidden;border-radius:clamp(8px,1.3vw,16px);background:#fff;}
.qr-poster .phone-status{grid-row:1;display:flex;align-items:center;justify-content:space-between;padding:0 6%;background:#4b4a4d;color:#fff;font-size:clamp(5px,.62vw,8px);line-height:1}
.qr-poster .status-icons{display:flex;align-items:center;gap:3px}
.qr-poster .status-icons i{display:block;width:5px;height:4px;border-radius:1px;background:#fff}
.qr-poster .phone-header{grid-row:2;display:grid;grid-template-columns:18% 1fr 18%;align-items:center;padding:0 5%;background:linear-gradient(90deg,#ffb900,#ffc51c);color:#30251a;font-size:clamp(7px,.92vw,12px);font-weight:500;text-align:center}
.qr-poster .phone-back{font-size:clamp(17px,2vw,27px);line-height:1;text-align:left}
.qr-poster .phone-title{white-space:nowrap}
.qr-poster .phone-menu{font-size:clamp(13px,1.6vw,21px);line-height:1;text-align:right}
.qr-poster .phone-qr-area{grid-row:3;position:relative;display:grid;place-items:center;min-height:0;overflow:hidden;background:linear-gradient(135deg,#fff 0%,#fff 67%,#f4edf6 67.2%,#fff 100%)}
.qr-poster .qr-code-frame{position:relative;display:grid;place-items:center;width:66%;max-width:300px;aspect-ratio:1;min-width:0;min-height:0;padding:0;background:#fff;border:0;border-radius:0;box-shadow:none;z-index:3}
.qr-poster .qr-code-frame [data-qr-code-slot]{display:block;width:100%;height:100%;min-width:0;min-height:0}
.qr-poster .scan-corners{position:absolute;inset:12% 8%;z-index:4;pointer-events:none}
.qr-poster .scan-corners i{position:absolute;width:9%;height:7%;border-color:#1c1b20;border-style:solid}
.qr-poster .scan-corners i:nth-child(1){top:0;left:0;border-width:2px 0 0 2px}
.qr-poster .scan-corners i:nth-child(2){top:0;right:0;border-width:2px 2px 0 0}
.qr-poster .scan-corners i:nth-child(3){bottom:0;left:0;border-width:0 0 2px 2px}
.qr-poster .scan-corners i:nth-child(4){bottom:0;right:0;border-width:0 2px 2px 0}
.qr-poster .scan-line{position:absolute;left:4%;right:4%;top:51%;height:1px;background:linear-gradient(90deg,transparent,#ffbd22aa,transparent);z-index:5;pointer-events:none}
.qr-poster .phone-bottom-bar{grid-row:4;display:flex;align-items:center;justify-content:space-evenly;min-height:0;padding:4%;background:linear-gradient(145deg,#66666a,#55565a);color:#d8d8da}
.qr-poster .gallery-icon{position:relative;display:block;width:15%;height:27%;border:1px solid #a6a6a8;border-radius:2px;opacity:.55}
.qr-poster .gallery-icon i{position:absolute;left:15%;bottom:15%;width:70%;height:42%;border-left:1px solid #aaa;border-top:1px solid #aaa;transform:skewY(-25deg)}
.qr-poster .shutter-icon{display:block;width:23%;aspect-ratio:1;border-radius:50%;background:#c9c9cb;border:2px solid #9b9b9e;box-shadow:0 0 0 2px #77787c}
.qr-poster .flash-icon{display:flex;align-items:center;justify-content:center;width:15%;height:27%;border:1px solid #b6b6b8;border-radius:3px;font-size:clamp(12px,1.6vw,22px);font-weight:700}
.qr-poster .phone-side-key{position:absolute;right:-5px;width:3px;height:12%;border-radius:0 3px 3px 0;background:#77747b}
.qr-poster .phone-side-key-top{top:25%}
.qr-poster .phone-side-key-bottom{top:42%;height:8%}
.qr-poster .qr-ornament{position:absolute;left:54.5%;top:18%;width:14%;height:46%;z-index:2;opacity:.72;transform:translateX(-50%);}
.qr-poster .qr-ornament span{position:absolute;display:block;width:18%;height:18%;background:#8d3d9c;}
.qr-poster .qr-ornament span:nth-child(1){left:0;top:0;width:55%;height:27%;border:7px solid #8d3d9c;background:transparent}
.qr-poster .qr-ornament span:nth-child(2){left:12%;top:9%;width:30%;height:9%;background:#8d3d9c}
.qr-poster .qr-ornament span:nth-child(3){left:0;top:36%;width:18%;height:10%}
.qr-poster .qr-ornament span:nth-child(4){left:28%;top:36%;width:17%;height:10%}
.qr-poster .qr-ornament span:nth-child(5){left:55%;top:36%;width:18%;height:10%}
.qr-poster .qr-ornament span:nth-child(6){left:0;top:55%;width:18%;height:10%}
.qr-poster .qr-ornament span:nth-child(7){left:28%;top:55%;width:17%;height:10%}
.qr-poster .qr-ornament span:nth-child(8){left:55%;top:55%;width:18%;height:10%}
.qr-poster .qr-ornament span:nth-child(9){left:0;top:74%;width:18%;height:10%}
.qr-poster .qr-ornament span:nth-child(10){left:28%;top:74%;width:17%;height:10%}
.qr-poster .qr-ornament span:nth-child(11){left:55%;top:74%;width:18%;height:10%}
.qr-poster .qr-ornament span:nth-child(12){left:83%;top:74%;width:17%;height:10%}
.qr-poster .site-footer{position:absolute;left:4.7%;bottom:3%;z-index:7;color:#fff;opacity:.68;font-size:clamp(5px,.58vw,8px);letter-spacing:.18em}
.qr-poster .qr-poster-qr-slot{display:grid;width:100%;height:100%;place-items:center;padding:7%;background:#fff;overflow:hidden;box-sizing:border-box}
.qr-poster .qr-poster-code{display:block;width:100%;height:100%;max-width:100%;max-height:100%;object-fit:contain;image-rendering:pixelated}
.qr-poster.qr-poster-portrait{background:linear-gradient(160deg,#8b4697 0%,#bd55c2 52%,#f3edf6 52.2%,#eee5f1 100%)}
.qr-poster.qr-poster-portrait .site-header{top:4%;width:90%}
.qr-poster.qr-poster-portrait .hero-section{grid-template-columns:44% 56%}
.qr-poster.qr-poster-portrait .copy-panel{padding-top:15%}
.qr-poster.qr-poster-portrait .phone-shell{height:82%;max-width:75%}
'''


def generate_animated_design(
    business_name: str,
    business_type: str | None,
    qr_name: str | None = None,
    dashboard_name: str | None = None,
    about_business: str | None = None,
    year_established: int | None = None,
    orientation: str = "landscape",
) -> dict:
    if orientation not in {"landscape", "portrait"}:
        raise HTTPException(status_code=422, detail="Choose A4 landscape or A4 portrait.")
    if not business_name or not str(business_name).strip():
        raise HTTPException(status_code=422, detail="Business name is required to design a QR poster.")

    copy = _get_microcopy(
        business_name=str(business_name).strip(),
        business_type=business_type,
        qr_name=qr_name,
        dashboard_name=dashboard_name,
        about_business=about_business,
        year_established=year_established,
    )
    markup = _build_reference_html(str(business_name).strip(), copy, business_type)
    # The sanitizer remains as a safety net even though the application owns markup.
    _validate_fixed_markup(markup, str(business_name).strip())
    return {
        "schema_version": SCHEMA_VERSION,
        "orientation": orientation,
        "html": markup,
        "css": _build_reference_css(),
        "design_notes": "Fixed reference-matched composition: violet geometric background, sparse left business copy, oversized scanner smartphone on the right, genuine QR injected into phone screen.",
        "art_direction": json.dumps({
            "template": "reference_qr_phone_poster_v1",
            "palette": ["#8B4697", "#C45BC7", "#F5EFF8", "#FFC21A"],
            "ai_role": "business microcopy only; layout and CSS are deterministic",
        }, ensure_ascii=False),
    }


def _validate_fixed_markup(markup: str, business_name: str) -> None:
    required = (
        'class="qr-poster reference-qr-poster"',
        'class="site-header"', 'class="hero-section"', 'class="copy-panel"',
        'class="phone-stage"', 'class="phone-shell"', 'class="phone-screen"',
        'class="phone-header"', 'class="phone-qr-area"', 'class="qr-code-frame"',
        'data-qr-code-slot', 'class="phone-bottom-bar"',
    )
    if any(token not in markup for token in required):
        raise ValueError("Fixed QR poster template is missing a required component.")
    if markup.count("data-qr-code-slot") != 1:
        raise ValueError("The template must contain exactly one trusted QR slot.")
    if html.escape(business_name, quote=True) not in markup:
        raise ValueError("The exact business name must be present in the poster.")


def parse_animated_design(value: Any) -> dict | None:
    if not value:
        return None
    if isinstance(value, dict):
        return value
    if isinstance(value, (str, bytes, bytearray)):
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, dict) else None
        except (TypeError, ValueError):
            return None
    return None


def validate_animated_design(raw: Any, orientation: str = "landscape", business_name: str | None = None) -> dict:
    if not isinstance(raw, dict):
        raise ValueError("AI response must be a JSON object.")
    if orientation not in {"landscape", "portrait"}:
        raise ValueError("Unsupported poster orientation.")
    markup = str(raw.get("html") or "")
    if business_name:
        _validate_fixed_markup(markup, business_name)
    css = str(raw.get("css") or "")
    if not css or "data-qr-code-slot" in css:
        raise ValueError("Poster stylesheet is missing or invalid.")
    return {
        "schema_version": SCHEMA_VERSION,
        "orientation": orientation,
        "html": markup,
        "css": css,
        "design_notes": _clean(raw.get("design_notes"), 700),
        "art_direction": _clean(raw.get("art_direction"), 700),
    }


def sanitize_html(raw: Any, expected_business_name: str | None = None) -> str:
    if not isinstance(raw, str):
        raise ValueError("HTML must be text.")
    if expected_business_name:
        _validate_fixed_markup(raw, expected_business_name)
    return raw


def sanitize_css(raw: Any) -> str:
    if not isinstance(raw, str) or not raw.strip() or "url(" in raw.lower() or "@import" in raw.lower():
        raise ValueError("CSS is empty or contains unsupported external resources.")
    return raw


def decode_animated_design_response(raw: str, orientation: str = "landscape", business_name: str | None = None) -> dict:
    parsed = _json_from_ai(raw)
    return validate_animated_design(parsed, orientation, business_name)


__all__ = [
    "generate_animated_design", "parse_animated_design", "validate_animated_design",
    "sanitize_html", "sanitize_css", "decode_animated_design_response",
]
