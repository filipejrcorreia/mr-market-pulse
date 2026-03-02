"""
Module: main.py
Purpose: The main orchestrator for the Mr. Market Pulse pipeline implementing the Thin Funnel Strategy.
Execution Flow:
1. Load environment variables & Init DB.
2. Fetch all SEC tickers and filter to pure-alphabetic symbols.
3. Process tickers in batches of 100 through yfinance:
   - P/E < 20 check (fast, no SEC calls).
   - Graham math MoS > 10% check.
   - Collect all passing tickers.
   - Sleep 5 seconds between batches.
4. After all batches, sort by MoS descending, take Top 10.
5. For each Top 10: check EDGAR for new filings, then run Gemini AI deep-dive.
6. Save results to DB and generate newsletter.
"""

import itertools
import logging
import time
from datetime import datetime, timezone
import yfinance as yf
from src.config import load_environment
from src.ingestion import edgar, parser
from src.analysis import analyzer
from src.valuation import calculation, gatekeeper, ranking
from src.valuation.screener import get_all_sec_tickers
from src.valuation.selector import split_candidates
from src.models.db import (
    SessionLocal, init_db, Valuation,
    get_stored_accession, get_all_known_tickers, save_quant_snapshot,
)
from src.output import writer

# Set up basic logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

BATCH_SIZE = 100
BATCH_SLEEP_SECONDS = 5
GEMINI_TARGET        = 5   # number of SUCCESSFUL Gemini deep-dives we want per run
MAX_EDGAR_ATTEMPTS   = 30  # hard ceiling on EDGAR calls per run (cost guard)
GRAHAM_MIN_SCORE = gatekeeper.GRAHAM_PASS_SCORE
TEST_TICKER_LIMIT    = 600  # set to None to run the full universe

# Tickers always screened first, before the random universe.
# Useful for testing and for prioritising known candidates.
# Set to [] to disable.
SEED_TICKERS: list[str] = ["MFC", "PBR", "NTES"]


def yfinance_prescreen(ticker: str, aaa_yield_pct: float) -> dict | None:
    """
    Graham-scored gate: fetches yfinance info, runs the 5-criterion scoring system,
    and rejects any ticker that scores below GRAHAM_MIN_SCORE (default 6/10).
    No SEC calls are made here.
    """
    try:
        yf_info = yf.Ticker(ticker).info

        # Quick reject: no price data means yfinance doesn't know this ticker
        price = yf_info.get("currentPrice") or yf_info.get("previousClose")
        if not price:
            return None

        score, details = gatekeeper.calculate_graham_score(yf_info, aaa_yield_pct)
        if score < GRAHAM_MIN_SCORE:
            return None

        prelim_mos = gatekeeper.calculate_preliminary_mos(yf_info)
        yf_eps = yf_info.get("trailingEps") or yf_info.get("forwardEps") or 0.0

        logging.info(
            f"[{ticker}] Graham score {score:.1f}/{gatekeeper.GRAHAM_MAX_SCORE} "
            f"| MoS={prelim_mos:.1%} | {details}"
        )
        return {
            "ticker":     ticker,
            "score":      score,
            "prelim_mos": prelim_mos,
            "yf_eps":     yf_eps,
            "yf_info":    yf_info,   # kept for QuantSnapshot persistence
        }
    except Exception as e:
        logging.debug(f"[{ticker}] yfinance prescreen error: {e}")
        return None


def edgar_check_and_queue(candidate: dict, db_session) -> dict | None:
    """
    For a candidate that passed yfinance screening, check EDGAR for a new 10-K filing.
    Returns enriched dict with metadata, or None if no new filing.
    """
    ticker = candidate["ticker"]
    try:
        stored_accession = get_stored_accession(db_session, ticker)
        is_new, metadata = edgar.check_for_new_filing(ticker, stored_accession)
        if not is_new or not metadata:
            logging.info(f"[{ticker}] No new SEC filing. Skipping AI.")
            return None
        logging.info(f"[{ticker}] New SEC filing confirmed. Queued for AI deep-dive.")
        return {**candidate, "metadata": metadata}
    except Exception as e:
        logging.error(f"[{ticker}] EDGAR check failed: {e}")
        return None


