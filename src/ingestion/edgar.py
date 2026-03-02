"""
Module: edgar.py
Purpose: Securely interact with the SEC EDGAR API to fetch company 10-K filings.
Rules: 
1. The SEC strictly limits requests to 10 per second.
2. A custom User-Agent header is legally required (Name/Company Email).
"""

import requests
import time
from typing import Optional, Dict, List
from sqlalchemy.orm import Session
from src.models.db import Valuation

# Define your SEC-mandated User-Agent here. Do NOT leave this as default or you will get IP banned.
SEC_HEADERS = {
    "User-Agent": "MrMarketPulse filipejrcorreia@outlook.pt",
    "Accept-Encoding": "gzip, deflate"
}

_company_tickers_cache = None

def get_cik_from_ticker(ticker: str) -> Optional[str]:
    """
    Fetch the SEC's company_tickers.json file from 'https://www.sec.gov/files/company_tickers.json'.
    Search the JSON for the given stock ticker (case-insensitive).
    
    CRITICAL: The SEC submissions API requires the CIK to be exactly 10 digits long, 
    padded with leading zeros (e.g., 320193 becomes '0000320193'). 
    Return the zero-padded CIK string, or None if the ticker isn't found.
    Include a time.sleep(0.1) to respect rate limits.
    """
    global _company_tickers_cache
    if _company_tickers_cache is None:
        url = "https://www.sec.gov/files/company_tickers.json"
        try:
            response = requests.get(url, headers=SEC_HEADERS)
            response.raise_for_status()
            time.sleep(0.1)
            
            _company_tickers_cache = response.json()
        except requests.RequestException as e:
            print(f"Error fetching CIK mapping: {e}")
            time.sleep(0.1)
            return None
            
    try:
        data = _company_tickers_cache
        ticker_upper = ticker.upper()
        # Handle variations like BRK-B vs BRK.B
        ticker_upper_nodash = ticker_upper.replace("-", "")
        ticker_upper_dot = ticker_upper.replace("-", ".")
        
        for item in data.values():
            item_ticker = item.get("ticker", "")
            if item_ticker in (ticker_upper, ticker_upper_nodash, ticker_upper_dot):
                return str(item.get("cik_str")).zfill(10)
        
        return None
    except Exception as e:
        print(f"Error extracting CIK for {ticker}: {e}")
        return None

def get_latest_10k_accession_number(cik_padded: str) -> Optional[str]:
    """
    Use the padded CIK to fetch the company's submissions JSON from:
    'https://data.sec.gov/submissions/CIK{cik_padded}.json'.
    
    Parse the 'filings' -> 'recent' dictionary.
    Find the index of the first document where the 'form' equals '10-K'.
    Extract the 'accessionNumber' at that index.
    Return the original accession number (we need it for the next step).
    Include a time.sleep(0.1) to respect rate limits.
    """
    url = f"https://data.sec.gov/submissions/CIK{cik_padded}.json"
    try:
        response = requests.get(url, headers=SEC_HEADERS)
        response.raise_for_status()
        time.sleep(0.1)
        
        data = response.json()
        recent_filings = data.get("filings", {}).get("recent", {})
        forms = recent_filings.get("form", [])
        accession_numbers = recent_filings.get("accessionNumber", [])
        
        for idx, form in enumerate(forms):
            if form == "10-K":
                return accession_numbers[idx]
                
        return None
    except requests.RequestException as e:
        print(f"Error fetching submissions for CIK {cik_padded}: {e}")
        time.sleep(0.1)
        return None

def _fetch_url_with_backoff(url: str, max_retries: int = 3) -> Optional[str]:
    """Fetch a URL with exponential backoff on 429/503; return text or None."""
    for attempt in range(max_retries):
        try:
            response = requests.get(url, headers=SEC_HEADERS)
            if response.status_code in [429, 503]:
                if attempt == max_retries - 1:
                    print(f"Error fetching {url} after {max_retries} attempts: {response.status_code}")
                    return None
                time.sleep(2 ** attempt)
                continue
            response.raise_for_status()
            time.sleep(0.1)
            return response.text
        except requests.RequestException as e:
            if attempt == max_retries - 1:
                print(f"Error fetching {url} after {max_retries} attempts: {e}")
                return None
            time.sleep(2 ** attempt)
    return None


