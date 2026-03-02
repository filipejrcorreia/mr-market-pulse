"""
Module: email_renderer.py
Purpose: Render the newsletter data as a fully-styled, email-client-safe HTML document.

Design constraints
──────────────────
- All styles are inline (Gmail / Outlook strip <style> blocks).
- Table-based outer container for broad client compatibility.
- No JavaScript, no external resources, no web fonts beyond system stack.
- Max-width 600 px centred column.

Palette
───────
  Navy    #1a2332   header / section labels
  Gold    #c9a84c   brand accent / badge borders
  Green   #00875a   positive metric / "The Good"
  Red     #c0392b   warning / "The Bad"
  Slate   #2d3748   body text
  Muted   #6b7280   secondary text
  BG      #f0f2f5   page background
  Card    #ffffff   card background
"""

from __future__ import annotations

import html
from datetime import datetime, timezone
from typing import Optional

# ── Palette & reusable style constants ────────────────────────────────────────
_NAVY   = "#1a2332"
_GOLD   = "#c9a84c"
_GREEN  = "#00875a"
_RED    = "#c0392b"
_SLATE  = "#2d3748"
_MUTED  = "#6b7280"
_BG     = "#f0f2f5"
_CARD   = "#ffffff"
_BORDER = "#e2e8f0"

_FONT   = "font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;"


# ── Helpers ───────────────────────────────────────────────────────────────────

def _e(s: object) -> str:
    """HTML-escape a value, turning None into an empty string."""
    return html.escape(str(s)) if s is not None else ""


def _mos_color(mos: float | None) -> str:
    """Return green for positive MoS, red for negative."""
    if mos is None:
        return _MUTED
    return _GREEN if mos >= 0 else _RED


def _badge(label: str, value: str, color: str = _NAVY) -> str:
    """Inline metric badge:  LABEL · value"""
    return (
        f'<td style="padding:4px 8px;white-space:nowrap;">'
        f'<span style="{_FONT}font-size:11px;font-weight:600;color:{_MUTED};'
        f'text-transform:uppercase;letter-spacing:.05em;">{_e(label)}</span>&nbsp;'
        f'<span style="{_FONT}font-size:13px;font-weight:700;color:{color};">{_e(value)}</span>'
        f'</td>'
    )


def _metric_row(metrics: list[tuple[str, str, str]]) -> str:
    """
    Render a horizontal strip of metric badges.
    ``metrics`` is a list of (label, value, color) tuples.
    """
    cells = "".join(_badge(lbl, val, col) for lbl, val, col in metrics)
    return (
        f'<table cellpadding="0" cellspacing="0" border="0" '
        f'style="border-collapse:collapse;margin:12px 0 0;">'
        f'<tr>{cells}</tr>'
        f'</table>'
    )


def _section_pill(text: str) -> str:
    return (
        f'<span style="{_FONT}display:inline-block;padding:3px 10px;'
        f'background:{_NAVY};color:#fff;font-size:11px;font-weight:700;'
        f'letter-spacing:.08em;text-transform:uppercase;border-radius:3px;">'
        f'{_e(text)}</span>'
    )


def _h3(text: str) -> str:
    return (
        f'<p style="{_FONT}margin:20px 0 6px;font-size:13px;font-weight:700;'
        f'color:{_NAVY};text-transform:uppercase;letter-spacing:.07em;">'
        f'{_e(text)}</p>'
    )


def _p(text: str, muted: bool = False, italic: bool = False) -> str:
    style = (
        f'{_FONT}margin:0 0 12px;font-size:15px;line-height:1.65;'
        f'color:{"#6b7280" if muted else _SLATE};'
        f'{"font-style:italic;" if italic else ""}'
    )
    return f'<p style="{style}">{_e(text)}</p>'


def _divider() -> str:
    return (
        f'<table cellpadding="0" cellspacing="0" border="0" width="100%"'
        f' style="margin:28px 0;">'
        f'<tr><td style="border-top:1px solid {_BORDER};font-size:0;line-height:0;">&nbsp;</td></tr>'
        f'</table>'
    )


