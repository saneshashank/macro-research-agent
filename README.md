# Macro Research Agent

A geopolitical and macroeconomic research assistant that analyzes the cascade of effects from macro events (tariff rises, oil price shocks, RBI decisions, government policies) and their impact on an Indian equity portfolio.

## What It Does

1. **Researches** the event via live web search (DuckDuckGo, no API key needed)
2. **Generates** a 1st → 2nd → 3rd order effects chain on Indian market sectors
3. **Verifies** chain logic with an independent verifier agent
4. **Overlays** the chain on your portfolio holdings (optional)
5. **Recommends** sectors and stocks that hedge or benefit from the event
6. **Saves** all analyses to local SQLite for historical comparison

## Setup

```bash
# 1. Clone / navigate to this directory
cd code-projects/macro-research-agent

# 2. Copy and fill in .env
cp .env.example .env
# Edit .env — set ANTHROPIC_API_KEY=sk-ant-...

# 3. Install dependencies (managed by uv)
uv sync
```

## Usage

### Web UI (recommended)

```bash
uv run app.py
# Open http://localhost:7860
```

The UI has two tabs:
- **Run Analysis** — fill in the event form, optionally upload a portfolio CSV, click Run. Progress streams live phase-by-phase; the full report renders when done.
- **History** — browse all past analyses saved to SQLite; paste any ID to reload its report.

### Portfolio CSV format

Upload a CSV with these columns (weights must sum to ~100%):

```
ticker,sector,weight_pct
TCS,IT,25.0
RELIANCE,Energy/Oil&Gas,20.0
HDFCBANK,BFSI,20.0
INFY,IT,15.0
HINDUNILVR,FMCG,20.0
```

Accepted sector names: IT/Tech, BFSI, FMCG, Pharma, Auto, Metals, Energy/Oil&Gas, Infra/Capex, Real Estate, Telecom, Consumer Durables, Chemicals, Agriculture

### CLI

```bash
# Run the demo (tariff event + 8-stock portfolio)
uv run main.py --demo

# Interactive mode — enter your own event and portfolio
uv run main.py

# List all saved analyses
uv run main.py --list

# Display a saved analysis
uv run main.py --show <analysis-id>

# Compare two analyses side-by-side
uv run main.py --compare <id1> <id2>

# Inspect MCP tools directly (no LLM needed)
uv run mcp dev macro_mcp_server.py
```

## Architecture

```
app.py                Gradio web UI (port 7860)
main.py               CLI entry point
agent_harness.py      5-phase orchestration loop
├── gateway.py        Anthropic API wrapper (reasoning budget, structured output)
├── macro_mcp_server.py  FastMCP server (7 tools: search, CRUD, UI)
├── models.py         All Pydantic data models
├── prompts.py        System prompts for all LLM phases
└── db.py             SQLite persistence (aiosqlite)
```

## The 5 Phases

| Phase | Reasoning | Output Model |
|-------|-----------|--------------|
| 1. Research | — (tool calls) | Raw news + sector context |
| 2. Effects Chain | `medium` | `EffectsChain` |
| 3. Verify | `medium` | `Verdict` |
| 4. Portfolio Overlay | `off` | `PortfolioReport` |
| 5. Hedge Recommendations | `low` | `HedgeReport` |

## Event Types Supported

- `tariff` — import/export duty changes
- `oil_price` — Brent crude / WTI price shocks
- `rate_decision` — RBI repo rate decisions
- `currency` — INR/USD moves, dollar index
- `policy` — Indian government policy announcements (PLI, GST, budget)
- `geopolitical` — wars, sanctions, trade disputes
- `other` — anything else

## Indian Sectors Covered

IT/Tech, BFSI, FMCG, Pharma, Auto, Metals, Energy/Oil&Gas, Infra/Capex, Real Estate, Telecom, Consumer Durables, Chemicals, Agriculture

## Assignment Notes (EAGV3)

- **Session 4 assignment**: MCP server (`macro_mcp_server.py`) covers all three tool types — internet (search), CRUD (SQLite), UI (`show_effects_ui`)
- **Session 5 Assignment 4**: LLM Gateway V2 (`gateway.py`) with native structured output, prompt caching, and asymmetric reasoning budget. All outputs are Pydantic-validated. Verifier agent pattern implemented.
