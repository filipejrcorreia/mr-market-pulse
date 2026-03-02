"""
Module: writer.py
Purpose: Generate a markdown newsletter using Gemini 2.5 Flash for the deep dive.

Narrative generation is cached in NarrativeCache keyed on (ticker, accession_number).
Gemini is only called when no cache row exists for the current 10-K, avoiding redundant
API calls when the same filing is featured across multiple newsletter runs.
"""

import json
import os
import logging
from datetime import datetime, timezone
from sqlalchemy.orm import Session
from src.valuation import ranking
from src.models.db import get_narrative_cache, save_narrative_cache
from src.models.schemas import NewsletterNarrative
from src.output import email_renderer
from google import genai

GEMINI_WRITER_MODEL = "gemini-2.5-flash"


def get_gemini_client() -> genai.Client:
    """Initialize and return a google genai.Client."""
    if "GEMINI_API_KEY" not in os.environ:
        raise ValueError("GEMINI_API_KEY environment variable is missing.")
    return genai.Client()


def _build_writer_prompt(ticker: str, stock_data: dict) -> str:
    """
    Construct the Gemini Flash prompt from a combined view of quant metrics and
    AI-extracted GrahamMetrics. Returns a prompt string.
    """
    ai   = stock_data.get("ai_analysis", {})
    mos  = stock_data.get("margin_of_safety", 0)
    iv   = stock_data.get("intrinsic_value", 0)
    pe   = stock_data.get("trailing_pe")
    pb   = stock_data.get("price_to_book")
    bv   = stock_data.get("book_value_per_share")
    gs   = stock_data.get("graham_score")

    cv   = ai.get("criteria_view") or {}
    risks      = ai.get("hidden_liabilities_and_risks") or []
    sentiment  = ai.get("management_sentiment", "")
    citations  = ai.get("direct_citations") or []
    summary    = ai.get("ticker_summary", "")

    def _v(x, prefix="", suffix="", decimals=2):
        if x is None:
            return "N/A"
        try:
            return f"{prefix}{float(x):.{decimals}f}{suffix}"
        except (TypeError, ValueError):
            return str(x)

    quant_block = "\n".join([
        f"TICKER: {ticker}",
        f"Margin of Safety:       {_v(mos * 100, suffix='%', decimals=1)}",
        f"Intrinsic Value:        {_v(iv, '$')}",
        f"Trailing P/E:           {_v(pe, decimals=1)}x",
        f"Price-to-Book:          {_v(pb, decimals=2)}x",
        f"Book Value per Share:   {_v(bv, '$')}",
        (
            f"Graham Score:           {_v(gs, decimals=1)}/10  "
            f"(Benjamin Graham 5-criterion screen: "
            f"Valuation ≤16x P/E, FCF/Debt, Cash Flow vs Price, "
            f"Shareholder Yield, Net Debt/EBITDA ≤5x — "
            f"max 10.0 pts; pass threshold 8.0)"
        ),
    ])

    criteria_block = "\n".join([
        f"- Valuation:         {cv.get('valuation', 'N/A')}",
        f"- FCF & Debt:        {cv.get('fcf_and_debt', 'N/A')}",
        f"- Cash Flow vs Price:{cv.get('cash_flow_price', 'N/A')}",
        f"- Shareholder Yield: {cv.get('shareholder_yield', 'N/A')}",
        f"- Leverage:          {cv.get('leverage', 'N/A')}",
    ])

    risks_block   = "\n".join(f"- {r}" for r in risks) or "None identified."
    cites_block   = "\n".join(f'- "{c}"' for c in citations[:4]) or "None available."

    return (
        "CRITICAL INSTRUCTION: You are writing a premium value-investing newsletter. "
        "Write in third-person analytical voice — never use 'I', 'we', 'our', 'my', 'us', or 'ours'. "
        "Speak directly about the company and its financials. "
        "NEVER write phrases like 'the provided data', 'the filing', 'the analysis', "
        "'the document', 'the text', 'the MD&A', or any reference to a data source. "
        "If a metric is N/A, simply omit it rather than noting its absence.\n\n"
        f"COMPANY SNAPSHOT\n{quant_block}\n\n"
        f"Summary: {summary}\n\n"
        f"GRAHAM CRITERIA ASSESSMENT\n{criteria_block}\n\n"
        f"KEY RISKS\n{risks_block}\n\n"
        f"MANAGEMENT TONE\n{sentiment}\n\n"
        f"MANAGEMENT QUOTATIONS\n{cites_block}\n\n"
        f"Using ALL the data above, populate the NewsletterNarrative schema for {ticker}. "
        "Use specific numbers when available. Be concrete, not generic."
    )


