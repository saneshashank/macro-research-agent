"""
MCP Server — 7 tools for the Macro Research Agent.

Run with:  uv run mcp dev macro_mcp_server.py
Or via harness subprocess (stdio transport).

Tool design follows Session 4 guidelines:
- Type hints on all args (FastMCP derives inputSchema from them)
- Always return a string (errors included)
- Never raise uncaught exceptions — return error text so the agent can reason about it
"""

from __future__ import annotations

import json
from datetime import datetime

from fastmcp import FastMCP
from ddgs import DDGS

import db

mcp = FastMCP("Macro Research Agent")


# ── Tool 1: Web Search ─────────────────────────────────────────────────────────

@mcp.tool
async def search_macro_news(query: str, region: str = "india") -> str:
    """Search for recent news about a macroeconomic event.

    Returns a summary of the top 5 results with titles, snippets, and source URLs.
    Call this before generating any effects chain to ground the analysis in recent facts.

    Args:
        query: The macro event or topic to search for
        region: Geographic focus — india, usa, china, global, middle_east, europe
    """
    try:
        search_query = f"{query} {region} economy impact 2024 2025"
        with DDGS() as ddgs:
            results = list(ddgs.text(search_query, max_results=6))

        if not results:
            return f"No results found for: {query}"

        lines = [f"Search: '{search_query}'\n"]
        for i, r in enumerate(results, 1):
            lines.append(f"{i}. {r.get('title', 'No title')}")
            lines.append(f"   {r.get('body', '')[:300]}")
            lines.append(f"   Source: {r.get('href', 'unknown')}\n")

        return "\n".join(lines)
    except Exception as e:
        return f"Search failed: {str(e)}. Proceed with general knowledge."


# ── Tool 2: Sector Context ─────────────────────────────────────────────────────

@mcp.tool
async def get_sector_context(sector: str, event_type: str) -> str:
    """Get sector-specific context for how an Indian market sector historically responds
    to a given macro event type.

    Returns sensitivity rating, key companies, and historical precedents.

    Args:
        sector: Indian market sector e.g. IT, BFSI, FMCG, Energy, Pharma, Auto
        event_type: tariff, oil_price, rate_decision, currency, policy, geopolitical
    """
    try:
        query = f"India {sector} sector impact {event_type} historical analysis NSE"
        with DDGS() as ddgs:
            results = list(ddgs.text(query, max_results=4))

        if not results:
            return f"No context found for {sector} + {event_type}"

        lines = [f"Sector context: {sector} | Event type: {event_type}\n"]
        for r in results:
            lines.append(f"• {r.get('title', '')}")
            lines.append(f"  {r.get('body', '')[:250]}")
            lines.append(f"  {r.get('href', '')}\n")

        return "\n".join(lines)
    except Exception as e:
        return f"Context search failed: {str(e)}"


# ── Tool 3: Save Analysis ──────────────────────────────────────────────────────

@mcp.tool
async def save_analysis(analysis_id: str, analysis_json: str) -> str:
    """Save a completed MacroAnalysis to the local SQLite database.

    Args:
        analysis_id: Unique identifier for this analysis (e.g. 'tariff-electronics-20250513')
        analysis_json: Full MacroAnalysis as a JSON string
    """
    try:
        await db.init_db()
        await db.save_analysis(analysis_id, analysis_json)
        return f"Saved analysis '{analysis_id}' to database."
    except Exception as e:
        return f"Failed to save analysis: {str(e)}"


# ── Tool 4: Get Past Analysis ──────────────────────────────────────────────────

@mcp.tool
async def get_past_analysis(analysis_id: str) -> str:
    """Retrieve a previously saved analysis by its ID.

    Args:
        analysis_id: The ID used when saving the analysis
    """
    try:
        await db.init_db()
        result = await db.get_analysis(analysis_id)
        if result is None:
            return f"Analysis '{analysis_id}' not found. Use list_analyses to see available IDs."
        return result
    except Exception as e:
        return f"Failed to retrieve analysis: {str(e)}"


# ── Tool 5: List Analyses ──────────────────────────────────────────────────────

