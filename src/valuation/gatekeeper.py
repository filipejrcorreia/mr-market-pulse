"""
Module: gatekeeper.py
Purpose: Math-only filtering using a refined Benjamin Graham scoring system.

Each of the five Graham criteria awards a PROPORTIONAL float score in the range
[-2.0 … +2.0], like a teacher grading each question on its own rubric:

  Criterion                       │ Max  │ Penalty for very bad values
  ────────────────────────────────┼──────┼─────────────────────────────
  1. Valuation    (P/E or P/B)    │ +2.0 │ down to -2.0
  2. FCF / Debt   (debt coverage) │ +2.0 │ down to -2.0
  3. P / CF       (cash-flow px)  │ +2.0 │ down to -2.0
  4. Shareholder yield            │ +2.0 │ down to -1.0
  5. Net Debt / EBITDA            │ +2.0 │ down to -2.0

Total range: -10 … +10  |  pass threshold: >= 8.0

Only tickers scoring >= 8.0 advance to the AI deep-dive phase.

Banks and Insurance companies use P/B < 1.5 for criterion 1 because
their balance sheets are fundamentally different from industrial companies.
AAA bond yield is proxied by the 30-year US Treasury (^TYX), fetched once per run.
"""

import logging
import yfinance as yf
from typing import Any

logger = logging.getLogger(__name__)

# Sectors treated as financials (P/B replaces P/E for criterion 1)
_FINANCIAL_SECTORS = {"Financial Services", "Financial", "Insurance"}
_FINANCIAL_INDUSTRIES = {"Banks—Regional", "Banks—Diversified", "Insurance—Life",
                         "Insurance—Property & Casualty", "Insurance—Diversified",
                         "Asset Management", "Mortgage Finance"}

GRAHAM_PASS_SCORE = 8.0   # minimum score to advance
GRAHAM_MAX_SCORE  = 10.0  # 5 criteria × 2 pts


def fetch_aaa_bond_yield() -> float:
    """
    Fetch the current 30-year US Treasury yield (^TYX) as a proxy for AAA corporate bond yield.
    Returns yield as a percentage (e.g. 4.5 for 4.5%).
    Falls back to 5.0% if the fetch fails.
    """
    try:
        tyx  = yf.Ticker("^TYX")
        hist = tyx.history(period="5d")
        if not hist.empty:
            yield_pct = float(hist["Close"].iloc[-1])
            logger.info(f"AAA/Treasury yield fetched: {yield_pct:.2f}%")
            return yield_pct
    except Exception as e:
        logger.warning(f"Could not fetch ^TYX yield: {e}. Defaulting to 5.0%.")
    return 5.0


def _is_financial(yf_info: dict[str, Any]) -> bool:
    sector   = yf_info.get("sector", "")
    industry = yf_info.get("industry", "")
    return sector in _FINANCIAL_SECTORS or industry in _FINANCIAL_INDUSTRIES


def _grade(value: float, bands: list[tuple[float, float]]) -> float:
    """
    Generic grader.  `bands` is an ordered list of (threshold, points) pairs,
    checked from best to worst.  Returns the points for the first band whose
    threshold the value satisfies (value < threshold for descending metrics like
    P/E, or value > threshold for ascending metrics like yield).
    The caller controls the direction by ordering and signing the thresholds.
    """
    # bands are already in the order the caller wants; just iterate.
    for threshold, pts in bands:
        if value < threshold:
            return pts
    return bands[-1][1]