def _card(inner_html: str, padding: str = "28px 32px") -> str:
    return (
        f'<table cellpadding="0" cellspacing="0" border="0" width="100%"'
        f' style="border-collapse:collapse;background:{_CARD};'
        f'border:1px solid {_BORDER};border-radius:6px;margin-bottom:16px;">'
        f'<tr><td style="padding:{padding};">{inner_html}</td></tr>'
        f'</table>'
    )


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


def _fmt_mos(mos) -> str:
    if mos is None:
        return "N/A"
    try:
        return f"{float(mos) * 100:+.1f}%"
    except (TypeError, ValueError):
        return "N/A"


# ── Metrics legend ──────────────────────────────────────────────────────────

def _metrics_legend() -> str:
    """
    Compact one-off legend card explaining MoS and Graham Score.
    Rendered once per email, just before the featured section.
    """
    entries = [
        (
            "Margin of Safety (MoS)",
            "How far the current price sits below the estimated intrinsic value. "
            "A positive MoS (green) means the stock appears undervalued relative to "
            "the Benjamin Graham formula; negative (red) means it is trading above "
            "the model's fair value estimate.",
        ),
        (
            "Graham Score",
            "A 0\u201310 screen based on five Benjamin Graham criteria: "
            "Valuation (P/E \u226416\u00d7), Free Cash Flow vs Debt, "
            "Operating Cash Flow vs Price, Shareholder Yield, "
            "and Net Debt/EBITDA \u22645\u00d7. "
            "Each criterion contributes 2 points. "
            "Scores \u2265\u20098.0 pass the pre-screen.",
        ),
    ]
    rows = ""
    for i, (term, definition) in enumerate(entries):
        border_top = f"border-top:1px solid {_BORDER};" if i > 0 else ""
        rows += (
            f'<tr>'
            f'  <td style="padding:10px 0;{border_top}vertical-align:top;">'
            f'    <p style="{_FONT}margin:0 0 2px;font-size:12px;font-weight:700;'
            f'color:{_NAVY};">{_e(term)}</p>'
            f'    <p style="{_FONT}margin:0;font-size:12px;line-height:1.55;'
            f'color:{_MUTED};">{_e(definition)}</p>'
            f'  </td>'
            f'</tr>'
        )
    inner = (
        f'<p style="{_FONT}margin:0 0 10px;font-size:11px;font-weight:700;'
        f'color:{_GOLD};text-transform:uppercase;letter-spacing:.08em;">'
        f'How to read this newsletter</p>'
        f'<table cellpadding="0" cellspacing="0" border="0" width="100%">'
        f'{rows}'
        f'</table>'
    )
    return (
        f'<table cellpadding="0" cellspacing="0" border="0" width="100%"'
        f' style="border-collapse:collapse;background:#f8f6ef;'
        f'border:1px solid {_GOLD};border-radius:6px;margin-bottom:24px;">'
        f'<tr><td style="padding:16px 20px;">{inner}</td></tr>'
        f'</table>'
    )


# ── Section builders ──────────────────────────────────────────────────────────

