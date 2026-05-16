"""
Pydantic data models for the Macro Research Agent.

Every LLM input and output is validated through one of these models.
This file is the contract that all other modules depend on.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator


# ── Input Models ──────────────────────────────────────────────────────────────

class MacroEvent(BaseModel):
    event_type: Literal["tariff", "oil_price", "rate_decision", "currency",
                        "policy", "geopolitical", "other"]
    description: str = Field(description="Plain English description of the event")
    region: Literal["india", "usa", "china", "global", "middle_east", "europe"] = "india"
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

    @field_validator("sector")
    @classmethod
    def normalize_sector(cls, v: str) -> str:
        return v.strip().title()


class PortfolioInput(BaseModel):
    holdings: list[Holding]
    total_value_inr: float | None = None

    @model_validator(mode="after")
    def check_weights_sum(self) -> "PortfolioInput":
        total = sum(h.weight_pct for h in self.holdings)
        if abs(total - 100.0) > 2.0:  # 2% tolerance for rounding
            raise ValueError(f"Portfolio weights sum to {total:.1f}%, expected ~100%")
        return self


# ── Effects Chain Models ───────────────────────────────────────────────────────

class SectorImpact(BaseModel):
    sector: str = Field(description="Indian market sector name")
    direction: Literal["positive", "negative", "neutral", "mixed"]
    magnitude: Literal["low", "medium", "high"]
    reasoning: str = Field(description="One-sentence causal explanation")
    confidence: float = Field(ge=0.0, le=1.0, description="Confidence 0-1")


class OrderEffect(BaseModel):
    order: Literal[1, 2, 3]
    label: str = Field(description="Short label e.g. 'Import cost rise'")
    mechanism: str = Field(description="Causal mechanism in 1-2 sentences")
    sector_impacts: list[SectorImpact]
    triggers: list[str] = Field(
        description="Which 1st-order effect labels trigger this (empty for 1st order)",
        default_factory=list,
    )


class EffectsChain(BaseModel):
    event: MacroEvent
    first_order: list[OrderEffect] = Field(description="Direct, immediate impacts")
    second_order: list[OrderEffect] = Field(description="Cascading consequences")
    third_order: list[OrderEffect] = Field(description="Systemic, long-term effects")
    summary: str = Field(description="2-3 sentence synthesis of the full chain")
    key_uncertainty: str = Field(description="Biggest assumption that could invalidate this chain")

    @model_validator(mode="after")
    def check_order_labels(self) -> "EffectsChain":
        for e in self.first_order:
            if e.order != 1:
                raise ValueError(f"first_order effect '{e.label}' has order={e.order}, expected 1")
        for e in self.second_order:
            if e.order != 2:
                raise ValueError(f"second_order effect '{e.label}' has order={e.order}, expected 2")
        for e in self.third_order:
            if e.order != 3:
                raise ValueError(f"third_order effect '{e.label}' has order={e.order}, expected 3")
        return self


# ── Portfolio Analysis Models ──────────────────────────────────────────────────

class HoldingImpact(BaseModel):
    ticker: str
    sector: str
    weight_pct: float
    impact_direction: Literal["positive", "negative", "neutral", "mixed"]
    impact_magnitude: Literal["low", "medium", "high"]
    primary_channel: str = Field(description="Which effect order/mechanism affects this holding most")
    net_exposure_score: float = Field(
        ge=-1.0, le=1.0,
        description="Signed score: -1=maximum negative, +1=maximum positive",
    )


class PortfolioReport(BaseModel):
    holdings_impact: list[HoldingImpact]
    portfolio_net_score: float = Field(ge=-1.0, le=1.0)
    most_exposed_holding: str = Field(description="Ticker with highest negative exposure")
    most_resilient_holding: str = Field(description="Ticker least affected or positively exposed")
    overall_assessment: str = Field(description="2-3 sentence portfolio vulnerability assessment")


# ── Hedge Recommendation Models ────────────────────────────────────────────────

class HedgeRecommendation(BaseModel):
    ticker_or_sector: str = Field(description="NSE ticker or broad sector name")
    type: Literal["defensive_hedge", "positive_beneficiary", "tactical_rotation"]
    conviction: Literal["high", "medium", "low"]
    rationale: str = Field(description="Why this hedges or benefits from the event chain")
    time_horizon: Literal["immediate", "3-6_months", "12+_months"]
    caveat: str = Field(description="Key risk or condition that invalidates this recommendation")


class HedgeReport(BaseModel):
    recommendations: list[HedgeRecommendation]
    primary_hedge_theme: str = Field(description="Overarching hedging theme in one line")
    sectors_to_avoid: list[str]
    sectors_to_overweight: list[str]


# ── Verifier Models ────────────────────────────────────────────────────────────

class ChainFlaw(BaseModel):
    flaw_type: Literal[
        "non_sequitur", "missing_link", "contradiction",
        "magnitude_mismatch", "missing_india_context",
    ]
    description: str
    location: str = Field(description="Which effect order and label has the flaw")


class Verdict(BaseModel):
    passed: bool
    chain_flaws: list[ChainFlaw] = Field(default_factory=list)
    confidence: float = Field(ge=0.0, le=1.0)
    revised_summary: str | None = Field(
        None,
        description="If passed=False, a corrected summary the agent should use",
    )


# ── Top-Level Output ───────────────────────────────────────────────────────────

class MacroAnalysis(BaseModel):
    analysis_id: str
    event: MacroEvent
    created_at: datetime
    effects_chain: EffectsChain
    verdict: Verdict
    portfolio_report: PortfolioReport | None = None
    hedge_report: HedgeReport
    news_sources: list[str] = Field(
        default_factory=list,
        description="URLs or search queries used during research",
    )