def generate_narrative(
    ticker: str,
    stock_data: dict,
    accession_number: str,
    db_session: Session,
) -> NewsletterNarrative:
    """
    Return a NewsletterNarrative for the given ticker.
    Checks NarrativeCache first; calls Gemini Flash only on a cache miss (new filing).
    """
    # ── Cache hit ──────────────────────────────────────────────────────────────
    cached = get_narrative_cache(db_session, ticker, accession_number)
    if cached and cached.narrative_json:
        logging.info(f"[{ticker}] Narrative cache hit — skipping Gemini.")
        try:
            return NewsletterNarrative.model_validate_json(cached.narrative_json)
        except Exception:
            pass  # corrupt cache — fall through to regenerate

    # ── Cache miss: call Gemini Flash with structured output ───────────────────
    logging.info(f"[{ticker}] Narrative cache miss — calling Gemini Flash...")
    client  = get_gemini_client()
    prompt  = _build_writer_prompt(ticker, stock_data)

    _FALLBACK = NewsletterNarrative(
        why="Analysis unavailable.",
        watch_out="Analysis unavailable.",
        additional_sections=[],
        context="Analysis unavailable.",
        the_good="Analysis unavailable.",
        the_bad="Analysis unavailable.",
    )

    try:
        response = client.models.generate_content(
            model=GEMINI_WRITER_MODEL,
            contents=prompt,
            config={
                "response_mime_type": "application/json",
                "response_schema": NewsletterNarrative,
            },
        )
        narrative = NewsletterNarrative.model_validate_json(response.text)
    except Exception as e:
        logging.error(f"[{ticker}] Gemini narrative generation failed: {e}")
        narrative = _FALLBACK

    # ── Persist to cache ───────────────────────────────────────────────────────
    save_narrative_cache(
        db_session, ticker, accession_number,
        narrative_dict=narrative.model_dump(),
        model_used=GEMINI_WRITER_MODEL,
    )
    return narrative


# ── Keep old name as an alias so any existing import/test doesn't break ───────
generate_deep_dive_with_gemini = generate_narrative


def _fmt_pe(pe) -> str:
    if pe is None:
        return "N/A"
    try:
        return f"{float(pe):.1f}x"
    except (TypeError, ValueError):
        return "N/A"


def _fmt_bv(bv) -> str:
    if bv is None:
        return "N/A"
    try:
        return f"${float(bv):.2f}"
    except (TypeError, ValueError):
        return "N/A"


