"""
Module: analyzer.py
Purpose: Pass the extracted Item 7 MD&A text to Gemini to extract structured Graham metrics.
Rules:
1. Use the modern `google-genai` SDK.
2. Enforce strict structured output by passing the GrahamMetrics schema into the configuration.
"""

import os
import time
import logging
from typing import Optional
from google import genai
from google.genai import types, errors
from src.models.schemas import GrahamMetrics

def get_gemini_client() -> genai.Client:
    """
    Initialize and return a google genai.Client.
    It should automatically pick up the GEMINI_API_KEY from the environment variables.
    Raise a ValueError if the key is missing.
    """
    if "GEMINI_API_KEY" not in os.environ:
        raise ValueError("GEMINI_API_KEY environment variable is missing.")
        
    return genai.Client()


def analyze_mda(
    mda_text: str,
    form_type: str = "10-K",
    quant_context: dict | None = None,
) -> Optional[GrahamMetrics]:
    """
    1. Initialize the genai client using get_gemini_client().
    2. Call gemini-2.5-pro with structured output (GrahamMetrics schema).
    3. Includes exponential backoff for 429 rate-limit errors.
    """
    client = get_gemini_client()

    if form_type == "20-F":
        section_label = "20-F Item 5 (Operating and Financial Review and Prospects)"
    elif form_type == "40-F":
        section_label = "40-F Management's Discussion and Analysis (Canadian annual report)"
    else:
        section_label = "10-K Item 7 (Management's Discussion and Analysis)"

    # ── Build a quantitative data block from yfinance pre-screening ───────────
    quant_block = ""
    if quant_context:
        def _fmt(val, prefix="", suffix="", decimals=2):
            if val is None:
                return "N/A"
            try:
                return f"{prefix}{float(val):.{decimals}f}{suffix}"
            except (TypeError, ValueError):
                return str(val)

        lines = [
            "SUPPLEMENTARY QUANTITATIVE DATA (from market data provider):",
            f"  Price:                  {_fmt(quant_context.get('price'), '$')}",
            f"  Trailing P/E:           {_fmt(quant_context.get('trailing_pe'), decimals=1)}x",
            f"  Forward P/E:            {_fmt(quant_context.get('forward_pe'), decimals=1)}x",
            f"  Price-to-Book:          {_fmt(quant_context.get('price_to_book'), decimals=2)}x",
            f"  Book Value per Share:   {_fmt(quant_context.get('book_value_per_share'), '$')}",
            f"  Trailing EPS:           {_fmt(quant_context.get('trailing_eps'), '$')}",
            f"  Forward EPS:            {_fmt(quant_context.get('forward_eps'), '$')}",
            f"  Free Cash Flow:         {_fmt(quant_context.get('free_cashflow'), '$', 'M' if quant_context.get('free_cashflow') else '', 0)}",
            f"  Operating Cash Flow:    {_fmt(quant_context.get('operating_cashflow'), '$', 'M' if quant_context.get('operating_cashflow') else '', 0)}",
            f"  Total Debt:             {_fmt(quant_context.get('total_debt'), '$', 'M' if quant_context.get('total_debt') else '', 0)}",
            f"  Total Cash:             {_fmt(quant_context.get('total_cash'), '$', 'M' if quant_context.get('total_cash') else '', 0)}",
            f"  EBITDA:                 {_fmt(quant_context.get('ebitda'), '$', 'M' if quant_context.get('ebitda') else '', 0)}",
            f"  Dividend Yield:         {_fmt(quant_context.get('dividend_yield'), suffix='%', decimals=2) if quant_context.get('dividend_yield') else 'N/A'}",
            f"  Sector:                 {quant_context.get('sector', 'N/A')}",
            f"  Industry:               {quant_context.get('industry', 'N/A')}",
        ]
        quant_block = "\n".join(lines) + "\n\n"

    prompt = (
        "CRITICAL INSTRUCTION: You are a seasoned financial analyst. "
        "Write all answers in third-person analytical voice. "
        "NEVER use first-person pronouns: do not write 'I', 'we', 'our', 'my', 'us', or 'ours'. "
        "NEVER mention 'the provided text', 'the filing states', 'the index', "
        "'the MD&A', 'the AI analysis', 'the document', or any reference to a data source. "
        "Simply state facts and analysis about the company directly.\n\n"
        f"{quant_block}"
        f"You are analyzing {section_label}. "
        "Extract the structured metrics below using all available data above. "
        "Do not hallucinate. If a specific figure is not available, return null for that field.\n\n"
        "Pay particular attention to:\n"
        "1. ticker_summary — a 2-3 sentence factual overview of the business and its current "
        "financial position. Use real numbers from the quantitative data block above.\n"
        "2. eps_ttm — trailing 12-month EPS ONLY if management explicitly states the exact figure "
        "in the filing narrative. Return null otherwise (the quant block EPS is handled separately).\n"
        "3. projected_growth_rate — any explicit forward growth rate as a decimal (e.g. 0.05 for 5%). "
        "Return null if omitted.\n"
        "4. criteria_view — for each Graham criterion, write 1-2 concrete sentences with numbers "
        "drawn from the quantitative data and/or filing content. No generic statements.\n"
        "5. hidden_liabilities_and_risks — list every material risk, lawsuit, or off-balance-sheet item.\n"
        "6. management_sentiment — tone assessment in 2 sentences.\n"
        "7. direct_citations — verbatim quotes from the filing that justify your assessments.\n\n"
        f"Filing narrative ({section_label}):\n{mda_text}"
    )

    max_retries = 4
    for attempt in range(max_retries):
        try:
            response = client.models.generate_content(
                model='gemini-2.5-pro', # 3.1-pro is not yet a supported alias; 2.5-pro is the current structured output workhorse
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=GrahamMetrics,
                    temperature=0.0
                )
            )
            return response.parsed
            
        except errors.APIError as e:
            # Check if it's a 429 Resource Exhausted (either by status code or message string)
            if e.code == 429 or "429" in str(e):
                logging.warning(f"Rate limit hit (429). Waiting 60 seconds for token bucket to refill (Attempt {attempt + 1}/{max_retries})...")
                time.sleep(60)
            else:
                logging.warning(f"API Error {e.code}: {e}. Retrying in {2 ** attempt} seconds (Attempt {attempt + 1}/{max_retries})...")
                time.sleep(2 ** attempt)
        except Exception as e:
            logging.warning(f"Unexpected error: {e}. Retrying in {2 ** attempt} seconds (Attempt {attempt + 1}/{max_retries})...")
            time.sleep(2 ** attempt)
            
    logging.error("Failed to analyze MD&A after 4 attempts.")
    return None