"""
CLI entrypoint for StockScope.

Designed to be invoked as::

    python -m stockscope --ticker AAPL [--verbose] [--period-type 10-K|10-Q]

Orchestration flow:
    1. Resolve ticker → CIK via SEC mapping.
    2. Fetch & compute fundamental metrics (gracefully skip on failure).
    3. Scrape sentiment from Reddit + StockTwits (gracefully skip on failure).
    4. Aggregate sentiment with VADER + recency weighting.
    5. Compile analysis_report.md and ai_pdf_prompt.txt.
"""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from rich.console import Console
from rich.panel import Panel
from rich.progress import Progress, SpinnerColumn, TextColumn

from stockscope import __version__
from stockscope.config import SEC_USER_AGENT, ensure_output_dir, setup_logging
from stockscope.edgar.cik_lookup import resolve_ticker
from stockscope.edgar.facts import extract_fundamental_raw
from stockscope.edgar.metrics import compute_fundamentals
from stockscope.models import AnalysisReport, Fundamentals, SentimentResult
from stockscope.report.builder import build_markdown_report
from stockscope.report.prompt_generator import generate_meta_prompt
from stockscope.sentiment.engine import aggregate_sentiment
from stockscope.sentiment.reddit import scrape_reddit
from stockscope.sentiment.stocktwits import scrape_stocktwits

console = Console()
logger = logging.getLogger("stockscope.main")


def _parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="stockscope",
        description="Fundamental & sentiment stock analysis using free, public data sources.",
    )
    parser.add_argument(
        "--ticker",
        required=True,
        type=str.upper,
        help="Stock ticker symbol (e.g. AAPL, MSFT, GOOG).",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        default=False,
        help="Enable DEBUG-level logging.",
    )
    parser.add_argument(
        "--period-type",
        choices=["10-K", "10-Q"],
        default="10-K",
        help="SEC filing period type (default: 10-K annual).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Override the default output directory.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    return parser.parse_args(argv)


def run(args: argparse.Namespace) -> None:
    """Execute the full analysis pipeline for the given ticker."""
    ticker: str = args.ticker.strip().upper()
    verbose: bool = args.verbose
    period_type: str = args.period_type
    output_dir: Optional[Path] = args.output_dir

    # ---- Logging ----
    setup_logging(verbose=verbose)

    # ---- Output directory ----
    out = output_dir or ensure_output_dir()
    out.mkdir(parents=True, exist_ok=True)

    # ---- Banner ----
    console.print(
        Panel(
            f"[bold blue]StockScope v{__version__}[/bold blue]\n"
            f"Ticker: [bold]{ticker}[/bold]  |  Period: {period_type}",
            title="Stock Analysis Pipeline",
        )
    )

    # ---- 1. CIK Resolution ----
    console.print("[bold cyan]Step 1:[/] Resolving ticker → SEC CIK …")
    try:
        ticker, cik, company_name = resolve_ticker(ticker)
        console.print(f"   ✓ {ticker} → CIK {cik} ({company_name})")
    except ValueError as exc:
        console.print(f"[bold red]✗[/bold red] {exc}")
        sys.exit(1)

    # ---- 2. SEC EDGAR Fundamentals ----
    fundamentals: Optional[Fundamentals] = None
    if not SEC_USER_AGENT:
        console.print(
            "[bold yellow]⚠ SEC_USER_AGENT not set — skipping EDGAR pipeline.[/bold yellow]"
        )
        console.print(
            "   Set it in .env or as an environment variable to enable fundamentals."
        )
    else:
        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            console=console,
        ) as progress:
            progress.add_task("Fetching SEC EDGAR fundamentals …", total=None)
            try:
                raw = extract_fundamental_raw(cik, period_type=period_type)
                fundamentals = compute_fundamentals(ticker, cik, company_name, raw, period_type)
                console.print("   ✓ Fundamentals computed successfully.")
            except Exception:
                console.print(
                    "[bold yellow]⚠ EDGAR fetch/compute failed — continuing without fundamentals.[/bold yellow]"
                )
                logger.warning("EDGAR pipeline failed", exc_info=True)

    # ---- 3. Sentiment Scraping ----
    sentiment: Optional[SentimentResult] = None
    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        console=console,
    ) as progress:
        task = progress.add_task("Scraping sentiment data …", total=None)

        reddit_posts = scrape_reddit(ticker)
        progress.update(task, description="Reddit done, fetching StockTwits …")

        stocktwits_msgs = scrape_stocktwits(ticker)
        progress.update(task, description="Sentiment data collected.")

    if reddit_posts or stocktwits_msgs:
        console.print(
            f"   ✓ Reddit: {len(reddit_posts)} posts | StockTwits: {len(stocktwits_msgs)} messages"
        )
        sentiment = aggregate_sentiment(ticker, reddit_posts, stocktwits_msgs)
    else:
        console.print(
            "[bold yellow]⚠ No sentiment data collected from either source.[/bold yellow]"
        )

    # ---- 4. Build Report ----
    console.print("[bold cyan]Step 4:[/] Building analysis report …")
    timestamp = datetime.now(timezone.utc).isoformat()
    report = AnalysisReport(
        ticker=ticker,
        cik=cik,
        company_name=company_name,
        timestamp=timestamp,
        fundamentals=fundamentals,
        sentiment=sentiment,
    )
    md_content = build_markdown_report(report)

    report_path = out / "analysis_report.md"
    report_path.write_text(md_content, encoding="utf-8")
    console.print(f"   ✓ Report written to {report_path}")

    # ---- 5. Meta-Prompt ----
    console.print("[bold cyan]Step 5:[/] Generating AI meta-prompt …")
    prompt_path = generate_meta_prompt(md_content, output_dir=out)
    console.print(f"   ✓ Meta-prompt written to {prompt_path}")

    # ---- Done ----
    console.print(
        Panel(
            f"[bold green]Analysis complete![/bold green]\n\n"
            f"📄 {report_path}\n"
            f"🤖 {prompt_path}",
            title="Results",
        )
    )


def main(argv: Optional[list[str]] = None) -> None:
    """CLI entrypoint — parse args and run the pipeline."""
    args = _parse_args(argv)
    try:
        run(args)
    except KeyboardInterrupt:
        console.print("\n[dim]Interrupted by user.[/dim]")
        sys.exit(130)


if __name__ == "__main__":
    main()
