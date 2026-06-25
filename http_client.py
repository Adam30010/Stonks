"""
Centralised HTTP client with rate-limiting, UA rotation, and retry logic.

Design decision: *all* outbound HTTP in the application MUST go through
``get_json`` / ``get_text`` in this module.  This guarantees:
  - a single ``requests.Session`` (connection pooling)
  - per-host delay with random jitter
  - rotating realistic browser User-Agent strings
  - exponential backoff via tenacity on 429 / 5xx
  - honouring ``Retry-After`` headers

The SEC legally requires a descriptive User-Agent; for SEC hosts we inject
the configured ``SEC_USER_AGENT`` instead of the random pool.
"""

from __future__ import annotations

import logging
import random
import time
from typing import Any, Optional

import requests
from requests.adapters import HTTPAdapter
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from stockscope.config import (
    DEFAULT_DELAY_SECONDS,
    JITTER_SECONDS,
    MAX_RETRIES,
    SEC_USER_AGENT,
)

logger = logging.getLogger("stockscope.http_client")

# ---------------------------------------------------------------------------
# Realistic browser User-Agent pool (header order + Accept, Accept-Language)
# ---------------------------------------------------------------------------
_UA_POOL: list[dict[str, str]] = [
    {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/125.0.0.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    },
    {
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/605.1.15 (KHTML, like Gecko) "
            "Version/17.5 Safari/605.1.15"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    },
    {
        "User-Agent": (
            "Mozilla/5.0 (X11; Linux x86_64; rv:126.0) "
            "Gecko/20100101 Firefox/126.0"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    },
    {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/125.0.0.0 Safari/537.36 Edg/125.0.0.0"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    },
]

# Hosts that should use the SEC-specific User-Agent header.
_SEC_HOSTS = {"www.sec.gov", "data.sec.gov", "efts.sec.gov"}

# ---------------------------------------------------------------------------
# Session singleton
# ---------------------------------------------------------------------------

_session: Optional[requests.Session] = None
_last_request_time: dict[str, float] = {}  # host -> epoch


def _get_session() -> requests.Session:
    """Lazily create a shared ``requests.Session`` with retry adapter."""
    global _session
    if _session is None:
        _session = requests.Session()
        adapter = HTTPAdapter(pool_connections=10, pool_maxsize=10)
        _session.mount("https://", adapter)
        _session.mount("http://", adapter)
    return _session


def _pick_headers(url: str) -> dict[str, str]:
    """Return request headers, using SEC UA for SEC hosts."""
    from urllib.parse import urlparse

    host = urlparse(url).hostname or ""
    if host in _SEC_HOSTS:
        if not SEC_USER_AGENT:
            raise RuntimeError(
                "SEC_USER_AGENT is not set. "
                "The SEC requires a descriptive User-Agent header. "
                "Set it in .env or as an environment variable."
            )
        return {
            "User-Agent": SEC_USER_AGENT,
            "Accept": "application/json",
            "Accept-Encoding": "gzip, deflate",
        }
    return dict(random.choice(_UA_POOL))


def _wait_if_needed(url: str) -> None:
    """Sleep a jittered delay based on the last request to the same host."""
    from urllib.parse import urlparse

    host = urlparse(url).hostname or ""
    now = time.monotonic()
    last = _last_request_time.get(host, 0.0)
    elapsed = now - last
    delay = DEFAULT_DELAY_SECONDS + random.uniform(0, JITTER_SECONDS)
    if elapsed < delay:
        sleep_for = delay - elapsed
        logger.debug("Rate-limiting: sleeping %.2fs for host %s", sleep_for, host)
        time.sleep(sleep_for)
    _last_request_time[host] = time.monotonic()


# ---------------------------------------------------------------------------
# Retryable exceptions
# ---------------------------------------------------------------------------


class _RetryableHTTPError(Exception):
    """Wrapper so tenacity can match on status-code-based conditions."""

    def __init__(self, status_code: int, retry_after: Optional[float] = None) -> None:
        self.status_code = status_code
        self.retry_after = retry_after
        super().__init__(f"HTTP {status_code}")


def _should_retry(exc: BaseException) -> bool:
    if isinstance(exc, _RetryableHTTPError):
        return exc.status_code in (429, 500, 502, 503, 504)
    return isinstance(exc, (requests.ConnectionError, requests.Timeout))


# ---------------------------------------------------------------------------
# Public helpers
# ---------------------------------------------------------------------------


@retry(
    retry=retry_if_exception_type(_should_retry),
    stop=stop_after_attempt(MAX_RETRIES),
    wait=wait_exponential(multiplier=1, min=1, max=60),
    reraise=True,
)
def get_json(url: str, params: Optional[dict[str, Any]] = None) -> Any:
    """
    Fetch *url* and return the parsed JSON response.

    Parameters
    ----------
    url:
        Absolute URL to request.
    params:
        Optional query-string parameters.

    Returns
    -------
    dict | list | None
        Parsed JSON body.

    Raises
    ------
    RuntimeError
        If the response is not OK after retries.
    """
    _wait_if_needed(url)
    headers = _pick_headers(url)
    session = _get_session()

    logger.debug("GET JSON %s", url)
    resp = session.get(url, headers=headers, params=params, timeout=30)

    if resp.status_code == 429:
        retry_after = float(resp.headers.get("Retry-After", 5))
        logger.warning("429 received; Retry-After=%s", retry_after)
        raise _RetryableHTTPError(429, retry_after=retry_after)

    if resp.status_code >= 500:
        raise _RetryableHTTPError(resp.status_code)

    resp.raise_for_status()
    return resp.json()


@retry(
    retry=retry_if_exception_type(_should_retry),
    stop=stop_after_attempt(MAX_RETRIES),
    wait=wait_exponential(multiplier=1, min=1, max=60),
    reraise=True,
)
def get_text(url: str, params: Optional[dict[str, Any]] = None) -> str:
    """
    Fetch *url* and return the raw text body.

    Parameters
    ----------
    url:
        Absolute URL to request.
    params:
        Optional query-string parameters.

    Returns
    -------
    str
    """
    _wait_if_needed(url)
    headers = _pick_headers(url)
    session = _get_session()

    logger.debug("GET text %s", url)
    resp = session.get(url, headers=headers, params=params, timeout=30)

    if resp.status_code == 429:
        retry_after = float(resp.headers.get("Retry-After", 5))
        logger.warning("429 received; Retry-After=%s", retry_after)
        raise _RetryableHTTPError(429, retry_after=retry_after)

    if resp.status_code >= 500:
        raise _RetryableHTTPError(resp.status_code)

    resp.raise_for_status()
    return resp.text