@mcp.tool
async def list_analyses() -> str:
    """List all saved analyses with their IDs, event descriptions, and dates.

    Returns a formatted table sorted by most recent first.
    """
    try:
        await db.init_db()
        analyses = await db.list_analyses()
        if not analyses:
            return "No analyses saved yet."

        lines = [f"{'ID':<35} {'Type':<15} {'Region':<8} {'Score':>6}  {'Date':<20}  Description"]
        lines.append("-" * 100)
        for a in analyses:
            score = f"{a['portfolio_score']:.2f}" if a["portfolio_score"] is not None else "  N/A"
            date = a["created_at"][:19]
            desc = a["event_description"][:50]
            lines.append(
                f"{a['analysis_id']:<35} {a['event_type']:<15} {a['region']:<8} "
                f"{score:>6}  {date:<20}  {desc}"
            )
        return "\n".join(lines)
    except Exception as e:
        return f"Failed to list analyses: {str(e)}"


# ── Tool 6: Compare Analyses ───────────────────────────────────────────────────

@mcp.tool
async def compare_analyses(analysis_id_1: str, analysis_id_2: str) -> str:
    """Compare two saved analyses: overlapping sector impacts, divergences,
    and net portfolio score difference.

    Args:
        analysis_id_1: First analysis ID
        analysis_id_2: Second analysis ID
    """
    try:
        await db.init_db()
        raw1, raw2 = await db.get_two_analyses(analysis_id_1, analysis_id_2)

        if raw1 is None:
            return f"Analysis '{analysis_id_1}' not found."
        if raw2 is None:
            return f"Analysis '{analysis_id_2}' not found."

        a1 = json.loads(raw1)
        a2 = json.loads(raw2)

        def extract_sectors(analysis: dict) -> dict[str, str]:
            sectors: dict[str, str] = {}
            chain = analysis.get("effects_chain", {})
            for order_key in ("first_order", "second_order", "third_order"):
                for effect in chain.get(order_key, []):
                    for impact in effect.get("sector_impacts", []):
                        sector = impact.get("sector", "")
                        direction = impact.get("direction", "")
                        if sector not in sectors:
                            sectors[sector] = direction
            return sectors

        s1 = extract_sectors(a1)
        s2 = extract_sectors(a2)

        common = set(s1) & set(s2)
        only_in_1 = set(s1) - set(s2)
        only_in_2 = set(s2) - set(s1)

        lines = [
            f"COMPARISON: {analysis_id_1}  vs  {analysis_id_2}",
            f"\nEvent 1: {a1.get('event', {}).get('description', '')}",
            f"Event 2: {a2.get('event', {}).get('description', '')}",
            "\n--- SECTORS IN BOTH CHAINS ---",
        ]
        for s in sorted(common):
            agreement = "AGREE" if s1[s] == s2[s] else f"DIVERGE ({s1[s]} vs {s2[s]})"
            lines.append(f"  {s:<25} {agreement}")

        lines.append(f"\n--- ONLY IN '{analysis_id_1}' ---")
        for s in sorted(only_in_1):
            lines.append(f"  {s:<25} {s1[s]}")

        lines.append(f"\n--- ONLY IN '{analysis_id_2}' ---")
        for s in sorted(only_in_2):
            lines.append(f"  {s:<25} {s2[s]}")

        score1 = a1.get("portfolio_report", {}).get("portfolio_net_score") if a1.get("portfolio_report") else None
        score2 = a2.get("portfolio_report", {}).get("portfolio_net_score") if a2.get("portfolio_report") else None

        if score1 is not None and score2 is not None:
            lines.append(f"\n--- PORTFOLIO SCORE ---")
            lines.append(f"  {analysis_id_1}: {score1:+.2f}")
            lines.append(f"  {analysis_id_2}: {score2:+.2f}")
            lines.append(f"  Difference: {score2 - score1:+.2f}")

        return "\n".join(lines)
    except Exception as e:
        return f"Comparison failed: {str(e)}"


# ── Tool 7: Show Effects UI ────────────────────────────────────────────────────

