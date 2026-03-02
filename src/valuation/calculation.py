"""
Module: calculator.py
Purpose: Fetch real-time market data and calculate Graham's intrinsic value and margin of safety.
Rules:
1. Use the `yfinance` library for current stock prices and the 10-year Treasury yield (^TNX).
2. Handle missing data gracefully (e.g., if the LLM couldn't find a growth rate, fallback to a conservative default).
"""

import yfinance as yf
from typing import Dict, Optional, Tuple

def get_market_data(ticker: str) -> Tuple[Optional[float], Optional[float]]:
    """
    Use yfinance to fetch the current market price and the current 10-year Treasury yield.
    1. Fetch the stock ticker's current price (using Ticker(ticker).fast_info['lastPrice'] or history).
    2. Fetch the 10-Year Treasury Yield using the ticker '^TNX'. Note that yfinance returns this as a direct percentage (e.g., 4.25 means 4.25%).
    Return a tuple of (current_stock_price, current_treasury_yield).
    Handle any network or yfinance exceptions by returning (None, None).
    """
    try:
        # Get stock price
        stock = yf.Ticker(ticker)
        # Using fast_info is preferred as it's significantly faster than downloading full history
        current_price = stock.fast_info.get("lastPrice")
        
        # Get 10-Year Treasury Yield
        treasury = yf.Ticker("^TNX")
        treasury_yield = treasury.fast_info.get("lastPrice")
        
        if current_price is None or treasury_yield is None:
            # Fallback if fast_info fails
            hist_stock = stock.history(period="1d")
            if not hist_stock.empty:
                current_price = float(hist_stock['Close'][-1])
                
            hist_tnx = treasury.history(period="1d")
            if not hist_tnx.empty:
                treasury_yield = float(hist_tnx['Close'][-1])

        return current_price, treasury_yield
        
    except Exception as e:
        print(f"Error fetching market data from yfinance: {e}")
        return None, None


def calculate_intrinsic_value(eps: float, growth_rate_decimal: float, current_yield_pct: float) -> float:
    """
    Calculate Benjamin Graham's revised intrinsic value.
    The formula is: V = (EPS * (8.5 + 2 * g) * 4.4) / Y
    
    Inputs:
    - eps: Earnings per share (float).
    - growth_rate_decimal: The projected growth rate as a decimal (e.g., 0.05 for 5%).
      Important: Multiply this by 100 in the formula because 'g' in Graham's formula expects a whole number percentage.
    - current_yield_pct: The current bond/treasury yield as a percentage (e.g., 4.25).
    
    Return the calculated intrinsic value as a float, rounded to 2 decimal places.
    If current_yield_pct is 0 or None, fallback to 4.4 to avoid DivisionByZero.
    """
    if not current_yield_pct:
        current_yield_pct = 4.4
        
    # Convert decimal growth rate to whole number for Graham's formula
    g = growth_rate_decimal * 100
    
    # Calculate Value 
    intrinsic_value = (eps * (8.5 + 2 * g) * 4.4) / current_yield_pct
    
    return round(intrinsic_value, 2)


def calculate_margin_of_safety(intrinsic_value: float, current_price: float) -> float:
    """
    Calculate the margin of safety as a percentage.
    Formula: (Intrinsic Value - Current Price) / Intrinsic Value
    
    If Intrinsic Value is 0 or less, return 0.0.
    Return the result as a decimal float (e.g., 0.25 for a 25% margin of safety), rounded to 4 decimal places.
    """
    if intrinsic_value <= 0:
        return 0.0
        
    margin = (intrinsic_value - current_price) / intrinsic_value
    
    return round(margin, 4)