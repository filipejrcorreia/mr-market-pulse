"""
Module: parser.py
Purpose: Clean raw SEC filing HTML and extract the operative MD&A section.

Filing type   │ MD&A section
──────────────┼────────────────────────────────────────────────────────────
10-K           │ Item 7  (US domestic issuers)
20-F           │ Item 5  (foreign private issuers)
40-F           │ "Management's Discussion and Analysis" heading (Canadian)
Rules:
1. Strip all scripts/styles; preserve tables (some filings put body text in layout tables).
2. Use robust regex to find the section — companies use wildly inconsistent punctuation.
"""

from bs4 import BeautifulSoup
import re
from typing import Optional


def clean_html_to_text(raw_html: str) -> str:
    """
    Parse raw HTML and return plain text with scripts/styles removed.
    Tables are preserved because some issuers wrap their narrative inside layout tables.
    """
    soup = BeautifulSoup(raw_html, "lxml")
    for element in soup(["script", "style"]):
        element.decompose()
    return soup.get_text(separator=' ', strip=True)


def _extract_between_items(cleaned_text: str, start_item: int, end_item: int) -> Optional[str]:
    """
    Generic helper that extracts text between 'Item <start_item>' and 'Item <end_item>'.
    Returns the longest match (actual section vs TOC reference) or None.
    """
    pattern = re.compile(
        rf'(?i)item\s*{start_item}[^\w].*?item\s*{end_item}[^\w]',
        re.DOTALL
    )
    matches = pattern.findall(cleaned_text)
    if not matches:
        return None
    longest = max(matches, key=len)
    return longest.strip() if len(longest) >= 100 else None


def extract_item_7_mda(cleaned_text: str) -> Optional[str]:
    """
    Extract Item 7 (MD&A) from a 10-K filing.
    Searches for text between 'Item 7' and 'Item 8' (Financial Statements).
    Returns the longest match, or None if not found or too short.
    """
    result = _extract_between_items(cleaned_text, 7, 8)
    if result is None:
        print("\n--- DEBUG: Item 7 not found in 10-K ---")
        print("Raw text snippet (first 1000 chars):")
        print(cleaned_text[:1000])
    return result


def extract_item_5_operating(cleaned_text: str) -> Optional[str]:
    """
    Extract Item 5 (Operating and Financial Review) from a 20-F filing.
    Searches for text between 'Item 5' and 'Item 6' (Directors / Financial Statements).
    Returns the longest match, or None if not found or too short.
    """
    result = _extract_between_items(cleaned_text, 5, 6)
    if result is None:
        print("\n--- DEBUG: Item 5 not found in 20-F ---")
        print("Raw text snippet (first 1000 chars):")
        print(cleaned_text[:1000])
    return result


def extract_mda_40f(cleaned_text: str) -> Optional[str]:
    """
    Extract MD&A from a 40-F filing (Canadian issuers).
    Canadian annual reports label the section "Management's Discussion and Analysis"
    directly rather than under an Item number. We capture everything from that
    heading until the start of the financial statements.

    Strategy: find the longest match between:
      START: r"management.{0,10}discussion.{0,10}analysis"
      END:   any of the common financial statements openers
    """
    start_re = re.compile(
        r'(?i)management.{0,30}?discussion.{0,30}?analysis',
    )
    end_re = re.compile(
        r'(?i)(?:consolidated\s+(?:balance|financial|statements?)|'
        r'notes\s+to\s+(?:the\s+)?(?:consolidated\s+)?financial|'
        r'auditors?\s+report|independent\s+(?:registered\s+)?(?:public\s+)?auditors?)',
    )

    start_match = start_re.search(cleaned_text)
    if not start_match:
        print("\n--- DEBUG: MD&A heading not found in 40-F ---")
        print(cleaned_text[:1000])
        return None

    # Find the first end-marker that comes AFTER the start heading
    body = cleaned_text[start_match.start():]
    # Skip past the heading itself before searching for end
    heading_end = start_match.end() - start_match.start()
    end_match = end_re.search(body, heading_end + 200)  # at least 200 chars of content
    if end_match:
        section = body[:end_match.start()].strip()
    else:
        # No explicit end marker — take up to 150 000 chars (generous but bounded)
        section = body[:150_000].strip()

    if len(section) < 200:
        print("\n--- DEBUG: 40-F MD&A section too short ---")
        return None

    return section


def extract_mda_section(cleaned_text: str, form_type: str) -> Optional[str]:
    """
    Dispatch to the correct section extractor based on filing type.
    - 10-K  → Item 7 (MD&A)
    - 20-F  → Item 5 (Operating and Financial Review)
    - 40-F  → "Management's Discussion and Analysis" heading (Canadian)
    """
    if form_type == "20-F":
        return extract_item_5_operating(cleaned_text)
    if form_type == "40-F":
        return extract_mda_40f(cleaned_text)
    return extract_item_7_mda(cleaned_text)