def deep_analyze_ticker(ticker_info: dict, db_session) -> bool:
    """
    Fetch 10-K HTML, extract Item 7, run Gemini analysis, calculate final MoS, UPSERT DB.
    """
    ticker = ticker_info["ticker"]
    metadata = ticker_info["metadata"]
    yf_fallback_eps = ticker_info.get("yf_eps", 0.0)
    accession_number = metadata["accession_number"]
    cik = metadata["cik_padded"]

    logging.info(f"--- Initiating AI Deep Dive for {ticker} ---")
    try:
        accession_number_clean = accession_number.replace("-", "")
        primary_doc = metadata.get("primary_document") or None
        form_type = metadata.get("form_type", "10-K")
        raw_html = edgar.fetch_annual_filing_document(
            form_type, cik, accession_number_clean, accession_number,
            primary_document=primary_doc
        )
        if not raw_html:
            raise ValueError(f"Failed to fetch 10-K HTML for {ticker}")

        cleaned_text = parser.clean_html_to_text(raw_html)
        mda_text = parser.extract_mda_section(cleaned_text, form_type)
        if not mda_text:
            raise ValueError(
                f"Could not extract MD&A section for {ticker} "
                f"(form={form_type}, tried "
                f"{'Item 5' if form_type == '20-F' else 'heading-based' if form_type == '40-F' else 'Item 7'})"
            )

        metrics = analyzer.analyze_mda(
            mda_text,
            form_type=metadata.get("form_type", "10-K"),
            quant_context=ticker_info.get("yf_info", {}),
        )
        if not metrics:
            raise ValueError(f"Gemini AI failed to analyze MD&A for {ticker}")

        current_price, treasury_yield = calculation.get_market_data(ticker)
        if current_price is None:
            raise ValueError(f"Failed to fetch current stock price for {ticker}")

        # EPS for the Graham formula: yfinance is the reliable source (fetched from
        # structured data during pre-screening).  Gemini reads the MD&A narrative which
        # almost never contains explicit EPS figures, so treat it as an optional override
        # only when it returns a positive, plausible value.
        eps = yf_fallback_eps
        if metrics.eps_ttm is not None and metrics.eps_ttm > 0:
            eps = metrics.eps_ttm
            logging.info(f"[{ticker}] Using Gemini EPS: {eps} (overrides yfinance {yf_fallback_eps})")
        else:
            logging.info(f"[{ticker}] Using yfinance EPS: {eps}")

        if not eps or eps <= 0:
            raise ValueError(
                f"[{ticker}] No valid EPS available (yfinance={yf_fallback_eps}, "
                f"Gemini={metrics.eps_ttm}). Cannot calculate intrinsic value."
            )

        # Cap growth rate: 0% floor (no negative growth rewarding), 25% ceiling.
        # Gemini occasionally returns rates >1.0 (treating % as a whole number);
        # anything above 0.25 produces astronomically inflated intrinsic values.
        raw_growth = metrics.projected_growth_rate if metrics.projected_growth_rate is not None else 0.02
        growth_rate = max(0.0, min(raw_growth, 0.25))
        if raw_growth != growth_rate:
            logging.warning(
                f"[{ticker}] Growth rate clamped: {raw_growth:.4f} → {growth_rate:.4f}"
            )

        intrinsic_value = calculation.calculate_intrinsic_value(eps, growth_rate, treasury_yield)
        final_mos = calculation.calculate_margin_of_safety(intrinsic_value, current_price)

        db_record = db_session.query(Valuation).filter(Valuation.ticker == ticker).first()
        if not db_record:
            db_record = Valuation(ticker=ticker)
            db_session.add(db_record)

        yf_info = ticker_info.get("yf_info", {})

        db_record.accession_number       = accession_number
        db_record.intrinsic_value        = intrinsic_value
        db_record.current_price          = current_price
        db_record.margin_of_safety       = final_mos
        db_record.graham_score           = ticker_info.get("score")
        db_record.trailing_pe            = yf_info.get("trailingPE")
        db_record.price_to_book          = yf_info.get("priceToBook")
        db_record.book_value_per_share   = yf_info.get("bookValue")
        db_record.run_date               = datetime.now(timezone.utc)
        db_record.set_ai_analysis(metrics.model_dump())
        # New filing → clear last_featured_at so this ticker is prioritised in the next newsletter
        db_record.last_featured_at       = None

        db_session.commit()
        logging.info(f"[{ticker}] Saved! Final MoS: {final_mos:.1%}")
        return True

    except Exception as e:
        logging.error(f"Deep analysis failed for {ticker}: {e}")
        db_session.rollback()
        return False


def generate_newsletter(db_session) -> None:
    writer.write_newsletter(db_session)


