"""
Configuration constants and environment-variable loading.

Design decision: All tuneables live here so every module imports a single
source of truth.  We use python-dotenv so developers can keep secrets in
a .env file that never enters version control.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Final

from dotenv import load_dotenv

# ---------------------------------------------------------------------------
# Load .env (if present) into os.environ *before* reading any values.
# ---------------------------------------------------------------------------
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(_PROJECT_ROOT / ".env")

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
LOG_LEVEL: str = os.getenv("LOG_LEVEL", "WARNING").upper()

# ---------------------------------------------------------------------------
# SEC EDGAR – legally required identification string.
# The SEC ToS mandates a descriptive User-Agent; we refuse to run without it.
# ---------------------------------------------------------------------------
SEC_USER_AGENT: str = os.getenv("SEC_USER_AGENT", "")

# ---------------------------------------------------------------------------
# Base URLs
# ---------------------------------------------------------------------------
EDGAR_COMPANY_TICKERS_URL: Final[str] = (
    "https://www.sec.gov/files/company_tickers.json"
)
EDGAR_COMPANY_FACTS_URL: Final[str] = (
    "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
)

REDDIT_SEARCH_URL: Final[str] = (
    "https://www.reddit.com/r/{subreddit}/search.json"
    "?q={ticker}&restrict_sr=1&sort=new&limit=100"
)
STOCKTWITS_STREAM_URL: Final[str] = (
    "https://api.stocktwits.com/api/2/streams/symbol/{ticker}.json"
)

# ---------------------------------------------------------------------------
# HTTP / rate-limit defaults
# ---------------------------------------------------------------------------
DEFAULT_DELAY_SECONDS: float = 0.5
JITTER_SECONDS: float = 0.5  # random jitter added to base delay
MAX_RETRIES: int = 5  # exponential backoff attempts via tenacity

# ---------------------------------------------------------------------------
# Reddit / StockTwits subreddits to scan
# ---------------------------------------------------------------------------
REDDIT_SUBREDDITS: list[str] = [
    "stocks",
    "investing",
    "wallstreetbets",
]

# ---------------------------------------------------------------------------
# Paths (relative to project root)
# ---------------------------------------------------------------------------
OUTPUT_DIR: Path = _PROJECT_ROOT / "output"

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def ensure_output_dir() -> Path:
    """Create the output directory if it does not already exist."""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    return OUTPUT_DIR


def setup_logging(verbose: bool = False) -> logging.Logger:
    """
    Return the package-level logger configured per CLI ``--verbose``.

    Parameters
    ----------
    verbose:
        When *True* set level to DEBUG; otherwise use ``LOG_LEVEL`` env-var
        (default WARNING).
    """
    logger = logging.getLogger("stockscope")
    level = logging.DEBUG if verbose else getattr(logging, LOG_LEVEL, logging.WARNING)
    logger.setLevel(level)

    handler = logging.StreamHandler()
    fmt = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
    handler.setFormatter(logging.Formatter(fmt))
    logger.addHandler(handler)
    return logger
