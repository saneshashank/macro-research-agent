# Macro Research Agent — Project Specification

**Project**: Geopolitical & Macroeconomic Research Assistant  
**Assignment fit**: Session 4 (MCP + Prefab UI, 500–2500 pts) + Session 5 Assignment 4 (complex multi-step, LLM Gateway V2 + Pydantic)  
**Estimated build time**: 3–4 sessions  
**API keys required**: LLM Gateway (Groq/Gemini/Anthropic), optional: Alpha Vantage or Yahoo Finance for live prices

---

## 1. What It Does

User describes a macro event — "India raises import tariffs on electronics by 25%", "Brent crude crosses $100", "RBI holds rates amid food inflation" — and the agent:

1. **Fetches** recent news context for that event (web search)
2. **Decomposes** the event into a 3-layer effects chain (1st → 2nd → 3rd order)
3. **Validates** the chain for logical consistency (verifier agent)
4. **Overlays** the chain on the user's portfolio holdings (if provided)
5. **Recommends** sectors/stocks that hedge or benefit from the event
6. **Persists** the analysis to SQLite for comparison across events
7. **Renders** a Prefab UI showing the effects chain as an expandable tree with portfolio impact

---

## 2. Architecture Overview

```
User Input
    │
    ▼
┌─────────────────────────────────────────────────────┐
│  Harness (agent_harness.py)                          │
│  - Connects to MCP server                            │
│  - Builds system prompt from tool list               │
│  - Manages agent loop                                │
└──────────────────────┬──────────────────────────────┘
                       │
              ┌────────▼────────┐
              │  LLM Gateway V2  │
              │  (gateway.py)    │
              │  - Multi-provider│
              │  - Prompt cache  │
              │  - Reasoning knob│
              └────────┬────────┘
                       │ native tool_calls[]
         ┌─────────────▼──────────────┐
         │       MCP Server            │
         │  (macro_mcp_server.py)      │
         │                             │
         │  Tools:                     │
         │  • search_macro_news()      │
         │  • get_sector_context()     │
         │  • save_analysis()          │
         │  • get_past_analysis()      │
         │  • list_analyses()          │
         │  • compare_analyses()       │
         │  • show_effects_ui()        │
         └─────────────────────────────┘
                       │
         ┌─────────────▼──────────────┐
         │  Specialized Agent Calls    │
         │  (all via Gateway V2)       │
         │                             │
         │  1. Planner Agent           │
         │     reasoning="medium"      │
         │     output: EffectsChain    │
         │                             │
         │  2. Portfolio Agent         │
         │     reasoning="off"         │
         │     output: PortfolioReport │
         │                             │
         │  3. Hedge Agent             │
         │     reasoning="low"         │
         │     output: HedgeReport     │
         │                             │
         │  4. Verifier Agent          │
         │     reasoning="medium"      │
         │     output: Verdict         │
         └─────────────────────────────┘
```

---

## 3. Pydantic Data Models

All models live in `models.py`. Every LLM output is validated through one of these.

