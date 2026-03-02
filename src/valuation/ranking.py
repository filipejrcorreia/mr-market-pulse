"""
Module: ranking.py
Purpose: Select top valuation candidates and manage newsletter featuring rotation.
"""

from datetime import datetime, timezone
from sqlalchemy.orm import Session
from src.models.db import Valuation

def get_newsletter_content(db_session: Session) -> dict:
    """
    Queries the Valuations table for the top 5 stocks ranked by margin_of_safety descending.
    From those top 5, selects the one with the lowest times_featured count as the 'Featured Ticker'.
    Updates that ticker's times_featured by +1 in the database.
    
    Returns a dictionary: {'top_5': list_of_tickers, 'featured': featured_ticker_data}.
    """
    # 1. Query the top 5 stocks ranked by margin_of_safety descending.
    #    Only include records that have gone through Gemini deep-dive analysis
    #    (ai_analysis_json is populated).  Pre-screen-only rows (yfinance MoS)
    #    are excluded so the newsletter always reflects real AI valuations.
    top_5_records = (
        db_session.query(Valuation)
        .filter(
            Valuation.margin_of_safety.isnot(None),
            Valuation.ai_analysis_json.isnot(None),
            Valuation.ai_analysis_json != "{}",
            Valuation.ai_analysis_json != "null",
            # Exclude rows from before the new scoring system (run_date was added
            # alongside graham_score — NULL here means pre-migration garbage data).
            Valuation.run_date.isnot(None),
        )
        .order_by(Valuation.margin_of_safety.desc())
        .limit(5)
        .all()
    )
    
    if not top_5_records:
        return {'top_5': [], 'featured': None}
        
    # 2. Select the ticker least recently featured.
    #    last_featured_at=NULL means never featured → treated as the oldest possible date
    #    (datetime.min), so it always wins the rotation.  Ties in last_featured_at are
    #    broken by the original list order (highest margin_of_safety).
    def _rotation_key(v: Valuation):
        ts = getattr(v, "last_featured_at", None)
        return ts if ts is not None else datetime.min

    featured_ticker = min(top_5_records, key=_rotation_key)

    # 3. Record this featuring: update times_featured count and timestamp
    featured_ticker.times_featured   = (getattr(featured_ticker, "times_featured", 0) or 0) + 1
    featured_ticker.last_featured_at = datetime.now(timezone.utc)
    db_session.commit()
    
    # Helper to serialize record safely
    def record_to_dict(v: Valuation) -> dict:
        return {
            'ticker':                v.ticker,
            'intrinsic_value':       v.intrinsic_value,
            'margin_of_safety':      v.margin_of_safety,
            'graham_score':          v.graham_score,
            'trailing_pe':           v.trailing_pe,
            'price_to_book':         v.price_to_book,
            'book_value_per_share':  v.book_value_per_share,
            'last_updated':          v.last_updated.isoformat() if v.last_updated else None,
            'run_date':              v.run_date.isoformat() if v.run_date else None,
            'accession_number':      v.accession_number,
            'ai_analysis':           v.get_ai_analysis(),
            'times_featured':        v.times_featured,
            'last_featured_at':      v.last_featured_at.isoformat() if v.last_featured_at else None,
        }

    # 4. Return formatted data
    return {
        'top_5': [record_to_dict(v) for v in top_5_records],
        'featured': record_to_dict(featured_ticker)
    }
