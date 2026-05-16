"""
Gradio web UI for the Macro Research Agent.

Run:   uv run app.py
Open:  http://localhost:7860
"""
from __future__ import annotations

import asyncio
import builtins
import csv
import json
import queue
import threading

import gradio as gr
from dotenv import load_dotenv

load_dotenv()


# ── Demo data ──────────────────────────────────────────────────────────────────
DEMO_PORTFOLIO = {
    "holdings": [
        {"ticker": "TCS",        "sector": "IT",               "weight_pct": 20.0},
        {"ticker": "RELIANCE",   "sector": "Energy/Oil&Gas",   "weight_pct": 18.0},
        {"ticker": "HDFCBANK",   "sector": "BFSI",             "weight_pct": 15.0},
        {"ticker": "HINDUNILVR", "sector": "FMCG",             "weight_pct": 12.0},
        {"ticker": "MARUTI",     "sector": "Auto",             "weight_pct": 10.0},
        {"ticker": "SUNPHARMA",  "sector": "Pharma",           "weight_pct": 10.0},
        {"ticker": "DIXON",      "sector": "Consumer Durables","weight_pct": 8.0},
        {"ticker": "TATAPOWER",  "sector": "Energy/Oil&Gas",   "weight_pct": 7.0},
    ]
}

CSV_TEMPLATE = (
    "ticker,sector,weight_pct\n"
    "TCS,IT,25.0\n"
    "RELIANCE,Energy/Oil&Gas,20.0\n"
    "HDFCBANK,BFSI,20.0\n"
    "INFY,IT,15.0\n"
    "HINDUNILVR,FMCG,20.0"
)