def _build_featured_section(featured: dict, narrative) -> str:
    ticker   = featured["ticker"]
    mos      = featured.get("margin_of_safety")
    iv       = featured.get("intrinsic_value")
    pe       = featured.get("trailing_pe")
    bv       = featured.get("book_value_per_share")
    gs       = featured.get("graham_score")
    summary  = featured.get("ai_analysis", {}).get("ticker_summary", "")

    gs_str  = f"{gs:.1f}/10" if gs is not None else "N/A"
    iv_str  = f"${float(iv):.2f}" if iv is not None else "N/A"

    metrics = _metric_row([
        ("MoS",          _fmt_mos(mos),  _mos_color(mos)),
        ("Intrinsic Val",iv_str,         _NAVY),
        ("P/E",          _fmt_pe(pe),    _NAVY),
        ("Book Val/Sh",  _fmt_bv(bv),    _NAVY),
        ("Graham Score", gs_str,         _GOLD),
    ])

    # Header bar
    header = (
        f'<table cellpadding="0" cellspacing="0" border="0" width="100%"'
        f' style="background:{_NAVY};border-radius:6px 6px 0 0;margin-bottom:0;">'
        f'<tr>'
        f'  <td style="padding:18px 28px 14px;">'
        f'    <p style="{_FONT}margin:0 0 2px;font-size:11px;font-weight:700;'
        f'color:{_GOLD};letter-spacing:.1em;text-transform:uppercase;">Featured Deep Dive</p>'
        f'    <p style="{_FONT}margin:0;font-size:28px;font-weight:800;color:#fff;'
        f'letter-spacing:-.3px;">{_e(ticker)}</p>'
        f'  </td>'
        f'</tr>'
        f'</table>'
    )

    # Body
    body_parts = [metrics]

    if summary:
        body_parts.append(
            f'<p style="{_FONT}margin:16px 0 0;font-size:14px;line-height:1.6;'
            f'color:{_MUTED};font-style:italic;">{_e(summary)}</p>'
        )

    body_parts.append(_h3("Why"))
    body_parts.append(_p(narrative.why))
    body_parts.append(_h3("Watch Out"))
    body_parts.append(_p(narrative.watch_out))

    for sect in (narrative.additional_sections or []):
        body_parts.append(_h3(sect.title))
        body_parts.append(_p(sect.content))

    body_html = "".join(body_parts)

    body_block = (
        f'<table cellpadding="0" cellspacing="0" border="0" width="100%"'
        f' style="background:{_CARD};border:1px solid {_BORDER};'
        f'border-top:none;border-radius:0 0 6px 6px;margin-bottom:24px;">'
        f'<tr><td style="padding:20px 28px 24px;">{body_html}</td></tr>'
        f'</table>'
    )

    return header + body_block


def _build_other_card(stock: dict, narrative) -> str:
    ticker = stock["ticker"]
    mos    = stock.get("margin_of_safety")
    iv     = stock.get("intrinsic_value")
    pe     = stock.get("trailing_pe")
    bv     = stock.get("book_value_per_share")
    gs     = stock.get("graham_score")

    gs_str = f"{gs:.1f}/10" if gs is not None else "N/A"
    iv_str = f"${float(iv):.2f}" if iv is not None else "N/A"

    metrics = _metric_row([
        ("MoS",          _fmt_mos(mos),  _mos_color(mos)),
        ("Intrinsic Val",iv_str,         _NAVY),
        ("P/E",          _fmt_pe(pe),    _NAVY),
        ("Graham Score", gs_str,         _GOLD),
    ])

    # The Good / The Bad row
    good_bad = (
        f'<table cellpadding="0" cellspacing="0" border="0" width="100%"'
        f' style="border-collapse:collapse;margin-top:16px;">'
        f'<tr valign="top">'
        f'  <td width="50%" style="padding-right:10px;">'
        f'    <p style="{_FONT}margin:0 0 4px;font-size:11px;font-weight:700;'
        f'color:{_GREEN};text-transform:uppercase;letter-spacing:.07em;">▲ The Good</p>'
        f'    <p style="{_FONT}margin:0;font-size:13px;line-height:1.55;color:{_SLATE};">'
        f'{_e(narrative.the_good)}</p>'
        f'  </td>'
        f'  <td width="50%" style="padding-left:10px;border-left:1px solid {_BORDER};">'
        f'    <p style="{_FONT}margin:0 0 4px;font-size:11px;font-weight:700;'
        f'color:{_RED};text-transform:uppercase;letter-spacing:.07em;">▼ The Bad</p>'
        f'    <p style="{_FONT}margin:0;font-size:13px;line-height:1.55;color:{_SLATE};">'
        f'{_e(narrative.the_bad)}</p>'
        f'  </td>'
        f'</tr>'
        f'</table>'
    )

    context_html = (
        f'<p style="{_FONT}margin:12px 0 0;font-size:13px;line-height:1.6;'
        f'color:{_MUTED};">{_e(narrative.context)}</p>'
        if narrative.context else ""
    )

    inner = (
        f'<p style="{_FONT}margin:0 0 2px;font-size:20px;font-weight:800;'
        f'color:{_NAVY};">{_e(ticker)}</p>'
        + metrics
        + context_html
        + good_bad
    )
    return _card(inner, padding="20px 24px")


# ── Main renderer ─────────────────────────────────────────────────────────────

