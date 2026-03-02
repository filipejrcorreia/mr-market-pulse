import unittest
from unittest.mock import patch, MagicMock

from src.valuation.calculation import (
    get_market_data,
    calculate_intrinsic_value,
    calculate_margin_of_safety
)

class TestCalculator(unittest.TestCase):
    @patch('src.valuation.calculation.yf.Ticker')
    def test_get_market_data_success(self, MockTicker):
        # Setup mock for Stock (AAPL) and Treasury (^TNX)
        mock_stock = MagicMock()
        mock_stock.fast_info.get.return_value = 150.0
        
        mock_treasury = MagicMock()
        mock_treasury.fast_info.get.return_value = 4.25
        
        # Side effect to return different mocks based on ticker string passed
        def ticker_side_effect(ticker_str):
            if ticker_str == "^TNX":
                return mock_treasury
            return mock_stock
            
        MockTicker.side_effect = ticker_side_effect
        
        # Test
        price, yield_pct = get_market_data("AAPL")
        
        # Verify
        self.assertEqual(price, 150.0)
        self.assertEqual(yield_pct, 4.25)
        
    @patch('src.valuation.calculation.yf.Ticker')
    def test_get_market_data_exception(self, MockTicker):
        MockTicker.side_effect = Exception("Network error")
        price, yield_pct = get_market_data("BADDATA")
        self.assertIsNone(price)
        self.assertIsNone(yield_pct)

    def test_calculate_intrinsic_value(self):
        # V = (EPS * (8.5 + 2 * g) * 4.4) / Y
        # eps = 5.0, g_decimal = 0.05, yield = 4.4
        # g = 5 (converted from 0.05)
        # 8.5 + (2*5) = 18.5
        # (5.0 * 18.5 * 4.4) = 407.0
        # 407.0 / 4.4 = 92.5
        val = calculate_intrinsic_value(eps=5.0, growth_rate_decimal=0.05, current_yield_pct=4.4)
        self.assertEqual(val, 92.50)

    def test_calculate_intrinsic_value_zero_yield_fallback(self):
        # If yield is 0 or None, it should fallback to 4.4 internally
        val_none = calculate_intrinsic_value(eps=5.0, growth_rate_decimal=0.05, current_yield_pct=None)
        val_zero = calculate_intrinsic_value(eps=5.0, growth_rate_decimal=0.05, current_yield_pct=0.0)
        self.assertEqual(val_none, 92.50)
        self.assertEqual(val_zero, 92.50)

    def test_calculate_margin_of_safety(self):
        # Value = 100, Price = 75
        # Margin = (100 - 75) / 100 = 0.25 (25%)
        margin = calculate_margin_of_safety(intrinsic_value=100.0, current_price=75.0)
        self.assertEqual(margin, 0.25)

    def test_calculate_margin_of_safety_negative_value(self):
        # If formula outputs negative or 0 value, margin should default to 0.0
        margin = calculate_margin_of_safety(intrinsic_value=0.0, current_price=50.0)
        self.assertEqual(margin, 0.0)
        
        margin2 = calculate_margin_of_safety(intrinsic_value=-10.0, current_price=50.0)
        self.assertEqual(margin2, 0.0)

if __name__ == '__main__':
    unittest.main()