```python
from pydantic import BaseModel, Field, field_validator, model_validator
from typing import Literal
from datetime import datetime

# ── Input ────────────────────────────────────────────────────────────────────

class MacroEvent(BaseModel):
    event_type: Literal["tariff", "oil_price", "rate_decision", "currency",
                        "policy", "geopolitical", "other"]
    description: str = Field(description="Plain English description of the event")
    region: Literal["india", "usa", "china", "global", "middle_east", "europe"]
    magnitude: Literal["low", "medium", "high"] = Field(
        description="Estimated magnitude of the shock"
    )
    direction: Literal["positive", "negative", "mixed"]

class Holding(BaseModel):
    ticker: str = Field(description="NSE/BSE ticker symbol e.g. RELIANCE, TCS")
    sector: str = Field(description="e.g. IT, BFSI, FMCG, Energy, Pharma, Auto")
    weight_pct: float = Field(ge=0, le=100, description="Portfolio weight as percentage")

    @field_validator("ticker")
    @classmethod
    def uppercase_ticker(cls, v: str) -> str:
        return v.upper().strip()

class PortfolioInput(BaseModel):
    holdings: list[Holding]
    total_value_inr: float | None = None

    @model_validator(mode="after")
    def check_weights_sum(self) -> "PortfolioInput":
        total = sum(h.weight_pct for h in self.holdings)
        if abs(total - 100.0) > 1.0:  # 1% tolerance for rounding
            raise ValueError(f"Portfolio weights sum to {total:.1f}%, expected ~100%")
        return self

# ── Effects Chain ─────────────────────────────────────────────────────────────

class SectorImpact(BaseModel):
    sector: str = Field(description="Indian market sector name")
    direction: Literal["positive", "negative", "neutral", "mixed"]
    magnitude: Literal["low", "medium", "high"]
    reasoning: str = Field(description="One-sentence causal explanation")
    confidence: float = Field(ge=0, le=1, description="Confidence in this impact, 0-1")

class OrderEffect(BaseModel):
    order: Literal[1, 2, 3]
    label: str = Field(description="Short descriptive label e.g. 'Import cost rise'")
    mechanism: str = Field(description="The causal mechanism in 1-2 sentences")
    sector_impacts: list[SectorImpact]
    triggers: list[str] = Field(
        description="Which 1st-order effects trigger this (for 2nd/3rd order). Empty for 1st order.",
        default_factory=list
    )

class EffectsChain(BaseModel):
    event: MacroEvent
    first_order: list[OrderEffect] = Field(description="Direct, immediate impacts")
    second_order: list[OrderEffect] = Field(description="Cascading consequences of 1st order")
    third_order: list[OrderEffect] = Field(description="Systemic, long-term compounding effects")
    summary: str = Field(description="2-3 sentence synthesis of the full chain")
    key_uncertainty: str = Field(description="The biggest assumption that could invalidate this chain")

# ── Portfolio Analysis ─────────────────────────────────────────────────────────

class HoldingImpact(BaseModel):
    ticker: str
    sector: str
    weight_pct: float
    impact_direction: Literal["positive", "negative", "neutral", "mixed"]
    impact_magnitude: Literal["low", "medium", "high"]
    primary_channel: str = Field(description="Which effect order/mechanism affects this holding most")
    net_exposure_score: float = Field(
        ge=-1, le=1,
        description="Signed score: -1 = maximum negative, +1 = maximum positive"
    )

class PortfolioReport(BaseModel):
    holdings_impact: list[HoldingImpact]
    portfolio_net_score: float = Field(ge=-1, le=1)
    most_exposed_holding: str = Field(description="Ticker of holding with highest negative exposure")
    most_resilient_holding: str = Field(description="Ticker of holding least affected or positively exposed")
    overall_assessment: str = Field(description="2-3 sentence overall portfolio vulnerability assessment")

# ── Hedge Recommendations ─────────────────────────────────────────────────────

class HedgeRecommendation(BaseModel):
    ticker_or_sector: str = Field(description="NSE ticker or broad sector name")
    type: Literal["defensive_hedge", "positive_beneficiary", "tactical_rotation"]
    conviction: Literal["high", "medium", "low"]
    rationale: str = Field(description="Why this hedges or benefits from the event chain")
    time_horizon: Literal["immediate", "3-6_months", "12+_months"]
    caveat: str = Field(description="Key risk or condition that invalidates this recommendation")

class HedgeReport(BaseModel):
    recommendations: list[HedgeRecommendation]
    primary_hedge_theme: str = Field(description="The overarching hedging theme in one line")
    sectors_to_avoid: list[str]
    sectors_to_overweight: list[str]

# ── Verifier ──────────────────────────────────────────────────────────────────

class ChainFlaw(BaseModel):
    flaw_type: Literal["non_sequitur", "missing_link", "contradiction",
                       "magnitude_mismatch", "missing_india_context"]
    description: str
    location: str = Field(description="Which effect order and label has the flaw")

class Verdict(BaseModel):
    passed: bool
    chain_flaws: list[ChainFlaw] = Field(default_factory=list)
    confidence: float = Field(ge=0, le=1)
    revised_summary: str | None = Field(
        None,
        description="If passed=False, a corrected summary the agent should use instead"
    )

# ── Full Analysis Output ──────────────────────────────────────────────────────

class MacroAnalysis(BaseModel):
    analysis_id: str
    event: MacroEvent
    created_at: datetime
    effects_chain: EffectsChain
    verdict: Verdict
    portfolio_report: PortfolioReport | None = None
    hedge_report: HedgeReport
    news_sources: list[str] = Field(description="URLs fetched during research")
```

