"""
Module: screener.py
Purpose: Screen a broad stock universe using yfinance to find the best value opportunities.
"""

import logging
import re
import yfinance as yf
import time
import requests
from typing import List, Dict

def get_all_sec_tickers() -> List[str]:
    """
    Fetch all active SEC tickers from company_tickers.json, filtering out any ticker
    that contains non-alphabetic characters (e.g. 'BRK-B', 'A.PR', 'AABB-W').
    """
    logging.info("Fetching all SEC tickers from company_tickers.json...")
    headers = {'User-Agent': 'MrMarketPulse/1.0 (mr.market.pulse@example.com)'}
    url = 'https://www.sec.gov/files/company_tickers.json'
    
    try:
        response = requests.get(url, headers=headers, timeout=10)
        response.raise_for_status()
        data = response.json()
        
        tickers = []
        for value in data.values():
            symbol = value.get("ticker", "")
            # Keep only pure alphabetic tickers (no hyphens, dots, digits, etc.)
            if symbol and re.match(r'^[A-Za-z]+$', symbol):
                tickers.append(symbol.upper())
                
        logging.info(f"Successfully loaded {len(tickers)} clean tickers from the SEC.")
        return tickers
    except Exception as e:
        logging.error(f"Failed to fetch SEC tickers: {e}")
        return []

def screen_tickers(tickers: List[str] = None, top_n: int = 50) -> List[Dict]:
    """
    Evaluate ALL provided tickers against value criteria, THEN return the top N best matches.
    
    Criteria:
    - trailingPE < 15
    - priceToBook < 1.5
    - marketCap > 500,000,000
    - debtToEquity < 100
    
    Returns a sorted list of up to `top_n` best-matching tickers (minimum 3 criteria met).
    """
    if not tickers:
        tickers = get_all_sec_tickers()
        if not tickers:
            return []
            
    passed_tickers = []
    
    print(f"Starting screen of {len(tickers)} tickers (this may take a few minutes)...")
    
    for idx, symbol in enumerate(tickers):
        if idx > 0 and idx % 25 == 0:
            print(f"Processed {idx}/{len(tickers)}...")
            
        try:
            ticker = yf.Ticker(symbol)
            fast_info = ticker.fast_info
            
            # fast_info provides quick access to things like market_cap
            # info provides broader accounting ratios
            try:
                market_cap = fast_info.market_cap
            except Exception:
                market_cap = ticker.info.get("marketCap", 0)
                
            info = ticker.info
            trailing_pe = info.get("trailingPE")
            price_to_book = info.get("priceToBook")
            debt_to_equity = info.get("debtToEquity")
            
            criteria_met = 0
            
            # Check criteria
            if trailing_pe is not None and trailing_pe < 15:
                criteria_met += 1
                
            if price_to_book is not None and price_to_book < 1.5:
                criteria_met += 1
                
            if market_cap is not None and market_cap > 500_000_000:
                criteria_met += 1
                
            if debt_to_equity is not None and debt_to_equity < 100:
                criteria_met += 1
                
            # Keep any ticker that meets at least 3 out of 4 conditions
            if criteria_met >= 3:
                passed_tickers.append({
                    "symbol": symbol,
                    "marketCap": market_cap,
                    "trailingPE": trailing_pe,
                    "priceToBook": price_to_book,
                    "debtToEquity": debt_to_equity,
                    "criteria_met": criteria_met
                })
                
        except Exception as e:
            # We silently skip tickers that throw entirely broken empty responses to minimize spam
            pass
            
        # Small delay to avoid Yahoo Finance rate limits
        time.sleep(0.2)
        
    print(f"\nScreening complete. Evaluated all candidates and found {len(passed_tickers)} matches.")
    
    # Sort the results to find the "best" matches. 
    # Primary sort: Most criteria met (descending, so 4/4 comes before 3/4)
    # Secondary sort: Lowest PE ratio (ascending)
    def sort_key(x):
        pe = x['trailingPE']
        # Fallback to infinity if PE is missing so it goes to bottom
        pe_val = float(pe) if pe is not None else float('inf')
        # Heavily penalize negative PE so it ranks lower than positive value companies
        if pe_val < 0:
            pe_val = float('inf')
        
        return (-x['criteria_met'], pe_val)

    passed_tickers.sort(key=sort_key)
    
    return passed_tickers[:top_n]

if __name__ == "__main__":
    results = screen_tickers()
    
    print("\n" + "="*85)
    print(f"--- TOP {len(results)} BEST SCREENED TICKERS ---")
    print("="*85)
    for r in results:
        pe_str = f"{r['trailingPE']:.2f}" if r['trailingPE'] is not None else "N/A"
        pb_str = f"{r['priceToBook']:.2f}" if r['priceToBook'] is not None else "N/A"
        de_str = f"{r['debtToEquity']:.2f}" if r['debtToEquity'] is not None else "N/A"
        mcap_str = f"{r['marketCap']:,.0f}" if r['marketCap'] is not None else "N/A"
        
        print(f"Symbol: {r['symbol']:<5} | Score: {r['criteria_met']}/4 | PE: {pe_str:<8} | "
              f"P/B: {pb_str:<6} | D/E: {de_str:<8} | MCAP: {mcap_str}")

