# StockScope

**Fundamental & Sentiment Stock Analysis Pipeline** — a modular Python tool that produces deep equity research reports from **free, public data sources only**. No paid APIs, no API keys, no OAuth.

![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

---

## Features

| Module | Source | What it does |
|--------|--------|---------------|
| **SEC EDGAR** | [data.sec.gov](https://data.sec.gov) | Fetches 10-K / 10-Q XBRL filings and computes Debt-to-Equity, Current Ratio, Gross Margin, and Free Cash Flow with period-over-period trends |
| **Reddit** | reddit `.json` endpoints | Scrapes post titles & bodies from r/stocks, r/investing, r/wallstreetbets |
| **StockTwits** | stocktwits public API | Fetches symbol stream with user-tagged Bullish/Bearish labels |
| **Sentiment Engine** | VADER + custom scoring | Aggregates all text through VADER, blends with explicit sentiment tags and recency weighting |
| **Report Builder** | Local files | Generates `analysis_report.md` and a copy-paste-ready AI meta-prompt for PDF generation |

---

## Quick Start

```bash
# 1. Clone the repo
git clone https://github.com/<your-user>/stockscope.git
cd stockscope

# 2. Install dependencies
pip install -r requirements.txt

# 3. Configure SEC User-Agent (REQUIRED)
cp .env.example .env
# Edit .env — set SEC_USER_AGENT to "Your Name your-email@example.com"

# 4. Run an analysis
python -m stockscope --ticker AAPL

# With verbose logging and quarterly filings:
python -m stockscope --ticker MSFT --verbose --period-type 10-Q
```

### CLI Options

```
python -m stockscope --ticker TICKER [OPTIONS]

Options:
  --ticker TEXT        Stock ticker symbol, e.g. AAPL (required)
  --verbose            Enable DEBUG-level logging
  --period-type        10-K (annual, default) or 10-Q (quarterly)
  --output-dir PATH    Override default output directory
  --version            Show version and exit
```

---

## Project Layout

```
stockscope/
├── __init__.py              # Package version
├── __main__.py              # Allows `python -m stockscope`
├── main.py                  # CLI entrypoint (argparse + orchestration)
├── config.py                # Environment loading, constants, UA pool
├── http_client.py           # Shared session, rate limiting, retries, UA rotation
├── models.py                # Typed dataclasses for pipeline results
├── edgar/
│   ├── __init__.py
│   ├── cik_lookup.py        # ticker → 10-digit CIK resolution
│   ├── facts.py             # Company facts fetch + XBRL tag parsing
│   └── metrics.py           # Ratio computation + trend analysis
├── sentiment/
│   ├── __init__.py
│   ├── reddit.py            # Reddit public JSON scraper
│   ├── stocktwits.py        # StockTwits public stream scraper
│   └── engine.py            # VADER aggregation + momentum scoring
├── report/
│   ├── __init__.py
│   ├── builder.py           # analysis_report.md generator
│   └── prompt_generator.py  # AI meta-prompt builder
└── tests/
    ├── conftest.py           # Shared fixtures
    ├── test_cik_lookup.py    # CIK lookup tests
    ├── test_facts.py         # XBRL parsing tests
    ├── test_metrics.py       # Ratio math tests
    ├── test_sentiment.py     # VADER aggregation tests
    ├── test_scrapers.py      # Reddit/StockTwits scraper tests
    ├── test_report.py        # Report generation tests
    └── fixtures/
        ├── company_tickers.json
        ├── companyfacts.json
        ├── reddit_search.json
        └── stocktwits_stream.json
```

---

## SEC User-Agent Requirement

> ⚠️ **Legally required by the SEC.** The SEC's Terms of Service mandate a descriptive `User-Agent` header for all automated requests. StockScope **refuses to run the EDGAR pipeline** if `SEC_USER_AGENT` is not set.

Set it in your `.env` file:

```
SEC_USER_AGENT=Your Name your-email@example.com
```

Or as an environment variable:

```bash
export SEC_USER_AGENT="Your Name your-email@example.com"
python -m stockscope --ticker AAPL
```

---

## Sentiment Scoring Formula

The sentiment engine produces a **momentum score** in the range `[-1, 1]` where positive values indicate bullish sentiment.

### Components

| Component | Weight | Description |
|-----------|--------|-------------|
| VADER Mean Compound | **40%** | Mean of VADER compound scores across all text items |
| Bull/Bear Ratio | **30%** | `(bullish / (bullish + bearish + 1))`, rescaled to `[-1, 1]` |
| Recency-Weighted Mean | **30%** | VADER scores weighted by recency (72-hour half-life) |

### Formula

```
momentum = 0.4 × vader_mean
         + 0.3 × (bull_bear_ratio - 0.5) × 2
         + 0.3 × recency_weighted_mean
```

### Recency Weighting

Each item's VADER score is multiplied by a linear decay factor:

```
recency_weight = max(0, 1 - (now - item_time) / 72_hours)
```

Items newer than 72 hours receive full weight; older items decay linearly to zero.

### Low-Signal Flag

If the total sample size (Reddit + StockTwits) is below **5**, the result is flagged as **low signal** and the report warns the reader.

---

## Output Files

Running the pipeline produces two files in the `output/` directory:

1. **`analysis_report.md`** — Structured Markdown report with:
   - Company header (ticker, CIK, timestamp)
   - Fundamentals tables with period-over-period trends
   - Sentiment summary with sample sizes
   - Auto-generated takeaway
   - Sample posts from Reddit and StockTwits

2. **`ai_pdf_prompt.txt`** — A meta-prompt designed to be pasted into ChatGPT, Claude, or Gemini. It instructs the LLM to ingest the analysis report and produce a professionally formatted **Executive Summary PDF** with:
   - Clean section headings for print
   - Preserved data tables
   - Risk factors section
   - 2–4 page US Letter layout

---

## Graceful Degradation

StockScope is designed to never crash the entire run on a single source failure:

| Failure | Behavior |
|---------|----------|
| SEC User-Agent not set | Skips fundamentals, runs sentiment only |
| EDGAR request fails | Skips fundamentals, runs sentiment only |
| Reddit blocks/throttles | Skips Reddit, uses StockTwits data |
| StockTwits blocks/fails | Skips StockTwits, uses Reddit data |
| Both sources fail | Produces report with "unavailable" sections |

---

## Rate-Limiting Strategy

All outbound HTTP goes through a centralized `http_client.py` module:

- **Single `requests.Session`** with connection pooling
- **Per-host delay**: 0.5s base + up to 0.5s random jitter (configurable)
- **Rotating User-Agent pool**: 4 realistic browser headers
- **SEC-specific UA**: Compliant `User-Agent` string for SEC hosts
- **Exponential backoff**: via `tenacity` on 429/5xx (up to 5 retries)
- **Retry-After honored**: reads `Retry-After` header from 429 responses

---

## Development

### Running Tests

```bash
# All tests (no live network — uses JSON fixtures)
python -m pytest tests/ -v

# Specific test module
python -m pytest tests/test_metrics.py -v

# With coverage
pip install pytest-cov
python -m pytest tests/ -v --cov=stockscope
```

### Code Style

```bash
pip install flake8
flake8 stockscope/ tests/ --max-line-length=120
```

---

## License

MIT License. See [LICENSE](LICENSE) for details.

---

## Disclaimer

> **This tool is for educational and research purposes only.** It is not financial advice. Always do your own research and consult a qualified financial advisor before making investment decisions. The SEC data is subject to the SEC's Terms of Use.