---

## 4. MCP Server Design (`macro_mcp_server.py`)

Seven tools. Follows Session 4 design guidelines: type hints on all args, string returns, errors returned as text not raised.

### Tool 1 — `search_macro_news`
```python
@mcp.tool
async def search_macro_news(query: str, region: str = "india") -> str:
    """Search for recent news about a macroeconomic event.
    Returns a summary of the top 5 results with source URLs.
    Use before generating any effects chain."""
```
Implementation: DuckDuckGo Search API (no key needed) or SerpAPI.

### Tool 2 — `get_sector_context`
```python
@mcp.tool
async def get_sector_context(sector: str, event_type: str) -> str:
    """Get sector-specific context for how a sector historically responds
    to a given event type (tariff/oil/rate/policy).
    Returns structured context: sensitivity, key companies, historical precedents."""
```
Implementation: Web search scoped to `site:economictimes.com OR site:moneycontrol.com {sector} {event_type}`.

### Tool 3 — `save_analysis`
```python
@mcp.tool
async def save_analysis(analysis_id: str, event_description: str, analysis_json: str) -> str:
    """Save a completed MacroAnalysis to the local SQLite database.
    Returns: 'Saved analysis {analysis_id}' or error string."""
```

### Tool 4 — `get_past_analysis`
```python
@mcp.tool
async def get_past_analysis(analysis_id: str) -> str:
    """Retrieve a previously saved analysis by ID.
    Returns the full analysis JSON or 'Analysis {analysis_id} not found'."""
```

### Tool 5 — `list_analyses`
```python
@mcp.tool
async def list_analyses() -> str:
    """List all saved analyses with their IDs, event descriptions, and dates.
    Returns a formatted table."""
```

### Tool 6 — `compare_analyses`
```python
@mcp.tool
async def compare_analyses(analysis_id_1: str, analysis_id_2: str) -> str:
    """Compare two saved analyses: which sectors appear in both chains,
    where the effects diverged, and net portfolio score difference.
    Useful for comparing two different macro shocks."""
```

### Tool 7 — `show_effects_ui`
```python
@mcp.tool(app=True)
async def show_effects_ui(analysis_id: str) -> PrefabApp:
    """Render the effects chain for a saved analysis as an interactive UI.
    Shows 1st/2nd/3rd order effects as an expandable tree with
    sector impact color coding (red = negative, green = positive)."""
```

---

## 5. Agent Loop Design (`agent_harness.py`)

The harness runs five sequential phases. Each phase is a separate Gateway V2 call with its own Pydantic output schema.

### Phase 1 — Research (tool calls)
```
Gateway call: reasoning="off", no structured output
Agent searches: search_macro_news(event), get_sector_context(affected sectors)
Returns: raw news context string (injected into Phase 2 prompt)
```

### Phase 2 — Effects Chain Generation (planner agent)
```
Gateway call: reasoning="medium", response_format=EffectsChain.model_json_schema()
System prompt: [cached — effects chain generation instructions + Indian sector taxonomy]
User prompt: event description + news context from Phase 1
Returns: EffectsChain object (Pydantic-validated)
```

Prompting strategy for tree-search decomposition:
```
STEP 1 — BREADTH (1st order):
"List 4-6 direct, immediate impacts of this event on Indian sectors.
For each: name the sector, direction (positive/negative/neutral), magnitude, and the causal mechanism in one sentence."

STEP 2 — DEPTH (2nd order):
"For each 1st order impact above, what are 2-3 cascading consequences?
A 2nd order effect must be triggered by a specific 1st order effect — name which one."

STEP 3 — SYSTEMIC (3rd order):
"What are the 2-3 long-term structural or systemic effects that compound from the 2nd order effects?
These should represent shifts that last 12+ months, not just price movements."
```

### Phase 3 — Verification (verifier agent)
```
Gateway call: reasoning="medium", response_format=Verdict.model_json_schema()
System prompt: [short — chain validation instructions]
User prompt: EffectsChain JSON
Returns: Verdict object

If verdict.passed == False: log flaws, optionally re-run Phase 2 with flaw feedback (max 1 retry)
```

