"""
Tests for src/valuation/gatekeeper.py

Covers:
- calculate_graham_score: all five criteria with proportional float scoring
- Negative penalties for bad values
- Financial sector routing (P/B instead of P/E)
- Debt-free / net-cash edge cases
- calculate_preliminary_mos: basic formula + edge cases
- fetch_aaa_bond_yield: success path and fallback
"""

import unittest
from unittest.mock import patch, MagicMock

from src.valuation.gatekeeper import (
    calculate_graham_score,
    calculate_preliminary_mos,
    fetch_aaa_bond_yield,
    GRAHAM_PASS_SCORE,
    GRAHAM_MAX_SCORE,
)


# ── Helpers ───────────────────────────────────────────────────────────────────
def _base_info(**overrides) -> dict:
    """
    Returns a yf_info dict that scores a perfect 10.0 at a 4.5% yield.

    At 4.5%: threshold = (1/0.045)*0.75 ≈ 16.67

    C1  P/E=7  < threshold*0.50≈8.33               → +2.0
    C2  FCF/Debt = 800_000/400_000 = 2.0 > 0.50    → +2.0
    C3  P/CF = 50/(200_000_000/10_000_000) = 2.5    → +2.0  (< 5)
    C4  DivYield=9% > 8%                            → +2.0
    C5  totalCash 500_000 > totalDebt 400_000       → net cash +2.0
    """
    defaults = {
        "currentPrice":       50.0,
        "trailingPE":         7.0,
        "sector":             "Technology",
        "industry":           "Software",
        "freeCashflow":       800_000,
        "totalDebt":          400_000,
        "totalCash":          500_000,
        "operatingCashflow":  200_000_000,
        "sharesOutstanding":  10_000_000,
        "dividendYield":      0.09,
        "buybackYield":       0.0,
        "ebitda":             200_000,
    }
    defaults.update(overrides)
    return defaults


def _pts(details: dict, key: str) -> float:
    """Parse the `→ ±X.X pts` value from a detail string."""
    import re
    m = re.search(r"→ ([+\-][\d.]+)", details[key])
    return float(m.group(1)) if m else 0.0


