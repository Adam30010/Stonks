"""
Typed dataclass models that flow through the entire pipeline.

Design decision: every module returns / accepts *structured* objects rather
than loose dicts.  This makes IDE autocomplete work, catches typos at
definition time, and keeps the data contract explicit.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Optional


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class TrendDirection(str, Enum):
    UP = "up"
    DOWN = "down"
    FLAT = "flat"


class PeriodType(str, Enum):
    ANNUAL = "annual"
    QUARTERLY = "quarterly"


class SentimentLabel(str, Enum):
    BULLISH = "Bullish"
    BEARISH = "Bearish"
    NEUTRAL = "Neutral"


# ---------------------------------------------------------------------------
# Fundamental-analysis models
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class PeriodMetric:
    """A single ratio or absolute value for one reporting period."""

    period_end: str  # YYYY-MM-DD
    period_type: PeriodType
    value: float
    delta: Optional[float] = None  # change vs prior period (None if first)
    trend: Optional[TrendDirection] = None


@dataclass(frozen=True)
class Fundamentals:
    """Aggregated fundamental-analysis results for a ticker."""

    ticker: str
    cik: str
    company_name: str

    debt_to_equity: list[PeriodMetric] = field(default_factory=list)
    current_ratio: list[PeriodMetric] = field(default_factory=list)
    gross_margin: list[PeriodMetric] = field(default_factory=list)
    free_cash_flow: list[PeriodMetric] = field(default_factory=list)

    # Raw XBRL values are kept so the report can show them if desired.
    revenues: list[PeriodMetric] = field(default_factory=list)
    net_income: list[PeriodMetric] = field(default_factory=list)
    total_assets: list[PeriodMetric] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Sentiment models
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class RedditPost:
    """Parsed item from a Reddit search result."""

    subreddit: str
    title: str
    body: str
    created_utc: float  # epoch
    score: int
    num_comments: int


@dataclass(frozen=True)
class StocktwitsMessage:
    """Parsed message from the StockTwits symbol stream."""

    body: str
    created_at: str  # ISO-8601
    sentiment: Optional[SentimentLabel] = None
    username: str = ""


@dataclass(frozen=True)
class SentimentResult:
    """Aggregated sentiment analysis for a ticker."""

    ticker: str
    vader_mean_compound: float
    vader_sample_size: int
    bullish_count: int
    bearish_count: int
    bullish_bearish_ratio: float
    recency_weighted_score: float  # combined momentum score
    reddit_sample_size: int = 0
    stocktwits_sample_size: int = 0
    reddit_posts: list[RedditPost] = field(default_factory=list)
    stocktwits_messages: list[StocktwitsMessage] = field(default_factory=list)
    low_signal: bool = False  # True when sample is too small


# ---------------------------------------------------------------------------
# Full analysis report
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class AnalysisReport:
    """Top-level container handed to the report builder."""

    ticker: str
    cik: str
    company_name: str
    timestamp: str  # ISO-8601
    fundamentals: Optional[Fundamentals]
    sentiment: Optional[SentimentResult]
