"""
Agent Harness — 5-phase orchestration for the Macro Research Agent.

Phase 1: Research   — call MCP search tools to ground the analysis
Phase 2: Chain      — LLM generates EffectsChain (reasoning=medium)
Phase 3: Verify     — verifier LLM validates the chain (reasoning=medium)
Phase 4: Portfolio  — overlay chain on holdings if provided (reasoning=off)
Phase 5: Hedges     — generate hedge recommendations (reasoning=low)

Then saves to SQLite and optionally renders the effects UI.
"""

from __future__ import annotations

import asyncio
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from gateway import Gateway
from models import (
    EffectsChain,
    HedgeReport,
    MacroAnalysis,
    MacroEvent,
    PortfolioInput,
    PortfolioReport,
    Verdict,
)
from prompts import (
    EFFECTS_CHAIN_SYSTEM,
    HEDGE_SYSTEM,
    PORTFOLIO_SYSTEM,
    VERIFIER_SYSTEM,
)

SERVER_PATH = str(Path(__file__).parent / "macro_mcp_server.py")
PYTHON = sys.executable


async def run_analysis(
    event_dict: dict,
    portfolio_dict: dict | None = None,
    analysis_id: str | None = None,
    show_ui: bool = True,
) -> MacroAnalysis:
    """
    Full 5-phase macro analysis pipeline.

    Args:
        event_dict:     Dict matching MacroEvent schema
        portfolio_dict: Optional dict matching PortfolioInput schema
        analysis_id:    Optional ID; auto-generated from event if omitted
        show_ui:        Whether to call show_effects_ui after saving
    """
    event = MacroEvent.model_validate(event_dict)
    portfolio_input: PortfolioInput | None = (
        PortfolioInput.model_validate(portfolio_dict) if portfolio_dict else None
    )

    if analysis_id is None:
        slug = event.description[:30].lower().replace(" ", "-").replace(",", "")
        analysis_id = f"{event.event_type}-{slug}-{datetime.now(timezone.utc).strftime('%Y%m%d')}"

    gateway = Gateway()

    server_params = StdioServerParameters(
        command=PYTHON,
        args=[SERVER_PATH],
        env=None,
    )

    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()

            # ── Phase 1: Research ─────────────────────────────────────────────
            print(f"\n[Phase 1] Searching for context on: {event.description}")
            news_context, sources = await _research_phase(session, event, gateway)
            print(f"  ✓ Fetched context ({len(news_context)} chars, {len(sources)} sources)")

            # ── Phase 2: Effects Chain Generation ────────────────────────────
            print("\n[Phase 2] Generating effects chain (reasoning=medium)...")
            chain = await _generate_effects_chain(event, news_context, gateway)
            print(
                f"  ✓ Chain generated: {len(chain.first_order)} 1st, "
                f"{len(chain.second_order)} 2nd, {len(chain.third_order)} 3rd order effects"
            )

            # ── Phase 3: Verification ─────────────────────────────────────────
            print("\n[Phase 3] Verifying chain logic (reasoning=medium)...")
            verdict = await _verify_chain(chain, gateway)
            print(f"  {'✓ Passed' if verdict.passed else '✗ Failed'} — confidence: {verdict.confidence:.0%}")

            if not verdict.passed and verdict.chain_flaws:
                print(f"  Found {len(verdict.chain_flaws)} flaw(s). Regenerating chain...")
                chain = await _generate_effects_chain(event, news_context, gateway, flaws=verdict.chain_flaws)
                verdict = await _verify_chain(chain, gateway)
                print(f"  Retry verdict: {'✓ Passed' if verdict.passed else '✗ Failed'}")

            # ── Phase 4: Portfolio Overlay (optional) ─────────────────────────
            portfolio_report: PortfolioReport | None = None
            if portfolio_input:
                print(f"\n[Phase 4] Analyzing {len(portfolio_input.holdings)}-holding portfolio...")
                portfolio_report = await _analyze_portfolio(chain, portfolio_input, gateway)
                print(f"  ✓ Portfolio net score: {portfolio_report.portfolio_net_score:+.2f}")

            # ── Phase 5: Hedge Recommendations ───────────────────────────────
            print("\n[Phase 5] Generating hedge recommendations (reasoning=low)...")
            hedge_report = await _generate_hedges(chain, portfolio_report, gateway)
            print(f"  ✓ {len(hedge_report.recommendations)} recommendations generated")

            # ── Assemble Final Analysis ───────────────────────────────────────
            analysis = MacroAnalysis(
                analysis_id=analysis_id,
                event=event,
                created_at=datetime.now(timezone.utc),
                effects_chain=chain,
                verdict=verdict,
                portfolio_report=portfolio_report,
                hedge_report=hedge_report,
                news_sources=sources,
            )

            # ── Save to SQLite via MCP tool ───────────────────────────────────
            print(f"\n[Save] Storing analysis '{analysis_id}'...")
            save_result = await session.call_tool(
                "save_analysis",
                arguments={
                    "analysis_id": analysis_id,
                    "analysis_json": analysis.model_dump_json(),
                },
            )
            print(f"  ✓ {save_result.content[0].text}")

            # ── Render UI ─────────────────────────────────────────────────────
            if show_ui:
                print()
                ui_result = await session.call_tool(
                    "show_effects_ui",
                    arguments={"analysis_id": analysis_id},
                )
                print(ui_result.content[0].text)

    return analysis


