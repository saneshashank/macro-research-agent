"""
CLI entry point for the Macro Research Agent.

Usage:
    uv run main.py                          # interactive mode
    uv run main.py --demo                   # run a hardcoded demo event
    uv run main.py --list                   # list saved analyses
    uv run main.py --show <id>              # display a saved analysis
    uv run main.py --compare <id1> <id2>   # compare two analyses
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


# ── Demo Data ──────────────────────────────────────────────────────────────────

DEMO_EVENT = {
    "event_type": "tariff",
    "description": "India raises import tariffs on electronics and components by 25%",
    "region": "india",
    "magnitude": "high",
    "direction": "mixed",
}

DEMO_PORTFOLIO = {
    "holdings": [
        {"ticker": "TCS",       "sector": "IT",               "weight_pct": 20.0},
        {"ticker": "RELIANCE",  "sector": "Energy/Oil&Gas",   "weight_pct": 18.0},
        {"ticker": "HDFCBANK",  "sector": "BFSI",             "weight_pct": 15.0},
        {"ticker": "HINDUNILVR","sector": "FMCG",             "weight_pct": 12.0},
        {"ticker": "MARUTI",    "sector": "Auto",             "weight_pct": 10.0},
        {"ticker": "SUNPHARMA", "sector": "Pharma",           "weight_pct": 10.0},
        {"ticker": "DIXON",     "sector": "Consumer Durables","weight_pct": 8.0},
        {"ticker": "TATAPOWER", "sector": "Energy/Oil&Gas",   "weight_pct": 7.0},
    ]
}


# ── Interactive Prompts ────────────────────────────────────────────────────────

def prompt_event() -> dict:
    print("\n── MACRO EVENT ──────────────────────────────────────")
    print("Event types: tariff, oil_price, rate_decision, currency, policy, geopolitical, other")
    event_type = input("Event type [tariff]: ").strip() or "tariff"

    description = input("Description (plain English): ").strip()
    if not description:
        print("Description is required.")
        sys.exit(1)

    print("Regions: india, usa, china, global, middle_east, europe")
    region    = input("Region [india]: ").strip() or "india"
    magnitude = input("Magnitude (low/medium/high) [medium]: ").strip() or "medium"
    direction = input("Direction (positive/negative/mixed) [negative]: ").strip() or "negative"

    return {
        "event_type": event_type,
        "description": description,
        "region": region,
        "magnitude": magnitude,
        "direction": direction,
    }


def prompt_portfolio() -> dict | None:
    add = input("\nAdd portfolio holdings? (y/n) [n]: ").strip().lower()
    if add != "y":
        return None

    holdings = []
    print("\nEnter holdings one by one. Leave ticker blank to finish.")
    while True:
        ticker = input("  Ticker (e.g. RELIANCE): ").strip().upper()
        if not ticker:
            break
        sector = input("  Sector (e.g. Energy/Oil&Gas): ").strip()
        weight = float(input("  Weight % (e.g. 15): ").strip())
        holdings.append({"ticker": ticker, "sector": sector, "weight_pct": weight})

    return {"holdings": holdings} if holdings else None


# ── MCP helper for display-only commands ──────────────────────────────────────

async def _mcp_call(tool: str, arguments: dict) -> str:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    server_path = str(Path(__file__).parent / "macro_mcp_server.py")
    server_params = StdioServerParameters(command=sys.executable, args=[server_path])

    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await session.call_tool(tool, arguments=arguments)
            return result.content[0].text


# ── Main ───────────────────────────────────────────────────────────────────────

async def async_main() -> None:
    args = sys.argv[1:]

    if "--list" in args:
        import db
        await db.init_db()
        analyses = await db.list_analyses()
        if not analyses:
            print("No analyses saved yet. Run --demo to create one.")
            return
        print(f"\n{'ID':<42} {'Type':<15} {'Score':>6}  Description")
        print("-" * 95)
        for a in analyses:
            score = f"{a['portfolio_score']:+.2f}" if a["portfolio_score"] is not None else "  N/A"
            print(f"{a['analysis_id']:<42} {a['event_type']:<15} {score:>6}  {a['event_description'][:45]}")
        return

    if "--show" in args:
        idx = args.index("--show")
        if idx + 1 >= len(args):
            print("Usage: uv run main.py --show <analysis_id>")
            sys.exit(1)
        print(await _mcp_call("show_effects_ui", {"analysis_id": args[idx + 1]}))
        return

    if "--compare" in args:
        idx = args.index("--compare")
        if idx + 2 >= len(args):
            print("Usage: uv run main.py --compare <id1> <id2>")
            sys.exit(1)
        print(await _mcp_call("compare_analyses", {"analysis_id_1": args[idx + 1], "analysis_id_2": args[idx + 2]}))
        return

    if "--demo" in args:
        from agent_harness import run_analysis
        print("\nRunning DEMO: India electronics tariff rise (+25%)")
        print("Portfolio: 8-stock diversified Indian equity portfolio\n")
        await run_analysis(
            event_dict=DEMO_EVENT,
            portfolio_dict=DEMO_PORTFOLIO,
            analysis_id="demo-electronics-tariff-20250513",
        )
        return

    # Interactive mode
    from agent_harness import run_analysis
    print("\n╔══════════════════════════════════════════╗")
    print("║  MACRO RESEARCH AGENT — Interactive CLI  ║")
    print("╚══════════════════════════════════════════╝")
    event_dict    = prompt_event()
    portfolio_dict = prompt_portfolio()
    print(f"\nStarting analysis: {event_dict['description']}")
    await run_analysis(event_dict=event_dict, portfolio_dict=portfolio_dict)


def main() -> None:
    asyncio.run(async_main())


if __name__ == "__main__":
    main()
