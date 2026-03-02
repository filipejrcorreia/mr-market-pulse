"""
Module: selector.py
Purpose: Split pre-screened candidates into two queues for the EDGAR / Gemini pipeline.

Two-queue model
───────────────
new_queue   — tickers NOT yet in the DB (stored_accession is None).
              These always proceed to EDGAR because any 10-K they have is new to us.

known_queue — tickers already in the DB.
              They only go to EDGAR / Gemini when EDGAR confirms a *new* accession
              number has appeared since the last run.

Both queues are sorted by Graham score (desc) then preliminary MoS (desc).

Usage (in main.py)
──────────────────
  new_q, known_q = split_candidates(candidates, known_tickers)
  # Phase 3a: send new_q[:AI_LIMIT] to EDGAR — all will confirm (first time)
  # Phase 3b: if slots remain, iterate known_q checking for new filings
"""

from __future__ import annotations
import logging

logger = logging.getLogger(__name__)


def _sort_key(c: dict) -> tuple:
    """Sort key: higher score first, then higher MoS first."""
    return (-c["score"], -c.get("prelim_mos", 0.0))


def split_candidates(
    candidates:    list[dict],
    known_tickers: set[str],
) -> tuple[list[dict], list[dict]]:
    """
    Split pre-screened candidates into (new_queue, known_queue).

    Args:
        candidates:    list of dicts from yfinance_prescreen()
                       Required keys: ticker, score, prelim_mos
        known_tickers: set of ticker strings already present in the DB

    Returns:
        (new_queue, known_queue) — both sorted by score desc then prelim_mos desc.
        new_queue  : tickers NOT in known_tickers
        known_queue: tickers IN known_tickers
    """
    new_q:   list[dict] = []
    known_q: list[dict] = []

    for c in candidates:
        if c["ticker"] in known_tickers:
            known_q.append(c)
        else:
            new_q.append(c)

    new_q.sort(key=_sort_key)
    known_q.sort(key=_sort_key)

    logger.debug(
        "split_candidates: %d new, %d known (from %d total)",
        len(new_q), len(known_q), len(candidates),
    )
    return new_q, known_q