# ── Phase Implementations ──────────────────────────────────────────────────────

async def _research_phase(
    session: ClientSession,
    event: MacroEvent,
    gateway: Gateway,
) -> tuple[str, list[str]]:
    """Call MCP search tools and return aggregated context + source list."""
    sources: list[str] = []
    context_parts: list[str] = []

    # Primary search on the event
    news_result = await session.call_tool(
        "search_macro_news",
        arguments={"query": event.description, "region": event.region},
    )
    news_text = news_result.content[0].text
    context_parts.append(f"=== RECENT NEWS ===\n{news_text}")
    sources.append(f"search:{event.description}")

    # Sector context for the most likely directly-affected sectors
    sector_map: dict[str, list[str]] = {
        "tariff": ["IT", "Auto", "Consumer Durables", "Chemicals"],
        "oil_price": ["Energy/Oil&Gas", "FMCG", "Auto", "Chemicals"],
        "rate_decision": ["BFSI", "Real Estate", "Infra/Capex"],
        "currency": ["IT", "Pharma", "Energy/Oil&Gas", "FMCG"],
        "policy": ["Infra/Capex", "Agriculture", "BFSI"],
        "geopolitical": ["Energy/Oil&Gas", "Metals", "BFSI"],
        "other": ["BFSI", "IT"],
    }
    target_sectors = sector_map.get(event.event_type, ["BFSI", "IT"])

    # Fetch sector context in parallel
    sector_tasks = [
        session.call_tool(
            "get_sector_context",
            arguments={"sector": s, "event_type": event.event_type},
        )
        for s in target_sectors[:3]  # limit to 3 sectors to stay within token budget
    ]
    sector_results = await asyncio.gather(*sector_tasks)
    for sector, result in zip(target_sectors[:3], sector_results):
        context_parts.append(f"=== {sector.upper()} SECTOR CONTEXT ===\n{result.content[0].text}")
        sources.append(f"sector_context:{sector}")

    return "\n\n".join(context_parts), sources


async def _generate_effects_chain(
    event: MacroEvent,
    news_context: str,
    gateway: Gateway,
    flaws: list | None = None,
) -> EffectsChain:
    """Phase 2: Generate the 3-layer effects chain."""
    flaw_addendum = ""
    if flaws:
        flaw_lines = "\n".join(
            f"- [{f.flaw_type}] at '{f.location}': {f.description}" for f in flaws
        )
        flaw_addendum = (
            f"\n\nIMPORTANT — Previous attempt had these logical flaws. Fix them:\n{flaw_lines}"
        )

    user_content = (
        f"MACRO EVENT:\n{event.model_dump_json(indent=2)}\n\n"
        f"RESEARCH CONTEXT:\n{news_context[:4000]}"  # truncate to stay within context
        f"{flaw_addendum}"
    )

    return gateway.structured_call(
        messages=[{"role": "user", "content": user_content}],
        system=EFFECTS_CHAIN_SYSTEM,
        output_model=EffectsChain,
        reasoning="medium",
        cache_system=True,
    )


async def _verify_chain(chain: EffectsChain, gateway: Gateway) -> Verdict:
    """Phase 3: Independent verifier checks the chain for logical consistency."""
    return gateway.structured_call(
        messages=[
            {
                "role": "user",
                "content": (
                    "Verify this effects chain for logical consistency and India-specific accuracy:\n\n"
                    + chain.model_dump_json(indent=2)
                ),
            }
        ],
        system=VERIFIER_SYSTEM,
        output_model=Verdict,
        reasoning="medium",
        cache_system=False,
    )


async def _analyze_portfolio(
    chain: EffectsChain,
    portfolio: PortfolioInput,
    gateway: Gateway,
) -> PortfolioReport:
    """Phase 4: Overlay the effects chain on the user's holdings."""
    return gateway.structured_call(
        messages=[
            {
                "role": "user",
                "content": (
                    f"EFFECTS CHAIN:\n{chain.model_dump_json(indent=2)}\n\n"
                    f"PORTFOLIO HOLDINGS:\n{portfolio.model_dump_json(indent=2)}"
                ),
            }
        ],
        system=PORTFOLIO_SYSTEM,
        output_model=PortfolioReport,
        reasoning="off",
        cache_system=True,
    )


async def _generate_hedges(
    chain: EffectsChain,
    portfolio_report: PortfolioReport | None,
    gateway: Gateway,
) -> HedgeReport:
    """Phase 5: Generate hedge and beneficiary recommendations."""
    content = f"EFFECTS CHAIN:\n{chain.model_dump_json(indent=2)}"
    if portfolio_report:
        content += f"\n\nPORTFOLIO IMPACT REPORT:\n{portfolio_report.model_dump_json(indent=2)}"

    return gateway.structured_call(
        messages=[{"role": "user", "content": content}],
        system=HEDGE_SYSTEM,
        output_model=HedgeReport,
        reasoning="low",
        cache_system=True,
    )