### Phase 4 — Portfolio Overlay (optional, only if PortfolioInput provided)
```
Gateway call: reasoning="off", response_format=PortfolioReport.model_json_schema()
User prompt: EffectsChain JSON + portfolio holdings JSON
Returns: PortfolioReport object
```

### Phase 5 — Hedge Recommendations
```
Gateway call: reasoning="low", response_format=HedgeReport.model_json_schema()
User prompt: EffectsChain JSON + PortfolioReport (if available)
Returns: HedgeReport object
```

---

## 6. Indian Sector Taxonomy (injected into Phase 2 system prompt)

```
IT/Tech     — export revenues in USD; benefits from INR depreciation; hurt by US slowdown
BFSI        — rate-sensitive; affected by RBI decisions, credit offtake, NPAs
FMCG        — input cost sensitive (palm oil, crude); rural demand proxy
Pharma      — export revenues (USD); raw material import cost (China APIs)
Auto        — commodity cost sensitive; fuel-linked demand; EV policy exposure
Metals      — global commodity price takers; China demand proxy; INR import cost
Energy      — oil price directly; refining margins; E&P capex cycles
Infra/Capex — government spending proxy; interest rate sensitive; steel/cement input costs
Real Estate — rate-sensitive; urban employment proxy; steel/cement input costs
Telecom     — regulatory; largely domestic; low macro sensitivity
```

Anchor Indian macro variables to track per event:
- INR/USD rate
- Brent crude price
- RBI repo rate
- FII/DII flows (directional)
- Current account deficit trajectory
- CPI food inflation

---

## 7. Prefab UI Design (`show_effects_ui` tool)

### Layout
```
┌──────────────────────────────────────────────────────┐
│ EVENT: [tariff] India raises electronics tariffs 25% │
│ Region: India | Direction: Negative | Magnitude: High│
├──────────────────────────────────────────────────────┤
│                                                      │
│  ▼ 1st Order Effects                                 │
│    ● Import cost rise       [IT: ▼ High] [Auto: ▼Med]│
│    ● Domestic substitution  [Mfg: ▲ Med]             │
│                                                      │
│  ▼ 2nd Order Effects                                 │
│    ● Consumer electronics price rise → FMCG ▼ Low   │
│    ● PLI scheme acceleration → Infra ▲ Med           │
│                                                      │
│  ▼ 3rd Order Effects                                 │
│    ● Supply chain relocation → Long-term Capex ▲ High│
│                                                      │
├──────────────────────────────────────────────────────┤
│  Portfolio Net Score: -0.32 (Moderate Negative)      │
│  Most Exposed: TCS (-0.8)   Most Resilient: RELIANCE │
├──────────────────────────────────────────────────────┤
│  ▼ Hedge Recommendations                             │
│    ▲ HAL / BHEL   — domestic mfg beneficiary (High)  │
│    ▲ DIXON TECH   — PLI beneficiary (Medium)         │
│    ▼ Avoid: IT exporters in consumer electronics     │
└──────────────────────────────────────────────────────┘
```

### State / Interactivity
- `selected_order` — which effect order is expanded (1/2/3/all)
- `show_portfolio` — toggle portfolio overlay on/off
- Sector impact chips color-coded: red background for negative, green for positive
- Click on a sector chip to see the full reasoning text

---

## 8. File Structure

```
code-projects/macro-research-agent/
├── SPEC.md                     ← this file
├── models.py                   ← all Pydantic models
├── macro_mcp_server.py         ← FastMCP server, 7 tools, SQLite
├── gateway.py                  ← LLM Gateway V2 (port from session 5)
├── agent_harness.py            ← 5-phase orchestration loop
├── prompts.py                  ← all system prompts as string constants
├── db.py                       ← SQLite schema and CRUD helpers
├── .env                        ← API keys (gitignored)
├── .env.example                ← template
├── requirements.txt            ← or pyproject.toml if using uv
└── README.md                   ← run instructions + demo script
```

---

## 9. Database Schema (`db.py`)

```sql
CREATE TABLE analyses (
    analysis_id     TEXT PRIMARY KEY,
    event_type      TEXT NOT NULL,
    event_description TEXT NOT NULL,
    region          TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    analysis_json   TEXT NOT NULL,   -- full MacroAnalysis JSON
    verdict_passed  INTEGER NOT NULL, -- 0 or 1
    portfolio_score REAL             -- nullable
);

CREATE INDEX idx_event_type ON analyses (event_type);
CREATE INDEX idx_created_at ON analyses (created_at);
```