# ── CSV parser ─────────────────────────────────────────────────────────────────
def parse_portfolio_csv(filepath) -> tuple[dict | None, str]:
    """Parse an uploaded CSV file into a portfolio dict."""
    if filepath is None:
        return None, ""
    # Gradio may pass a string path or a dict depending on version
    if isinstance(filepath, dict):
        filepath = filepath.get("path") or filepath.get("name") or ""
    elif hasattr(filepath, "name"):
        filepath = filepath.name
    if not filepath:
        return None, ""
    try:
        with open(str(filepath), newline="", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            holdings = []
            for row in reader:
                r = {k.lower().strip(): v.strip() for k, v in row.items()}
                ticker = r.get("ticker", "").upper()
                sector = r.get("sector", "")
                weight_raw = (
                    r.get("weight_pct")
                    or r.get("weight%")
                    or r.get("weight")
                    or "0"
                )
                weight = float(str(weight_raw).replace("%", "").strip())
                if ticker:
                    holdings.append({"ticker": ticker, "sector": sector, "weight_pct": weight})
        if not holdings:
            return None, "No valid rows found. Expected columns: ticker, sector, weight_pct"
        return {"holdings": holdings}, ""
    except Exception as exc:
        return None, f"CSV parse error: {exc}"


# ── HTML renderer ──────────────────────────────────────────────────────────────
def render_analysis_html(data: dict) -> str:
    """Render a MacroAnalysis dict as a polished HTML report."""
    event     = data.get("event", {})
    chain     = data.get("effects_chain", {})
    portfolio = data.get("portfolio_report")
    hedge     = data.get("hedge_report", {})
    verdict   = data.get("verdict", {})

    CSS = """<style>
.mr{font-family:-apple-system,BlinkMacSystemFont,'Inter','Segoe UI',sans-serif;
    max-width:940px;color:#1a202c;line-height:1.6;}
/* ── event header ── */
.ev{background:linear-gradient(135deg,#0f2942 0%,#1a4080 100%);
    color:white;padding:20px 24px;border-radius:12px;margin-bottom:16px;}
.ev-title{font-size:1.15em;font-weight:800;margin-bottom:10px;}
/* ── badges ── */
.badge{display:inline-flex;align-items:center;gap:3px;padding:3px 10px;
       border-radius:999px;font-size:.72em;font-weight:700;
       text-transform:uppercase;letter-spacing:.04em;margin:2px;}
.b-pos{background:#dcfce7;color:#15803d}.b-neg{background:#fee2e2;color:#991b1b}
.b-mix{background:#fef3c7;color:#92400e}.b-neu{background:#f1f5f9;color:#475569}
.b-ok{background:#d1fae5;color:#065f46}.b-fail{background:#fee2e2;color:#991b1b}
.b-gh{background:rgba(255,255,255,.15);color:white}
/* ── section card ── */
.sec{background:#fff;border:1px solid #e2e8f0;border-radius:10px;
     padding:18px 20px;margin-bottom:12px;}
.st{font-weight:800;font-size:.78em;text-transform:uppercase;
    letter-spacing:.07em;margin-bottom:14px;padding-bottom:8px;
    border-bottom:1px solid #f0f4f8;}
/* ── effect card ── */
.ec{background:#f8fafc;padding:10px 14px;border-radius:0 8px 8px 0;
    margin-bottom:8px;border-left:3px solid #3b82f6;}
.el{font-weight:700;color:#1e293b;font-size:.9em;}
.et{font-size:.73em;color:#94a3b8;margin:2px 0 4px;}
.em{font-size:.84em;color:#4b5563;margin-bottom:8px;}
/* ── sector chips ── */
.chips{display:flex;flex-wrap:wrap;gap:5px;}
.chip{display:inline-flex;align-items:center;gap:3px;padding:3px 8px;
      border-radius:6px;font-size:.74em;font-weight:600;}
.cp{background:#f0fdf4;border:1px solid #bbf7d0;color:#15803d}
.cn{background:#fff1f2;border:1px solid #fecdd3;color:#be123c}
.cm{background:#fffbeb;border:1px solid #fde68a;color:#b45309}
.cne{background:#f8fafc;border:1px solid #e2e8f0;color:#64748b}
.cf{font-size:.69em;color:#94a3b8;margin-left:2px;}
/* ── summary / uncertainty boxes ── */
.sb{background:#eff6ff;border-left:4px solid #3b82f6;padding:12px 16px;
    border-radius:0 8px 8px 0;margin-top:12px;font-size:.88em;color:#1e3a8a;}
.ub{background:#fefce8;border-left:4px solid #eab308;padding:12px 16px;
    border-radius:0 8px 8px 0;margin-top:8px;font-size:.88em;color:#713f12;}
/* ── portfolio ── */
.ns{font-size:2.2em;font-weight:900;}
.sp{color:#16a34a}.sn{color:#dc2626}.sne{color:#64748b}
table.ht{width:100%;border-collapse:collapse;font-size:.82em;}
table.ht th{background:#f8fafc;color:#475569;font-weight:700;
            text-transform:uppercase;font-size:.7em;letter-spacing:.06em;
            padding:8px 10px;text-align:left;border-bottom:2px solid #e2e8f0;}
table.ht td{padding:7px 10px;border-bottom:1px solid #f1f5f9;}
/* ── hedge cards ── */
.hc{border:1px solid #e2e8f0;border-radius:8px;padding:12px 14px;
    margin-bottom:8px;display:flex;gap:12px;}
.hi{font-size:1.4em;flex-shrink:0;padding-top:2px;}
.ht2{font-weight:700;color:#1e293b;}
.hm{font-size:.76em;color:#64748b;margin:2px 0;}
.cav{font-size:.76em;color:#dc2626;background:#fff1f2;
     padding:3px 8px;border-radius:4px;margin-top:4px;display:inline-block;}
.pill{display:inline-block;padding:2px 8px;border-radius:4px;
      font-size:.74em;font-weight:600;margin:2px;}
.pa{background:#fee2e2;color:#991b1b}.po{background:#dcfce7;color:#166534}
</style>"""

    def badge(text: str, cls: str) -> str:
        return f'<span class="badge {cls}">{text}</span>'

    def dir_badge(d: str) -> str:
        icons = {"positive": "▲", "negative": "▼", "mixed": "◆", "neutral": "→"}
        cls_  = {"positive": "b-pos", "negative": "b-neg", "mixed": "b-mix", "neutral": "b-neu"}
        return badge(f'{icons.get(d, "•")} {d}', cls_.get(d, "b-neu"))

    def chip(direction: str, text: str, confidence: float | None = None) -> str:
        cls_  = {"positive": "cp", "negative": "cn", "mixed": "cm", "neutral": "cne"}
        icons = {"positive": "▲", "negative": "▼", "mixed": "◆", "neutral": "→"}
        c     = cls_.get(direction, "cne")
        ic    = icons.get(direction, "•")
        cf    = f'<span class="cf">{int(confidence * 100)}%</span>' if confidence is not None else ""
        return f'<span class="chip {c}">{ic} {text}{cf}</span>'

    def sc(s: float) -> str:
        return "sp" if s > 0.05 else ("sn" if s < -0.05 else "sne")

    parts = [CSS, '<div class="mr">']

    # ── Event header ───────────────────────────────────────────────────────────
    vp   = verdict.get("passed", False)
    conf = int(verdict.get("confidence", 0) * 100)
    vt   = f'✓ Verified {conf}%' if vp else f'⚠ Review {conf}%'
    parts.append(f"""<div class="ev">
  <div class="ev-title">{event.get("description", "")}</div>
  <div>
    {dir_badge(event.get("direction", ""))}
    {badge(event.get("event_type", "").replace("_", " ").title(), "b-gh")}
    {badge("📍 " + event.get("region", "").replace("_", " ").title(), "b-gh")}
    {badge("⚡ " + event.get("magnitude", "").title(), "b-gh")}
    {badge(vt, "b-ok" if vp else "b-fail")}
  </div>
</div>""")

    # ── Effects chain ──────────────────────────────────────────────────────────
    for order_key, label, color, icon in [
        ("first_order",  "1st Order — Direct & Immediate",    "#3b82f6", "⚡"),
        ("second_order", "2nd Order — Cascading Consequences", "#8b5cf6", "🔗"),
        ("third_order",  "3rd Order — Systemic & Long-term",  "#f59e0b", "🌐"),
    ]:
        effects = chain.get(order_key, [])
        if not effects:
            continue
        cards = ""
        for eff in effects:
            trigs    = eff.get("triggers", [])
            trig_html = (
                f'<div class="et">↪ triggered by: {", ".join(trigs)}</div>'
                if trigs else ""
            )
            chips_html = "".join(
                chip(imp.get("direction", ""), imp.get("sector", ""), imp.get("confidence"))
                for imp in eff.get("sector_impacts", [])
            )
            cards += (
                f'<div class="ec" style="border-left-color:{color}">'
                f'<div class="el">{eff.get("label", "")}</div>'
                f'{trig_html}'
                f'<div class="em">{eff.get("mechanism", "")}</div>'
                f'<div class="chips">{chips_html}</div>'
                f'</div>'
            )
        parts.append(
            f'<div class="sec">'
            f'<div class="st" style="color:{color}">{icon} {label}</div>'
            f'{cards}</div>'
        )

    # ── Summary + uncertainty ──────────────────────────────────────────────────
    parts.append(
        f'<div class="sb"><strong>Summary:</strong> {chain.get("summary", "")}</div>'
        f'<div class="ub"><strong>⚠ Key Uncertainty:</strong> {chain.get("key_uncertainty", "")}</div>'
    )

    # ── Portfolio impact ───────────────────────────────────────────────────────
    if portfolio:
        ns   = portfolio.get("portfolio_net_score", 0)
        sign = "+" if ns >= 0 else ""
        rows = ""
        for h in portfolio.get("holdings_impact", []):
            s    = h.get("net_exposure_score", 0)
            ssgn = "+" if s >= 0 else ""
            rows += (
                f'<tr>'
                f'<td><strong>{h.get("ticker", "")}</strong></td>'
                f'<td style="color:#475569">{h.get("sector", "")}</td>'
                f'<td style="text-align:right">{h.get("weight_pct", 0):.1f}%</td>'
                f'<td>{chip(h.get("impact_direction", ""), h.get("impact_magnitude", ""))}</td>'
                f'<td style="text-align:right;font-weight:700" class="{sc(s)}">{ssgn}{s:.2f}</td>'
                f'<td style="font-size:.77em;color:#64748b">{h.get("primary_channel", "")[:60]}</td>'
                f'</tr>'
            )
        parts.append(f"""<div class="sec" style="margin-top:16px">
  <div class="st">📊 Portfolio Impact</div>
  <div style="display:flex;gap:24px;margin-bottom:14px;align-items:center;flex-wrap:wrap">
    <div>
      <div style="font-size:.7em;color:#94a3b8;text-transform:uppercase;font-weight:700;letter-spacing:.05em">Net Score</div>
      <div class="ns {sc(ns)}">{sign}{ns:.2f}</div>
    </div>
    <div style="border-left:1px solid #e2e8f0;padding-left:20px">
      <div style="font-size:.82em;margin-bottom:4px">
        <span style="color:#94a3b8">Most Exposed:</span>
        <strong style="color:#dc2626"> {portfolio.get("most_exposed_holding", "")}</strong>
      </div>
      <div style="font-size:.82em">
        <span style="color:#94a3b8">Most Resilient:</span>
        <strong style="color:#16a34a"> {portfolio.get("most_resilient_holding", "")}</strong>
      </div>
    </div>
  </div>
  <div style="font-size:.84em;color:#374151;margin-bottom:12px">
    {portfolio.get("overall_assessment", "")}
  </div>
  <table class="ht">
    <thead><tr>
      <th>Ticker</th><th>Sector</th><th>Weight</th>
      <th>Impact</th><th>Score</th><th>Primary Channel</th>
    </tr></thead>
    <tbody>{rows}</tbody>
  </table>
</div>""")

    # ── Hedge recommendations ──────────────────────────────────────────────────
    if hedge.get("recommendations"):
        type_icons  = {"defensive_hedge": "🛡️", "positive_beneficiary": "🚀", "tactical_rotation": "🔄"}
        conv_colors = {"high": "#16a34a", "medium": "#d97706", "low": "#dc2626"}
        avoid_pills = "".join(
            f'<span class="pill pa">{s}</span>' for s in hedge.get("sectors_to_avoid", [])
        )
        over_pills = "".join(
            f'<span class="pill po">{s}</span>' for s in hedge.get("sectors_to_overweight", [])
        )
        rec_html = ""
        for rec in hedge.get("recommendations", []):
            icon = type_icons.get(rec.get("type", ""), "•")
            col  = conv_colors.get(rec.get("conviction", "low"), "#64748b")
            rec_html += (
                f'<div class="hc">'
                f'<div class="hi">{icon}</div>'
                f'<div style="flex:1">'
                f'<div class="ht2">{rec.get("ticker_or_sector", "")}</div>'
                f'<div class="hm">'
                f'<span style="color:{col};font-weight:700">{rec.get("conviction","").title()} conviction</span>'
                f' · {rec.get("time_horizon","").replace("_"," ")}'
                f' · {rec.get("type","").replace("_"," ").title()}'
                f'</div>'
                f'<div style="font-size:.84em;color:#374151;margin-top:3px">{rec.get("rationale","")}</div>'
                f'<div class="cav">⚠ {rec.get("caveat","")}</div>'
                f'</div></div>'
            )
        parts.append(f"""<div class="sec" style="margin-top:16px">
  <div class="st">🎯 Hedge Strategy</div>
  <div style="background:#f8fafc;border-radius:8px;padding:12px 14px;margin-bottom:12px">
    <div style="font-weight:700;color:#1e293b;margin-bottom:8px">
      {hedge.get("primary_hedge_theme", "")}
    </div>
    <div style="display:flex;gap:20px;flex-wrap:wrap">
      <div>
        <div style="font-size:.7em;color:#dc2626;font-weight:700;text-transform:uppercase;margin-bottom:4px">Avoid</div>
        {avoid_pills}
      </div>
      <div>
        <div style="font-size:.7em;color:#16a34a;font-weight:700;text-transform:uppercase;margin-bottom:4px">Overweight</div>
        {over_pills}
      </div>
    </div>
  </div>
  {rec_html}
</div>""")

    parts.append("</div>")
    return "".join(parts)


# ── Streaming bridge (thread + queue) ─────────────────────────────────────────
_log_queue:     queue.Queue  = queue.Queue()
_orig_print                  = builtins.print
_analysis_lock: threading.Lock = threading.Lock()


def _patched_print(*args, sep: str = " ", end: str = "\n", file=None, flush: bool = False) -> None:
    if file is None:
        _log_queue.put(sep.join(str(a) for a in args))
    _orig_print(*args, sep=sep, end=end, file=file, flush=flush)


def _run_in_thread(event_dict: dict, portfolio_dict: dict | None,
                   result_holder: dict, error_holder: dict) -> None:
    builtins.print = _patched_print
    try:
        from agent_harness import run_analysis
        result = asyncio.run(run_analysis(event_dict, portfolio_dict, show_ui=False))
        result_holder["result"] = result
    except Exception as exc:
        error_holder["error"] = str(exc)
    finally:
        builtins.print = _orig_print
        _log_queue.put("__DONE__")


# ── DB helpers ─────────────────────────────────────────────────────────────────
def _sync(coro):
    return asyncio.run(coro)


def load_history() -> list[list]:
    async def _fetch():
        import db
        await db.init_db()
        return await db.list_analyses()

    rows = _sync(_fetch())
    return [
        [
            r["analysis_id"],
            r["event_type"].replace("_", " ").title(),
            r["event_description"][:60],
            r["region"].title(),
            f'{r["portfolio_score"]:+.2f}' if r["portfolio_score"] is not None else "—",
            r["created_at"][:16].replace("T", " "),
            "✓" if r["verdict_passed"] else "✗",
        ]
        for r in rows
    ]


def load_single_analysis(analysis_id: str) -> str:
    async def _fetch():
        import db
        raw = await db.get_analysis(analysis_id.strip())
        return json.loads(raw) if raw else None

    data = _sync(_fetch())
    if data is None:
        return f"<p style='color:red;padding:12px'>Analysis '{analysis_id}' not found.</p>"
    return render_analysis_html(data)


# ── Theme / CSS (defined at module level so launch() can reference them) ───────
_THEME = gr.themes.Soft(
    primary_hue="blue",
    neutral_hue="slate",
    font=[gr.themes.GoogleFont("Inter"), "ui-sans-serif", "sans-serif"],
).set(
    body_background_fill="#f1f5f9",
    block_background_fill="#ffffff",
    button_primary_background_fill="#1d4ed8",
    button_primary_background_fill_hover="#1e40af",
    button_primary_text_color="white",
)

_CSS = """
#run-btn { font-size: 1em; font-weight: 700; height: 48px; }
#log-box textarea {
    font-family: 'JetBrains Mono', 'Fira Code', 'Consolas', monospace;
    font-size: .82em;
    background: #0f172a;
    color: #94d1ff;
}
.gradio-container { max-width: 1300px !important; }
#hdr { text-align: center; padding: 14px 0 4px; }
"""


# ── Gradio app ─────────────────────────────────────────────────────────────────
def build_ui() -> gr.Blocks:
    with gr.Blocks(title="Macro Research Agent") as demo:

        gr.HTML("""<div id="hdr">
  <h1 style="margin:0;font-size:1.75em;font-weight:900;color:#0f172a">
    🌐 Macro Research Agent
  </h1>
  <p style="margin:5px 0 0;color:#64748b;font-size:.95em">
    AI-powered causal effects analysis for Indian equity portfolios
  </p>
</div>""")

        with gr.Tabs():

            # ── Tab 1: Run Analysis ────────────────────────────────────────────
            with gr.Tab("🔬 Run Analysis"):
                with gr.Row(equal_height=False):

                    # Left panel — inputs
                    with gr.Column(scale=2, min_width=320):
                        gr.Markdown("#### Macro Event")
                        evt_type = gr.Dropdown(
                            choices=["tariff", "oil_price", "rate_decision",
                                     "currency", "policy", "geopolitical", "other"],
                            value="tariff",
                            label="Event type",
                        )
                        desc = gr.Textbox(
                            label="Description (plain English)",
                            placeholder="e.g.  RBI surprises with 50 bps rate cut amid slowing growth",
                            lines=2,
                        )
                        with gr.Row():
                            region = gr.Dropdown(
                                choices=["india", "usa", "china", "global",
                                         "middle_east", "europe"],
                                value="india",
                                label="Region",
                            )
                            magnitude = gr.Dropdown(
                                choices=["low", "medium", "high"],
                                value="medium",
                                label="Magnitude",
                            )
                        direction = gr.Dropdown(
                            choices=["positive", "negative", "mixed"],
                            value="negative",
                            label="Direction",
                        )

                        gr.Markdown("#### Portfolio (optional)")
                        use_demo = gr.Checkbox(
                            label="Use demo portfolio  (8 Indian blue-chips)",
                            value=False,
                        )
                        csv_file = gr.File(
                            label="Upload portfolio CSV",
                            file_types=[".csv"],
                            type="filepath",
                        )
                        with gr.Accordion("CSV format / template", open=False):
                            gr.Textbox(
                                value=CSV_TEMPLATE,
                                label="Copy & save as portfolio.csv",
                                lines=6,
                                interactive=False,
                            )

                        with gr.Row():
                            run_btn  = gr.Button("▶  Run Analysis",
                                                 variant="primary", elem_id="run-btn")
                            demo_btn = gr.Button("⚡  Load Demo Event",
                                                 variant="secondary")

                    # Right panel — outputs
                    with gr.Column(scale=3, min_width=500):
                        log_box = gr.Textbox(
                            label="Live progress",
                            lines=9,
                            max_lines=14,
                            interactive=False,
                            elem_id="log-box",
                            placeholder="Phase-by-phase progress will stream here…",
                        )
                        result_html = gr.HTML(label="Analysis report")

            # ── Tab 2: History ─────────────────────────────────────────────────
            with gr.Tab("📚 History"):
                gr.Markdown("Past analyses saved to SQLite. Click **Refresh** after each new run.")
                with gr.Row():
                    refresh_btn = gr.Button("🔄  Refresh", size="sm")
                history_df = gr.Dataframe(
                    headers=["ID", "Type", "Description", "Region", "Score", "Date", "✓"],
                    datatype=["str"] * 7,
                    label="Saved analyses — most recent first",
                    interactive=False,
                    wrap=True,
                )
                with gr.Row():
                    sel_id  = gr.Textbox(
                        label="Paste an Analysis ID to view the full report",
                        placeholder="tariff-india-raises-import-tariff-20250513",
                        scale=4,
                    )
                    view_btn = gr.Button("👁  View", variant="primary", scale=1)
                hist_html = gr.HTML()

        # ── Event wiring ───────────────────────────────────────────────────────

        def load_demo_event(_):
            return (
                "tariff",
                "India raises import tariffs on electronics and components by 25%",
                "india", "high", "mixed",
            )

        demo_btn.click(
            fn=load_demo_event,
            inputs=[demo_btn],
            outputs=[evt_type, desc, region, magnitude, direction],
        )

        def run_stream(evt_type_v, desc_v, region_v, mag_v, dir_v, csv_f, use_demo_v):
            if not desc_v.strip():
                yield "⚠  Please enter an event description.", ""
                return

            event_dict = {
                "event_type":  evt_type_v,
                "description": desc_v.strip(),
                "region":      region_v,
                "magnitude":   mag_v,
                "direction":   dir_v,
            }

            portfolio_dict: dict | None = None
            if use_demo_v:
                portfolio_dict = DEMO_PORTFOLIO
            elif csv_f is not None:
                pf, err = parse_portfolio_csv(csv_f)
                if err:
                    yield f"⚠  {err}", ""
                    return
                portfolio_dict = pf

            if not _analysis_lock.acquire(blocking=False):
                yield "⚠  Another analysis is already running. Please wait.", ""
                return

            try:
                # Drain any stale messages
                while not _log_queue.empty():
                    try:
                        _log_queue.get_nowait()
                    except queue.Empty:
                        break

                result_holder: dict = {}
                error_holder:  dict = {}

                thread = threading.Thread(
                    target=_run_in_thread,
                    args=(event_dict, portfolio_dict, result_holder, error_holder),
                    daemon=True,
                )
                thread.start()

                logs = ["▶  Analysis started…"]
                yield "\n".join(logs), ""

                while True:
                    try:
                        msg = _log_queue.get(timeout=300)
                        if msg == "__DONE__":
                            break
                        logs.append(msg)
                        yield "\n".join(logs), ""
                    except queue.Empty:
                        logs.append("⚠  Timeout — no response from agent after 5 min.")
                        break

                thread.join(timeout=10)

                if "error" in error_holder:
                    logs.append(f"\n✗  Error: {error_holder['error']}")
                    yield (
                        "\n".join(logs),
                        f'<div style="color:red;padding:16px;border:1px solid #fca5a5;'
                        f'border-radius:8px">Error: {error_holder["error"]}</div>',
                    )
                elif "result" in result_holder:
                    logs.append("\n✓  Analysis complete!")
                    yield "\n".join(logs), render_analysis_html(result_holder["result"].model_dump())
                else:
                    yield "\n".join(logs), "<div style='color:orange'>No result returned.</div>"
            finally:
                _analysis_lock.release()

        run_btn.click(
            fn=run_stream,
            inputs=[evt_type, desc, region, magnitude, direction, csv_file, use_demo],
            outputs=[log_box, result_html],
        )

        def do_refresh():
            return load_history()

        refresh_btn.click(fn=do_refresh, outputs=[history_df])
        demo.load(fn=do_refresh, outputs=[history_df])

        def do_view(aid):
            if not (aid or "").strip():
                return "<p style='color:#94a3b8;padding:12px'>Enter an analysis ID above.</p>"
            return load_single_analysis(aid)

        view_btn.click(fn=do_view, inputs=[sel_id], outputs=[hist_html])
        sel_id.submit(fn=do_view, inputs=[sel_id], outputs=[hist_html])

    return demo


if __name__ == "__main__":
    ui = build_ui()
    ui.launch(
        server_name="0.0.0.0",
        server_port=7860,
        show_error=True,
        theme=_THEME,
        css=_CSS,
    )