# ── calculate_graham_score ────────────────────────────────────────────────────
class TestCalculateGrahamScore(unittest.TestCase):
    AAA = 4.5   # threshold ≈ 16.67

    # ── perfect score ──────────────────────────────────────────────────────────
    def test_all_criteria_perfect_gives_max_score(self):
        score, _ = calculate_graham_score(_base_info(), self.AAA)
        self.assertEqual(score, GRAHAM_MAX_SCORE)

    # ── Criterion 1: P/E valuation ─────────────────────────────────────────────
    def test_c1_cheap_pe_gives_max_pts(self):
        # P/E=7 < threshold*0.50≈8.33 → +2.0
        info = _base_info(trailingPE=7.0)
        _, d = calculate_graham_score(info, self.AAA)
        self.assertAlmostEqual(_pts(d, "valuation"), 2.0)

    def test_c1_moderate_pe_gives_partial_pts(self):
        # P/E=10, threshold=16.67 → t*0.75≈12.5 → +1.5
        info = _base_info(trailingPE=10.0)
        _, d = calculate_graham_score(info, self.AAA)
        self.assertGreater(_pts(d, "valuation"), 0.0)

    def test_c1_high_pe_gives_negative_pts(self):
        # P/E=25 ≥ threshold → penalty
        info = _base_info(trailingPE=25.0)
        _, d = calculate_graham_score(info, self.AAA)
        self.assertLess(_pts(d, "valuation"), 0.0)
        self.assertIn("→ -", d["valuation"])

    def test_c1_very_high_pe_gives_max_penalty(self):
        # P/E=60 ≥ threshold*2 → -2.0
        info = _base_info(trailingPE=60.0)
        _, d = calculate_graham_score(info, self.AAA)
        self.assertAlmostEqual(_pts(d, "valuation"), -2.0)

    # ── Criterion 1: Financial sector uses P/B ─────────────────────────────────
    def test_c1_financial_low_pb_positive(self):
        info = _base_info(sector="Financial Services", industry="Banks—Regional",
                          priceToBook=1.2)
        _, d = calculate_graham_score(info, self.AAA)
        self.assertIn("P/B", d["valuation"])
        self.assertGreater(_pts(d, "valuation"), 0.0)

    def test_c1_financial_high_pb_negative(self):
        info = _base_info(sector="Financial Services", industry="Banks—Regional",
                          priceToBook=2.5)
        _, d = calculate_graham_score(info, self.AAA)
        self.assertIn("P/B", d["valuation"])
        self.assertLess(_pts(d, "valuation"), 0.0)

    def test_c1_financial_very_high_pb_max_penalty(self):
        info = _base_info(sector="Financial Services", industry="Banks—Regional",
                          priceToBook=4.0)
        _, d = calculate_graham_score(info, self.AAA)
        self.assertAlmostEqual(_pts(d, "valuation"), -2.0)

    # ── Criterion 2: FCF / Debt ────────────────────────────────────────────────
    def test_c2_strong_fcf_coverage_gives_max(self):
        # FCF/Debt = 800_000/400_000 = 2.0 > 0.50 → +2.0
        info = _base_info()
        _, d = calculate_graham_score(info, self.AAA)
        self.assertAlmostEqual(_pts(d, "fcf_debt"), 2.0)

    def test_c2_low_fcf_coverage_gives_penalty(self):
        # FCF/Debt=10_000/400_000=0.025 → -1.0
        info = _base_info(freeCashflow=10_000)
        _, d = calculate_graham_score(info, self.AAA)
        self.assertLess(_pts(d, "fcf_debt"), 0.0)

    def test_c2_negative_fcf_gives_max_penalty(self):
        info = _base_info(freeCashflow=-500_000)
        _, d = calculate_graham_score(info, self.AAA)
        self.assertAlmostEqual(_pts(d, "fcf_debt"), -2.0)

    def test_c2_debt_free_positive_fcf_gives_max(self):
        info = _base_info(totalDebt=0, freeCashflow=500_000)
        _, d = calculate_graham_score(info, self.AAA)
        self.assertAlmostEqual(_pts(d, "fcf_debt"), 2.0)
        self.assertIn("Debt-free", d["fcf_debt"])

    # ── Criterion 3: Price / Operating CF per share ────────────────────────────
    def test_c3_very_low_p_cf_gives_max(self):
        # P/CF = 50/(200_000_000/10_000_000) = 2.5 < 5 → +2.0
        info = _base_info()
        _, d = calculate_graham_score(info, self.AAA)
        self.assertAlmostEqual(_pts(d, "price_cf"), 2.0)

    def test_c3_moderate_p_cf_gives_partial(self):
        # op_cf=100_000_000 → cf/share=10, P/CF=5.0; 5 < 8 → +1.5
        info = _base_info(operatingCashflow=100_000_000)
        _, d = calculate_graham_score(info, self.AAA)
        self.assertGreater(_pts(d, "price_cf"), 0.0)

    def test_c3_high_p_cf_gives_max_penalty(self):
        # op_cf=100_000 → cf/share=0.01, P/CF=5000 → -2.0
        info = _base_info(operatingCashflow=100_000)
        _, d = calculate_graham_score(info, self.AAA)
        self.assertAlmostEqual(_pts(d, "price_cf"), -2.0)

    def test_c3_negative_op_cf_gives_max_penalty(self):
        info = _base_info(operatingCashflow=-1_000_000)
        _, d = calculate_graham_score(info, self.AAA)
        self.assertAlmostEqual(_pts(d, "price_cf"), -2.0)

    def test_c3_missing_data_is_neutral(self):
        # No cashflow data = no evidence → 0.0 (neutral, not penalised)
        info = _base_info(operatingCashflow=None)
        _, d = calculate_graham_score(info, self.AAA)
        self.assertAlmostEqual(_pts(d, "price_cf"), 0.0)

    # ── Criterion 4: Shareholder yield ────────────────────────────────────────
    def test_c4_high_yield_gives_max(self):
        # 9% > 8% → +2.0
        info = _base_info(dividendYield=0.09)
        _, d = calculate_graham_score(info, self.AAA)
        self.assertAlmostEqual(_pts(d, "shareholder_yield"), 2.0)

    def test_c4_combined_yield_above_threshold(self):
        # div=2% + buyback=2.5% = 4.5% > 4% → +1.0
        info = _base_info(dividendYield=0.02, buybackYield=0.025)
        _, d = calculate_graham_score(info, self.AAA)
        self.assertGreater(_pts(d, "shareholder_yield"), 0.0)

    def test_c4_tiny_yield_is_neutral(self):
        # 1% > 0% but ≤ 2% → 0.0
        info = _base_info(dividendYield=0.01, buybackYield=0.0)
        _, d = calculate_graham_score(info, self.AAA)
        self.assertAlmostEqual(_pts(d, "shareholder_yield"), 0.0)

    def test_c4_zero_yield_gives_penalty(self):
        # 0% → -1.0
        info = _base_info(dividendYield=0.0, buybackYield=0.0)
        _, d = calculate_graham_score(info, self.AAA)
        self.assertAlmostEqual(_pts(d, "shareholder_yield"), -1.0)

    # ── Criterion 5: Net Debt / EBITDA ────────────────────────────────────────
    def test_c5_net_cash_position_gives_max(self):
        # totalCash > totalDebt → net cash → +2.0
        info = _base_info(totalCash=500_000, totalDebt=400_000)
        _, d = calculate_graham_score(info, self.AAA)
        self.assertAlmostEqual(_pts(d, "net_debt_ebitda"), 2.0)
        self.assertIn("Net cash", d["net_debt_ebitda"])

    def test_c5_moderate_leverage_gives_partial(self):
        # NetDebt=350_000, EBITDA=200_000 → 1.75 → 1 < 1.75 < 2 → +1.0
        info = _base_info(totalCash=50_000, totalDebt=400_000, ebitda=200_000)
        _, d = calculate_graham_score(info, self.AAA)
        self.assertGreater(_pts(d, "net_debt_ebitda"), 0.0)

    def test_c5_high_leverage_gives_penalty(self):
        # NetDebt=350_000, EBITDA=100_000 → 3.5 → -0.5
        info = _base_info(totalCash=50_000, totalDebt=400_000, ebitda=100_000)
        _, d = calculate_graham_score(info, self.AAA)
        self.assertLess(_pts(d, "net_debt_ebitda"), 0.0)

    def test_c5_extreme_leverage_gives_max_penalty(self):
        # NetDebt=50_000_000, EBITDA=5_000_000 → 10× → -2.0
        info = _base_info(totalCash=0, totalDebt=50_000_000, ebitda=5_000_000)
        _, d = calculate_graham_score(info, self.AAA)
        self.assertAlmostEqual(_pts(d, "net_debt_ebitda"), -2.0)

    # ── Score thresholds ───────────────────────────────────────────────────────
    def test_score_constants_are_sane(self):
        self.assertEqual(GRAHAM_MAX_SCORE,  10.0)
        self.assertEqual(GRAHAM_PASS_SCORE,  8.0)
        self.assertLess(GRAHAM_PASS_SCORE, GRAHAM_MAX_SCORE)

    def test_worst_case_score_is_negative(self):
        # Everything terrible: sky-high P/E, negative FCF, terrible cash flow,
        # zero yield, and extreme leverage
        info = _base_info(
            trailingPE=200.0,
            freeCashflow=-1_000_000,
            operatingCashflow=-1_000_000,
            dividendYield=0.0,
            buybackYield=0.0,
            totalCash=0,
            totalDebt=50_000_000,
            ebitda=5_000_000,
        )
        score, _ = calculate_graham_score(info, self.AAA)
        self.assertLess(score, 0.0)

    def test_score_is_float(self):
        score, _ = calculate_graham_score(_base_info(), self.AAA)
        self.assertIsInstance(score, float)