def render_html(
    content: dict,
    narratives: dict,          # {ticker: NewsletterNarrative}
    run_date: Optional[datetime] = None,
) -> str:
    """
    Render the full newsletter as an email-safe HTML string.

    Parameters
    ----------
    content:   return value of ``ranking.get_newsletter_content()``
    narratives: dict mapping ticker → ``NewsletterNarrative`` instance
    run_date:  timestamp shown in the header; defaults to now
    """
    top_5    = content.get("top_5", [])
    featured = content.get("featured")

    if run_date is None:
        run_date = datetime.now(timezone.utc)
    date_str = run_date.strftime("%B %-d, %Y")

    # ── Header ────────────────────────────────────────────────────────────────
    header_html = (
        f'<table cellpadding="0" cellspacing="0" border="0" width="100%"'
        f' style="background:{_NAVY};border-radius:6px 6px 0 0;">'
        f'<tr>'
        f'  <td style="padding:32px 32px 24px;">'
        f'    <p style="{_FONT}margin:0;font-size:24px;font-weight:900;'
        f'color:#ffffff;letter-spacing:-.4px;">'
        f'      <span style="color:{_GOLD};">Mr.</span> Market Pulse'
        f'    </p>'
        f'    <p style="{_FONT}margin:6px 0 0;font-size:13px;color:#a0aec0;'
        f'letter-spacing:.03em;">Value Investing Newsletter &nbsp;·&nbsp; {_e(date_str)}</p>'
        f'  </td>'
        f'</tr>'
        f'</table>'
    )

    # ── Body sections ─────────────────────────────────────────────────────────
    body_parts: list[str] = []

    # Metrics legend — shown once at the top so readers understand MoS & Graham Score
    body_parts.append(_metrics_legend())

    if featured:
        featured_ticker = featured["ticker"]
        body_parts.append(
            _build_featured_section(featured, narratives[featured_ticker])
        )
    else:
        featured_ticker = None

    # Other opportunities
    others = [s for s in top_5 if s["ticker"] != featured_ticker]
    if others:
        body_parts.append(
            f'<p style="{_FONT}margin:8px 0 16px;font-size:18px;font-weight:800;'
            f'color:{_NAVY};">Other Value Opportunities</p>'
        )
        for stock in others:
            sticker = stock["ticker"]
            body_parts.append(_build_other_card(stock, narratives[sticker]))

    # ── Footer ────────────────────────────────────────────────────────────────
    footer_html = (
        f'<table cellpadding="0" cellspacing="0" border="0" width="100%"'
        f' style="margin-top:12px;">'
        f'<tr><td style="padding:24px 0 8px;border-top:1px solid {_BORDER};">'
        f'  <p style="{_FONT}margin:0;font-size:11px;line-height:1.6;color:{_MUTED};">'
        f'    <strong>Disclaimer:</strong> Mr. Market Pulse is for informational purposes only '
        f'and does not constitute financial advice. All valuations are based on a simplified '
        f'Benjamin Graham model and may not reflect current market conditions. '
        f'Past performance is not indicative of future results. Always do your own research.'
        f'  </p>'
        f'</td></tr>'
        f'</table>'
    )

    body_html = "\n".join(body_parts)

    # ── Outer wrapper ─────────────────────────────────────────────────────────
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="X-UA-Compatible" content="IE=edge">
<title>Mr. Market Pulse</title>
</head>
<body style="margin:0;padding:0;background:{_BG};{_FONT}">
<table cellpadding="0" cellspacing="0" border="0" width="100%"
  style="background:{_BG};padding:32px 16px;">
  <tr>
    <td align="center">
      <table cellpadding="0" cellspacing="0" border="0" width="600"
        style="max-width:600px;width:100%;">
        <tr><td>
          {header_html}
          <table cellpadding="0" cellspacing="0" border="0" width="100%"
            style="background:{_CARD};border:1px solid {_BORDER};
                   border-top:none;border-radius:0 0 6px 6px;">
            <tr><td style="padding:28px 32px;">
              {body_html}
              {footer_html}
            </td></tr>
          </table>
        </td></tr>
      </table>
    </td>
  </tr>
</table>
</body>
</html>"""