def _get_40f_mda_document_url(
    cik_padded: str,
    accession_number_no_hyphens: str,
    original_accession_number: str,
) -> Optional[str]:
    """
    For 40-F filings (typically Canadian companies), the primary document in the EDGAR
    submissions JSON is just a stub/wrapper HTM file.  The actual MD&A is filed as an
    exhibit — usually EX-99.2 (Annual MD&A Report) or EX-99.1 (full annual report).

    This function:
      1. Fetches the filing index page ({accession}-index.htm).
      2. Looks for a row whose type contains 'EX-99.2' or whose filename contains 'mda'.
      3. Falls back to 'EX-99.1' if nothing better is found.
      4. Returns the full URL to that document, or None on failure.
    """
    from bs4 import BeautifulSoup

    cik_stripped = cik_padded.lstrip("0")
    base = f"https://www.sec.gov/Archives/edgar/data/{cik_stripped}/{accession_number_no_hyphens}"
    index_url = f"{base}/{original_accession_number}-index.htm"

    index_html = _fetch_url_with_backoff(index_url)
    if not index_html:
        return None

    soup = BeautifulSoup(index_html, "html.parser")

    best_url: Optional[str] = None
    fallback_url: Optional[str] = None  # EX-99.1 if no better match

    for row in soup.select("table tr"):
        cells = row.find_all("td")
        if len(cells) < 3:
            continue
        doc_type = cells[1].get_text(strip=True)
        link_tag = cells[2].find("a", href=True)
        if not link_tag:
            continue
        filename = link_tag["href"].split("/")[-1]
        full_url = f"https://www.sec.gov{link_tag['href']}" if link_tag["href"].startswith("/") else f"{base}/{filename}"

        # Priority 1: EX-99.2 (Annual MD&A Report) or filename contains "mda"
        if "EX-99.2" in doc_type or "mda" in filename.lower():
            best_url = full_url
            break

        # Priority 2: EX-99.1 fallback (full annual report)
        if "EX-99.1" in doc_type and fallback_url is None:
            fallback_url = full_url

    return best_url or fallback_url


# ── Shared primitive for standard annual documents (10-K / 20-F) ─────────────

def _fetch_standard_annual_document(
    cik_padded: str,
    accession_number_no_hyphens: str,
    original_accession_number: str,
    primary_document: Optional[str] = None,
) -> Optional[str]:
    """
    Low-level fetcher for 10-K and 20-F filings.

    Uses ``primary_document`` (the specific HTM/HTML filename recorded in EDGAR) when
    supplied, otherwise falls back to the SGML submission wrapper
    ({original_accession_number}.txt).
    """
    cik_stripped = cik_padded.lstrip("0")
    base = f"https://www.sec.gov/Archives/edgar/data/{cik_stripped}/{accession_number_no_hyphens}"
    url = f"{base}/{primary_document}" if primary_document else f"{base}/{original_accession_number}.txt"
    return _fetch_url_with_backoff(url)


# ── Per-form-type public fetchers ─────────────────────────────────────────────

def fetch_10k_document(
    cik_padded: str,
    accession_number_no_hyphens: str,
    original_accession_number: str,
    primary_document: Optional[str] = None,
) -> Optional[str]:
    """Fetch the main HTML document for a 10-K (US domestic annual report) filing."""
    return _fetch_standard_annual_document(
        cik_padded, accession_number_no_hyphens, original_accession_number, primary_document
    )


def fetch_20f_document(
    cik_padded: str,
    accession_number_no_hyphens: str,
    original_accession_number: str,
    primary_document: Optional[str] = None,
) -> Optional[str]:
    """Fetch the main HTML document for a 20-F (foreign private issuer annual report) filing."""
    return _fetch_standard_annual_document(
        cik_padded, accession_number_no_hyphens, original_accession_number, primary_document
    )