def write_newsletter(db_session: Session, output_file: str = "weekly_report.md") -> None:
    """
    Fetches top-5 stocks and featured stock, generates (or loads from cache) a deep dive
    using Gemini 2.5 Flash, and writes the final markdown to output_file and an
    email-ready HTML file to weekly_report.html.
    """
    content  = ranking.get_newsletter_content(db_session)
    top_5    = content.get("top_5", [])
    featured = content.get("featured")

    if not top_5:
        logging.info("No stocks have been valued enough to generate a report yet.")
        return

    # Collect all rendered narratives so we can pass them to the HTML renderer too
    narratives: dict = {}

    md_lines = ["# Mr. Market Pulse - Weekly Newsletter\n"]

    # ── Featured Deep Dive ────────────────────────────────────────────────────
    if featured:
        ticker           = featured["ticker"]
        mos              = featured.get("margin_of_safety", 0)
        iv               = featured.get("intrinsic_value", 0)
        pe               = featured.get("trailing_pe")
        bv               = featured.get("book_value_per_share")
        graham_score     = featured.get("graham_score")
        accession_number = featured.get("accession_number", "")

        score_str = f"{graham_score:.1f}" if graham_score is not None else "N/A"

        md_lines.append(f"## Featured Deep Dive: **{ticker}**")
        md_lines.append(f"- **Margin of Safety:** {mos*100:.1f}%")
        md_lines.append(f"- **Intrinsic Value:** ${iv:.2f}")
        md_lines.append(f"- **P/E Ratio:** {_fmt_pe(pe)}")
        md_lines.append(f"- **Book Value per Share:** {_fmt_bv(bv)}")
        md_lines.append(
            f"- **Graham Score:** {score_str}/10 "
            f"_(5 criteria: Valuation, FCF/Debt, Cash Flow vs Price, "
            f"Shareholder Yield, Leverage — pass ≥8.0)_\n"
        )

        narrative = generate_narrative(ticker, featured, accession_number, db_session)
        narratives[ticker] = narrative

        ticker_summary = featured.get("ai_analysis", {}).get("ticker_summary", "")
        if ticker_summary:
            md_lines.append(f"{ticker_summary}\n")

        md_lines.append("### Why")
        md_lines.append(f"{narrative.why}\n")
        md_lines.append("### Watch Out")
        md_lines.append(f"{narrative.watch_out}\n")

        for sect in narrative.additional_sections or []:
            md_lines.append(f"### {sect.title}")
            md_lines.append(f"{sect.content}\n")

        md_lines.append("---\n")

    # ── Other opportunities (exclude the featured ticker) ─────────────────────
    featured_ticker = featured["ticker"] if featured else None
    md_lines.append("## Other Value Opportunities to Watch\n")

    for i, stock in enumerate(top_5, 1):
        sticker          = stock["ticker"]
        if sticker == featured_ticker:
            continue
        mos              = stock.get("margin_of_safety", 0)
        iv               = stock.get("intrinsic_value", 0)
        pe               = stock.get("trailing_pe")
        bv               = stock.get("book_value_per_share")
        score            = stock.get("graham_score")
        accession_number = stock.get("accession_number", "")

        score_str = f"{score:.1f}" if score is not None else "N/A"

        md_lines.append(f"### **{sticker}**")
        md_lines.append(f"- **Margin of Safety:** {mos*100:.1f}%")
        md_lines.append(f"- **Intrinsic Value:** ${iv:.2f}")
        md_lines.append(f"- **P/E Ratio:** {_fmt_pe(pe)}")
        md_lines.append(f"- **Book Value per Share:** {_fmt_bv(bv)}")
        md_lines.append(f"- **Graham Score:** {score_str}/10\n")

        narrative = generate_narrative(sticker, stock, accession_number, db_session)
        narratives[sticker] = narrative

        md_lines.append(narrative.context)
        md_lines.append("")
        md_lines.append(f"**The Good:** {narrative.the_good}")
        md_lines.append(f"**The Bad:** {narrative.the_bad}")
        md_lines.append("\n---")

    # ── Write markdown ────────────────────────────────────────────────────────
    with open(output_file, "w", encoding="utf-8") as f:
        f.write("\n".join(md_lines))
    logging.info(f"Newsletter markdown generated: {output_file}")

    # ── Write HTML email ──────────────────────────────────────────────────────
    html_file = output_file.replace(".md", ".html")
    html_content = email_renderer.render_html(
        content=content,
        narratives=narratives,
        run_date=datetime.now(timezone.utc),
    )
    with open(html_file, "w", encoding="utf-8") as f:
        f.write(html_content)
    logging.info(f"Newsletter HTML email generated: {html_file}")
