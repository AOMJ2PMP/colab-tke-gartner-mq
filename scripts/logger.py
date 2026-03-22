#!/usr/bin/env python3
"""
logger.py — Shared logging module for all MQ scripts.

Provides:
- setup_logger(name) → dual handler logger (console INFO+, file DEBUG+)
- ApiCallTimer context manager → logs Perplexity call duration, query summary, response length
"""

import logging
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

# Log directory lives at project root / logs
LOG_DIR = Path(__file__).resolve().parent.parent / "logs"


def setup_logger(name: str) -> logging.Logger:
    """Create a logger with console (INFO+) and file (DEBUG+) handlers.

    Log file: logs/{name}_{YYYY-MM-DD}.log
    """
    LOG_DIR.mkdir(exist_ok=True)

    logger = logging.getLogger(name)
    # Avoid duplicate handlers on repeated calls
    if logger.handlers:
        return logger
    logger.setLevel(logging.DEBUG)

    fmt = logging.Formatter(
        "%(asctime)s | %(name)s | %(levelname)-7s | %(message)s",
        datefmt="%H:%M:%S",
    )

    # Console handler — INFO and above
    ch = logging.StreamHandler()
    ch.setLevel(logging.INFO)
    ch.setFormatter(fmt)
    logger.addHandler(ch)

    # File handler — DEBUG and above
    date_str = datetime.now().strftime("%Y-%m-%d")
    fh = logging.FileHandler(LOG_DIR / f"{name}_{date_str}.log", encoding="utf-8")
    fh.setLevel(logging.DEBUG)
    fh.setFormatter(fmt)
    logger.addHandler(fh)

    return logger


@contextmanager
def ApiCallTimer(logger: logging.Logger, label: str = "Perplexity"):
    """Context manager that logs API call duration and can attach response metadata.

    Usage:
        with ApiCallTimer(log, "verify keywords") as t:
            result = call_perplexity(query)
            t["response_len"] = len(result)
    """
    meta: dict = {}
    start = time.perf_counter()
    logger.debug(f"[{label}] API call started")
    try:
        yield meta
    finally:
        elapsed = time.perf_counter() - start
        parts = [f"[{label}] {elapsed:.1f}s"]
        if "response_len" in meta:
            parts.append(f"{meta['response_len']} chars")
        if "query_summary" in meta:
            parts.append(f"query={meta['query_summary'][:80]}")
        logger.info(" | ".join(parts))