if __name__ == "__main__":
    logging.info("Starting up Mr. Market Pulse...")
    load_environment()
    init_db()

    session = SessionLocal()
    try:
        # Fetch bond yield once — used for every ticker's Graham score calculation
        aaa_yield = gatekeeper.fetch_aaa_bond_yield()

        logging.info("Gathering target universe (All SEC Tickers)...")
        all_tickers = get_all_sec_tickers()
        if TEST_TICKER_LIMIT is not None:
            all_tickers = all_tickers[:TEST_TICKER_LIMIT]
            logging.info(f"TEST_TICKER_LIMIT active — capped at {TEST_TICKER_LIMIT} tickers.")

        # Prepend seed tickers so they are always screened first.
        # Deduplicate: seeds first, then universe minus any already in seeds.
        if SEED_TICKERS:
            seed_set   = set(t.upper() for t in SEED_TICKERS)
            universe   = [t for t in all_tickers if t.upper() not in seed_set]
            all_tickers = [t.upper() for t in SEED_TICKERS] + universe
            logging.info(f"SEED_TICKERS prepended: {SEED_TICKERS}")
        total = len(all_tickers)
        num_batches = (total + BATCH_SIZE - 1) // BATCH_SIZE
        logging.info(f"Loaded {total} tickers. Processing in {num_batches} batches of {BATCH_SIZE}...")

        # Phase 1: Graham-scored pre-screen in batches of 100 (yfinance only, no SEC calls)
        passed_prescreen = []
        for batch_num, i in enumerate(range(0, total, BATCH_SIZE), start=1):
            batch = all_tickers[i:i + BATCH_SIZE]
            logging.info(f"--- Batch {batch_num}/{num_batches}: tickers {i+1}-{i+len(batch)} ---")

            for ticker in batch:
                result = yfinance_prescreen(ticker, aaa_yield)
                if result:
                    passed_prescreen.append(result)
                    save_quant_snapshot(
                        session,
                        ticker=result["ticker"],
                        yf_info=result["yf_info"],
                        aaa_yield_pct=aaa_yield,
                        graham_score=result["score"],
                        prelim_mos=result["prelim_mos"],
                    )

            if i + BATCH_SIZE < total:
                logging.info(f"Batch {batch_num} done. Sleeping {BATCH_SLEEP_SECONDS}s to respect rate limits...")
                time.sleep(BATCH_SLEEP_SECONDS)

        logging.info(
            f"yfinance pre-screen complete. {len(passed_prescreen)} tickers scored "
            f">= {GRAHAM_MIN_SCORE}/{gatekeeper.GRAHAM_MAX_SCORE}."
        )

        # Phase 2: Split into primary (new to DB) and secondary (known, re-eval only on new filing)
        known_tickers = get_all_known_tickers(session)
        new_queue, known_queue = split_candidates(passed_prescreen, known_tickers)
        logging.info(
            f"Primary (new): {len(new_queue)} tickers | "
            f"Secondary (re-eval): {len(known_queue)} tickers"
        )

        # Phases 3 + 4 combined: stream through candidates (new first, then known)
        # and keep going until GEMINI_TARGET successful deep-dives or MAX_EDGAR_ATTEMPTS.
        gemini_successes  = 0
        edgar_attempts    = 0
        total_candidates  = len(new_queue) + len(known_queue)
        candidate_stream  = itertools.chain(new_queue, known_queue)

        if total_candidates < GEMINI_TARGET:
            logging.warning(
                f"Only {total_candidates} ticker(s) passed pre-screening "
                f"(need {GEMINI_TARGET} for a full newsletter). "
                f"Consider lowering GRAHAM_MIN_SCORE or expanding the ticker universe."
            )

        if total_candidates == 0:
            logging.warning("No candidates passed pre-screening. Skipping EDGAR/Gemini phase.")
        else:
            logging.info(
                f"Streaming {total_candidates} candidate(s) until {GEMINI_TARGET} successful "
                f"Gemini analyses (max {MAX_EDGAR_ATTEMPTS} EDGAR attempts)."
            )

        for candidate in candidate_stream:
            if gemini_successes >= GEMINI_TARGET:
                break
            if edgar_attempts >= MAX_EDGAR_ATTEMPTS:
                logging.warning(
                    f"Reached MAX_EDGAR_ATTEMPTS ({MAX_EDGAR_ATTEMPTS}). "
                    f"Stopping with {gemini_successes}/{GEMINI_TARGET} successes."
                )
                break

            edgar_attempts += 1
            enriched = edgar_check_and_queue(candidate, session)
            time.sleep(0.5)
            if not enriched:
                continue

            success = deep_analyze_ticker(enriched, session)
            if success:
                gemini_successes += 1
                logging.info(
                    f"Gemini success {gemini_successes}/{GEMINI_TARGET} "
                    f"({edgar_attempts} EDGAR calls so far)."
                )

        logging.info(
            f"Pipeline complete: {gemini_successes} Gemini successes "
            f"from {edgar_attempts} EDGAR attempts."
        )

        # Output
        generate_newsletter(session)

    finally:
        session.close()

    logging.info("Pipeline execution finished seamlessly.")