def fetch_40f_document(
    cik_padded: str,
    accession_number_no_hyphens: str,
    original_accession_number: str,
) -> Optional[str]:
    """
    Fetch the MD&A exhibit document for a 40-F (Canadian annual report) filing.

    The ``primaryDocument`` stub registered in EDGAR for 40-F filings is typically a
    tiny wrapper file, not the actual report.  The real MD&A content lives in an exhibit
    (EX-99.2 preferred, EX-99.1 as fallback).  We resolve the correct URL from the
    filing index page before fetching.
    """
    mda_url = _get_40f_mda_document_url(cik_padded, accession_number_no_hyphens, original_accession_number)
    if mda_url:
        print(f"[edgar] 40-F: resolved MD&A document → {mda_url}")
        return _fetch_url_with_backoff(mda_url)
    # Last-resort fallback: SGML submission wrapper
    print("[edgar] 40-F: could not resolve exhibit URL from index; falling back to .txt wrapper")
    cik_stripped = cik_padded.lstrip("0")
    url = (
        f"https://www.sec.gov/Archives/edgar/data/{cik_stripped}"
        f"/{accession_number_no_hyphens}/{original_accession_number}.txt"
    )
    return _fetch_url_with_backoff(url)


# ── Dispatcher ────────────────────────────────────────────────────────────────

def fetch_annual_filing_document(
    form_type: str,
    cik_padded: str,
    accession_number_no_hyphens: str,
    original_accession_number: str,
    primary_document: Optional[str] = None,
) -> Optional[str]:
    """
    Route to the appropriate per-form-type fetcher based on ``form_type``.

    Supported form types:
    - ``"10-K"``  → :func:`fetch_10k_document`
    - ``"20-F"``  → :func:`fetch_20f_document`
    - ``"40-F"``  → :func:`fetch_40f_document`

    Unknown form types fall back to the standard (10-K/20-F) fetch path with a warning.
    """
    if form_type == "10-K":
        return fetch_10k_document(
            cik_padded, accession_number_no_hyphens, original_accession_number, primary_document
        )
    if form_type == "20-F":
        return fetch_20f_document(
            cik_padded, accession_number_no_hyphens, original_accession_number, primary_document
        )
    if form_type == "40-F":
        return fetch_40f_document(
            cik_padded, accession_number_no_hyphens, original_accession_number
        )
    print(f"[edgar] Unknown form type '{form_type}'; falling back to standard document fetch")
    return _fetch_standard_annual_document(
        cik_padded, accession_number_no_hyphens, original_accession_number, primary_document
    )


# ── Legacy aliases ────────────────────────────────────────────────────────────

def fetch_primary_filing_document(
    cik_padded: str,
    accession_number_no_hyphens: str,
    original_accession_number: str,
    primary_document: Optional[str] = None,
    form_type: str = "10-K",
) -> Optional[str]:
    """Deprecated: use :func:`fetch_annual_filing_document` instead."""
    return fetch_annual_filing_document(
        form_type, cik_padded, accession_number_no_hyphens, original_accession_number, primary_document
    )


def fetch_10k_html(
    cik_padded: str,
    accession_number_no_hyphens: str,
    original_accession_number: str,
) -> Optional[str]:
    """Deprecated: use :func:`fetch_10k_document` instead."""
    return fetch_10k_document(cik_padded, accession_number_no_hyphens, original_accession_number)