def calculate_graham_score(yf_info: dict[str, Any], aaa_yield_pct: float) -> tuple[float, dict]:
    """
    Score a ticker -10 to +10 across five Benjamin Graham criteria.
    Each criterion contributes -2.0 … +2.0 proportionally.

    Args:
        yf_info:        yfinance Ticker.info dictionary.
        aaa_yield_pct:  AAA/30-yr Treasury yield as a percentage (e.g. 4.5).

    Returns:
        (score, details) where score is a float in [-10, 10] and details
        is a human-readable per-criterion breakdown.
    """
    score: float = 0.0
    details: dict = {}

    price       = yf_info.get("currentPrice") or yf_info.get("previousClose") or 0.0
    total_debt  = yf_info.get("totalDebt") or 0.0
    total_cash  = yf_info.get("totalCash") or yf_info.get("cashAndCashEquivalents") or 0.0
    aaa_yield   = max(aaa_yield_pct / 100.0, 0.001)  # guard against zero

    # ── Criterion 1: Valuation (−2 … +2) ──────────────────────────────────────
    if _is_financial(yf_info):
        pb = yf_info.get("priceToBook")
        if pb is not None and pb > 0:
            # Bands: (upper_bound, pts)  — ascending P/B = worsening value
            c1 = _grade(pb, [(0.75, 2.0), (1.0, 1.5), (1.5, 1.0), (2.0, 0.0), (3.0, -1.0)])
            if pb >= 3.0:
                c1 = -2.0
            details["valuation"] = f"P/B={pb:.2f} → {c1:+.1f} pts (financial)"
        else:
            c1 = 0.0
            details["valuation"] = "P/B=N/A → 0.0 pts"
    else:
        pe        = yf_info.get("trailingPE") or yf_info.get("forwardPE")
        threshold = (1.0 / aaa_yield) * 0.75   # Graham's earnings yield benchmark
        if pe is not None and pe > 0:
            # Bands check: cheaper P/E = better score
            t = threshold
            if   pe < t * 0.50: c1 = 2.0
            elif pe < t * 0.75: c1 = 1.5
            elif pe < t:        c1 = 1.0
            elif pe < t * 1.50: c1 = 0.0
            elif pe < t * 2.00: c1 = -1.0
            else:               c1 = -2.0
            details["valuation"] = f"P/E={pe:.1f} (threshold {t:.1f}) → {c1:+.1f} pts"
        else:
            c1 = 0.0
            details["valuation"] = "P/E=N/A → 0.0 pts"
    score += c1

    # ── Criterion 2: FCF / Total Debt (−2 … +2) ───────────────────────────────
    fcf = yf_info.get("freeCashflow")
    if fcf is not None and total_debt > 0:
        ratio = fcf / total_debt
        if   ratio > 0.50: c2 = 2.0
        elif ratio > 0.30: c2 = 1.5
        elif ratio > 0.20: c2 = 1.0
        elif ratio > 0.10: c2 = 0.0
        elif ratio > 0.0:  c2 = -1.0
        else:              c2 = -2.0   # negative FCF or ratio ≤ 0
        details["fcf_debt"] = f"FCF/Debt={ratio:.2f} → {c2:+.1f} pts"
    elif total_debt == 0 and fcf is not None and fcf > 0:
        c2 = 2.0   # debt-free with positive FCF
        details["fcf_debt"] = f"Debt-free + positive FCF → {c2:+.1f} pts"
    elif fcf is not None and fcf <= 0:
        c2 = -2.0  # burning cash with no offset
        details["fcf_debt"] = f"Negative FCF → {c2:+.1f} pts"
    else:
        c2 = 0.0
        details["fcf_debt"] = "FCF/Debt=N/A → 0.0 pts"
    score += c2

    # ── Criterion 3: Price / Operating CF per Share (−2 … +2) ─────────────────
    op_cf  = yf_info.get("operatingCashflow")
    shares = yf_info.get("sharesOutstanding")
    if op_cf and shares and shares > 0 and price:
        cf_per_share = op_cf / shares
        if cf_per_share > 0:
            p_cf = price / cf_per_share
            if   p_cf < 5:  c3 = 2.0
            elif p_cf < 8:  c3 = 1.5
            elif p_cf < 12: c3 = 1.0
            elif p_cf < 15: c3 = 0.5
            elif p_cf < 20: c3 = 0.0
            elif p_cf < 30: c3 = -1.0
            else:           c3 = -2.0
            details["price_cf"] = f"P/CF={p_cf:.1f} → {c3:+.1f} pts"
        else:
            c3 = -2.0   # negative operating cash flow
            details["price_cf"] = f"Negative operating CF → {c3:+.1f} pts"
    else:
        c3 = 0.0
        details["price_cf"] = "P/CF=N/A → 0.0 pts"
    score += c3

    # ── Criterion 4: Shareholder Yield (−1 … +2) ──────────────────────────────
    div_yield     = yf_info.get("dividendYield") or 0.0
    buyback_yield = yf_info.get("buybackYield")  or 0.0
    sh_yield      = div_yield + buyback_yield
    if   sh_yield > 0.08: c4 = 2.0
    elif sh_yield > 0.06: c4 = 1.5
    elif sh_yield > 0.04: c4 = 1.0
    elif sh_yield > 0.02: c4 = 0.5
    elif sh_yield > 0.0:  c4 = 0.0
    else:                 c4 = -1.0   # zero return to shareholders
    note = "" if buyback_yield else " (div only)"
    details["shareholder_yield"] = f"ShYield={sh_yield:.1%}{note} → {c4:+.1f} pts"
    score += c4

    # ── Criterion 5: Net Debt / EBITDA (−2 … +2) ──────────────────────────────
    ebitda   = yf_info.get("ebitda")
    net_debt = total_debt - total_cash
    if net_debt <= 0:
        c5 = 2.0   # net cash position
        details["net_debt_ebitda"] = f"Net cash position → {c5:+.1f} pts"
    elif ebitda and ebitda > 0:
        nd_ebitda = net_debt / ebitda
        if   nd_ebitda < 1.0: c5 = 1.5
        elif nd_ebitda < 2.0: c5 = 1.0
        elif nd_ebitda < 3.0: c5 = 0.5
        elif nd_ebitda < 4.0: c5 = -0.5
        elif nd_ebitda < 5.0: c5 = -1.0
        else:                 c5 = -2.0
        details["net_debt_ebitda"] = f"NetDebt/EBITDA={nd_ebitda:.1f} → {c5:+.1f} pts"
    else:
        c5 = 0.0
        details["net_debt_ebitda"] = "NetDebt/EBITDA=N/A → 0.0 pts"
    score += c5

    return round(score, 2), details


def calculate_preliminary_mos(yf_info: dict[str, Any], bond_yield: float = 5.0) -> float:
    """
    Calculate a preliminary Margin of Safety using Graham's basic formula (zero-growth).
    Used as a secondary sort key after the Graham score passes.

    Formula: Intrinsic Value = (EPS × 8.5 × 4.4) / bond_yield
    Returns: float MoS  (e.g. 0.35 = 35%). Returns 0.0 if data is missing or invalid.
    """
    eps   = yf_info.get("trailingEps") or yf_info.get("forwardEps")
    price = yf_info.get("currentPrice") or yf_info.get("previousClose")

    if not eps or not price or eps <= 0:
        return 0.0

    intrinsic_value = (eps * 8.5 * 4.4) / bond_yield
    if intrinsic_value <= 0:
        return 0.0

    return (intrinsic_value - price) / intrinsic_value