---

## 10. Implementation Phases

### Phase A — Core Models + MCP Server (Session 1 of build)
- [ ] Write `models.py` — all Pydantic models, test validation manually
- [ ] Write `db.py` — SQLite schema + CRUD helpers
- [ ] Write `macro_mcp_server.py` — tools 1–6 (skip Prefab UI for now)
- [ ] Test with `mcp dev macro_mcp_server.py` — verify all tools appear in inspector
- **Milestone**: All tools callable via MCP inspector, returning sensible strings

### Phase B — Gateway + Effects Chain Agent (Session 2 of build)
- [ ] Port or copy `gateway.py` from Session 5 code
- [ ] Write `prompts.py` — planner system prompt with Indian sector taxonomy, verifier prompt
- [ ] Write Phase 1 + Phase 2 of harness (research + effects chain generation)
- [ ] Test with 2-3 hardcoded events, inspect raw `EffectsChain` JSON output
- [ ] Write Phase 3 (verifier) and test retry logic
- **Milestone**: Produces a validated `EffectsChain` JSON for any macro event input

### Phase C — Portfolio + Hedge Layers (Session 3 of build)
- [ ] Write Phase 4 (portfolio overlay) — test with a sample 5-holding portfolio
- [ ] Write Phase 5 (hedge recommendations)
- [ ] Wire all 5 phases into the full `agent_harness.py` loop
- [ ] Test end-to-end: input → research → chain → verify → portfolio → hedges
- **Milestone**: Full `MacroAnalysis` object produced and saved to SQLite

### Phase D — Prefab UI + Polish (Session 4 of build)
- [ ] Implement `show_effects_ui` tool with Prefab
- [ ] Add `compare_analyses` tool
- [ ] Write `README.md` with setup instructions and demo script
- [ ] Record YouTube demo (Session 4 assignment requirement)
- **Milestone**: Submittable assignment

---

## 11. Assignment Checklist

### Session 4 (500–2500 pts)
- [ ] Internet tool: `search_macro_news` + `get_sector_context`
- [ ] CRUD tools: `save_analysis`, `get_past_analysis`, `list_analyses`
- [ ] Prefab UI: `show_effects_ui`
- [ ] YouTube demo of full flow
- [ ] Validated prompt (use Session 5 meta-prompt evaluator on all system prompts)

### Session 5 Assignment 4
- [ ] LLM Gateway V2 (native tool-use, prompt caching, reasoning budget)
- [ ] All outputs are Pydantic-validated (`EffectsChain`, `Verdict`, `PortfolioReport`, `HedgeReport`)
- [ ] Verifier agent with `reasoning="medium"` validating the effects chain
- [ ] Not a summarizer, not a stock analyzer (it's a causal effects chain reasoner)
- [ ] `confidence: float` on every `SectorImpact` and `Verdict`

---

## 12. Key Design Decisions and Rationale

**Why 3 separate LLM calls for effects chain, portfolio, hedges?**  
Each has different reasoning requirements and different output schemas. A single "do everything" call produces inconsistent structure and loses the verifier's ability to validate one step before the next builds on it.

**Why reasoning="medium" for planner but "off" for portfolio overlay?**  
The effects chain generation is the creative/causal reasoning task — it earns the compute. Portfolio overlay is mechanical (map sector impacts onto holdings) — no reasoning needed, structured output is enough.

**Why SQLite instead of JSON files?**  
`compare_analyses` requires querying across analyses efficiently. SQLite also makes the `list_analyses` tool trivial and gives the Prefab UI a stable data layer without file management.

**Why DuckDuckGo search instead of a premium news API?**  
Zero API key friction — the tool works immediately. If you add Alpha Vantage or Newsdata.io later, only the implementation of `search_macro_news` changes; nothing else in the architecture moves.

**Why is `PortfolioInput` optional?**  
The effects chain + hedge recommendations are fully useful without a portfolio. Making portfolio optional means the agent is also usable as a general macro research tool, not just a personal portfolio analyzer. Broader demo appeal for the assignment.