def _search_filings_page(page: dict, stored_accession: Optional[str], cik: str) -> tuple[bool, Optional[Dict]]:
    """
    Search a single filings page dict (the 'recent' block or an additional page) for the most
    recent 10-K or 20-F.  Returns (is_new, metadata) following the same contract as
    check_for_new_filing, or (None, None) if no annual filing is present on this page.
    """
    forms            = page.get("form", [])
    accession_numbers = page.get("accessionNumber", [])
    primary_docs     = page.get("primaryDocument", [])

    for idx, form in enumerate(forms):
        if form in ("10-K", "20-F", "40-F"):
            latest_accession = accession_numbers[idx]
            if latest_accession != stored_accession:
                metadata = {
                    "accession_number": latest_accession,
                    "primary_document": primary_docs[idx] if idx < len(primary_docs) else "",
                    "form_type": form,
                    "cik_padded": cik,
                }
                return True, metadata
            else:
                return False, {"accession_number": latest_accession, "cik_padded": cik}

    return None, None  # sentinel: no annual filing found on this page


def check_for_new_filing(ticker: str, stored_accession: Optional[str]) -> tuple[bool, Optional[Dict]]:
    """
    Use the SEC Submissions API to find the most recent '10-K' or '20-F' entry.

    EDGAR's `filings.recent` only covers the ~40 most recent filings.  Active foreign
    issuers (who file many 6-K reports) can push their annual 20-F beyond that window.
    When no annual filing is found in `recent` we fall through to the additional pages
    listed in `filings.files` and fetch them in order until we find one.

    Returns: (is_new: bool, latest_metadata: dict | None)
    """
    cik = get_cik_from_ticker(ticker)
    if not cik:
        return False, None

    url = f"https://data.sec.gov/submissions/CIK{cik}.json"
    try:
        response = requests.get(url, headers=SEC_HEADERS)
        response.raise_for_status()
        time.sleep(0.1)

        data = response.json()
        filings = data.get("filings", {})

        # ── 1. Check the recent page first ────────────────────────────────────
        is_new, metadata = _search_filings_page(
            filings.get("recent", {}), stored_accession, cik
        )
        if is_new is not None:
            return is_new, metadata

        # ── 2. Fall through to additional filing pages ─────────────────────────
        # These are referenced as {"name": "submissions/CIK…-submissions-001.json", ...}
        for file_ref in filings.get("files", []):
            page_name = file_ref.get("name", "")
            if not page_name:
                continue
            # EDGAR returns bare filenames like "CIK…-submissions-001.json"
            # without the "submissions/" directory prefix.
            if not page_name.startswith("submissions/"):
                page_name = f"submissions/{page_name}"
            page_url = f"https://data.sec.gov/{page_name}"
            try:
                page_resp = requests.get(page_url, headers=SEC_HEADERS)
                page_resp.raise_for_status()
                time.sleep(0.1)
                page_data = page_resp.json()
            except requests.RequestException as e:
                print(f"Error fetching additional filings page {page_url}: {e}")
                continue

            is_new, metadata = _search_filings_page(page_data, stored_accession, cik)
            if is_new is not None:
                return is_new, metadata

        return False, None

    except requests.RequestException as e:
        print(f"Error checking filings for CIK {cik}: {e}")
        time.sleep(0.1)
        return False, None

def get_recent_filers(ticker_list: List[str], db_session: Session) -> List[str]:
    """
    Uses the SEC submissions API to get the latest accessionNumber for each ticker in the list.
    Compares that number against the accession_number stored in our Valuations table.
    Returns a list of tickers where the SEC number is different (or the ticker doesn't exist in our DB yet).
    """
    recent_filers = []
    
    for ticker in ticker_list:
        cik = get_cik_from_ticker(ticker)
        if not cik:
            print(f"[edgar.py] Skipping {ticker}: Could not find CIK.")
            continue
            
        latest_accession = get_latest_10k_accession_number(cik)
        if not latest_accession:
            print(f"[edgar.py] Skipping {ticker}: Could not find recent 10-K accession number.")
            continue
            
        # Check against database
        db_record = db_session.query(Valuation).filter(Valuation.ticker == ticker).first()
        
        # If record doesn't exist, or if the accession number differs (meaning a new 10-K is available)
        if not db_record or db_record.accession_number != latest_accession:
            recent_filers.append(ticker)
            
    return recent_filers