@mcp.tool
async def show_effects_ui(analysis_id: str) -> str:
    """Render the effects chain for a saved analysis as a formatted text tree.

    Shows 1st/2nd/3rd order effects with sector impact indicators.
    + = positive, - = negative, ~ = neutral/mixed.

    Args:
        analysis_id: The analysis ID to display
    """
    try:
        await db.init_db()
        raw = await db.get_analysis(analysis_id)
        if raw is None:
            return f"Analysis '{analysis_id}' not found."

        data = json.loads(raw)
        event = data.get("event", {})
        chain = data.get("effects_chain", {})
        portfolio = data.get("portfolio_report")
        hedge = data.get("hedge_report", {})
        verdict = data.get("verdict", {})

        def direction_icon(d: str) -> str:
            return {"positive": "+", "negative": "-", "neutral": "~", "mixed": "±"}.get(d, "?")

        def magnitude_bar(m: str) -> str:
            return {"low": "▪", "medium": "▪▪", "high": "▪▪▪"}.get(m, "?")

        lines = [
            "=" * 70,
            f"MACRO ANALYSIS: {analysis_id}",
            "=" * 70,
            f"Event:     {event.get('description', '')}",
            f"Type:      {event.get('event_type', '')}  |  Region: {event.get('region', '')}",
            f"Direction: {event.get('direction', '')}  |  Magnitude: {event.get('magnitude', '')}",
            f"Verdict:   {'✓ PASSED' if verdict.get('passed') else '✗ FAILED'}  "
            f"(confidence: {verdict.get('confidence', 0):.0%})",
            "",
        ]

        for order_key, label in [
            ("first_order", "1ST ORDER EFFECTS — Direct & Immediate"),
            ("second_order", "2ND ORDER EFFECTS — Cascading Consequences"),
            ("third_order", "3RD ORDER EFFECTS — Systemic & Long-term"),
        ]:
            effects = chain.get(order_key, [])
            if not effects:
                continue
            lines.append(f"┌─ {label}")
            for effect in effects:
                lines.append(f"│  ► {effect.get('label', '')}")
                lines.append(f"│    {effect.get('mechanism', '')[:80]}")
                for impact in effect.get("sector_impacts", []):
                    icon = direction_icon(impact.get("direction", ""))
                    bar = magnitude_bar(impact.get("magnitude", ""))
                    conf = impact.get("confidence", 0)
                    lines.append(
                        f"│      [{icon}] {impact.get('sector', ''):<22} {bar:<4} "
                        f"conf:{conf:.0%}  — {impact.get('reasoning', '')[:55]}"
                    )
                lines.append("│")
            lines.append("")

        lines.append(f"SUMMARY: {chain.get('summary', '')}")
        lines.append(f"KEY UNCERTAINTY: {chain.get('key_uncertainty', '')}")

        if portfolio:
            lines += [
                "",
                "─" * 70,
                f"PORTFOLIO IMPACT  (net score: {portfolio.get('portfolio_net_score', 0):+.2f})",
                f"Most exposed:   {portfolio.get('most_exposed_holding', 'N/A')}",
                f"Most resilient: {portfolio.get('most_resilient_holding', 'N/A')}",
                portfolio.get("overall_assessment", ""),
                "",
                f"{'Ticker':<12} {'Sector':<20} {'Wt%':>5}  {'Impact':<10} {'Score':>6}",
                "-" * 60,
            ]
            for h in portfolio.get("holdings_impact", []):
                icon = direction_icon(h.get("impact_direction", ""))
                lines.append(
                    f"{h.get('ticker', ''):<12} {h.get('sector', ''):<20} "
                    f"{h.get('weight_pct', 0):>4.1f}%  "
                    f"[{icon}] {h.get('impact_magnitude', ''):<8} "
                    f"{h.get('net_exposure_score', 0):>+6.2f}"
                )

        if hedge.get("recommendations"):
            lines += [
                "",
                "─" * 70,
                f"HEDGE STRATEGY: {hedge.get('primary_hedge_theme', '')}",
                f"Overweight:  {', '.join(hedge.get('sectors_to_overweight', []))}",
                f"Avoid:       {', '.join(hedge.get('sectors_to_avoid', []))}",
                "",
            ]
            type_icons = {
                "defensive_hedge": "🛡",
                "positive_beneficiary": "▲",
                "tactical_rotation": "↔",
            }
            for rec in hedge.get("recommendations", []):
                icon = type_icons.get(rec.get("type", ""), "•")
                lines.append(
                    f"  {icon} {rec.get('ticker_or_sector', ''):<20} "
                    f"[{rec.get('conviction', '')}] {rec.get('time_horizon', '')}"
                )
                lines.append(f"    {rec.get('rationale', '')[:80]}")
                lines.append(f"    ⚠ {rec.get('caveat', '')[:70]}")
                lines.append("")

        lines.append("=" * 70)
        return "\n".join(lines)
    except Exception as e:
        return f"UI render failed: {str(e)}"


if __name__ == "__main__":
    mcp.run()