# ── calculate_preliminary_mos ─────────────────────────────────────────────────
class TestCalculatePreliminaryMos(unittest.TestCase):
    def test_standard_case(self):
        # IV = (2.0 * 8.5 * 4.4) / 5.0 = 14.96; price=10 → MoS≈33%
        info = {"trailingEps": 2.0, "currentPrice": 10.0}
        mos = calculate_preliminary_mos(info, bond_yield=5.0)
        self.assertGreater(mos, 0.30)
        self.assertLess(mos, 0.40)

    def test_overpriced_stock_negative_mos(self):
        info = {"trailingEps": 1.0, "currentPrice": 500.0}
        mos = calculate_preliminary_mos(info, bond_yield=5.0)
        self.assertLess(mos, 0.0)

    def test_missing_eps_returns_zero(self):
        info = {"currentPrice": 100.0}
        self.assertEqual(calculate_preliminary_mos(info), 0.0)

    def test_missing_price_returns_zero(self):
        info = {"trailingEps": 5.0}
        self.assertEqual(calculate_preliminary_mos(info), 0.0)

    def test_negative_eps_returns_zero(self):
        info = {"trailingEps": -1.0, "currentPrice": 50.0}
        self.assertEqual(calculate_preliminary_mos(info), 0.0)

    def test_uses_forward_eps_as_fallback(self):
        info = {"forwardEps": 3.0, "currentPrice": 30.0}
        mos = calculate_preliminary_mos(info, bond_yield=5.0)
        self.assertNotEqual(mos, 0.0)


# ── fetch_aaa_bond_yield ──────────────────────────────────────────────────────
class TestFetchAaaBondYield(unittest.TestCase):
    @patch("src.valuation.gatekeeper.yf.Ticker")
    def test_success_returns_yield(self, MockTicker):
        import pandas as pd
        mock_ticker = MagicMock()
        mock_ticker.history.return_value = pd.DataFrame({"Close": [4.75]})
        MockTicker.return_value = mock_ticker
        result = fetch_aaa_bond_yield()
        self.assertAlmostEqual(result, 4.75)
        MockTicker.assert_called_once_with("^TYX")

    @patch("src.valuation.gatekeeper.yf.Ticker")
    def test_empty_history_falls_back_to_default(self, MockTicker):
        import pandas as pd
        mock_ticker = MagicMock()
        mock_ticker.history.return_value = pd.DataFrame()
        MockTicker.return_value = mock_ticker
        result = fetch_aaa_bond_yield()
        self.assertEqual(result, 5.0)

    @patch("src.valuation.gatekeeper.yf.Ticker", side_effect=Exception("network error"))
    def test_exception_falls_back_to_default(self, MockTicker):
        result = fetch_aaa_bond_yield()
        self.assertEqual(result, 5.0)


if __name__ == "__main__":
    unittest.main()
