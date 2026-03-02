"""
Module: schemas.py
Purpose: Define the strict data contracts for LLM extraction and structured output.
Rules:
1. Use Pydantic BaseModel.
2. The 'Field' descriptions are critical — they act as the actual prompt instructions
   for the LLM's structured output mode (response_schema).
"""

from pydantic import BaseModel, Field
from typing import List, Optional


# ── Prompt 1: Gemini 2.5 Pro — 10-K Item 7 extraction ────────────────────────
class GrahamCriteriaView(BaseModel):
    """
    Gemini's qualitative assessment of each of the five Benjamin Graham screening
    criteria as evidenced by the 10-K MD&A text.
    Each field should be 1-2 sentences drawn directly from the filing.
    """
    valuation: str = Field(
        description=(
            "What the 10-K reveals about earnings quality, P/E context, or whether "
            "the stock appears cheap or expensive relative to stated earnings."
        )
    )
    fcf_and_debt: str = Field(
        description=(
            "Assessment of free cash flow generation and total debt levels as "
            "described or implied in the MD&A."
        )
    )
    cash_flow_price: str = Field(
        description=(
            "Commentary on operating cash flow trends and whether the business "
            "generates sufficient cash relative to its scale."
        )
    )
    shareholder_yield: str = Field(
        description=(
            "What the 10-K states about dividends, share buybacks, or capital "
            "return policy. Note if no return to shareholders is mentioned."
        )
    )
    leverage: str = Field(
        description=(
            "Assessment of net debt position, EBITDA trajectory, and leverage "
            "risk as discussed in the MD&A."
        )
    )


class GrahamMetrics(BaseModel):
    """
    Quantitative and qualitative metrics extracted from a 10-K Item 7 (MD&A) filing.
    Used as the response_schema for the Gemini Pro structured-output call.
    """
    ticker_summary: str = Field(
        description=(
            "2-3 sentence factual summary of what this company does and its current "
            "financial position based solely on the 10-K text. No opinions — facts only."
        )
    )
    eps_ttm: Optional[float] = Field(
        default=None,
        description=(
            "Trailing 12-month Earnings Per Share ONLY if management explicitly states "
            "the exact EPS figure in the MD&A text. This is rare — do NOT infer or "
            "calculate it. Return null if not directly stated."
        )
    )
    projected_growth_rate: Optional[float] = Field(
        default=None,
        description=(
            "Any forward-looking growth rate percentage explicitly mentioned by management, "
            "formatted as a decimal (e.g., 0.05 for 5%). Return null if omitted."
        )
    )
    criteria_view: GrahamCriteriaView = Field(
        description=(
            "Gemini's qualitative read on each of the five Benjamin Graham screening "
            "criteria as evidenced by this 10-K filing."
        )
    )
    hidden_liabilities_and_risks: List[str] = Field(
        description=(
            "A list of severe risks, pending lawsuits, or off-balance-sheet debts mentioned "
            "in the MD&A that could impact the margin of safety."
        )
    )
    management_sentiment: str = Field(
        description=(
            "A 2-sentence summary of management's tone regarding economic headwinds. "
            "Are they defensive, overly optimistic, or realistic?"
        )
    )
    direct_citations: List[str] = Field(
        description=(
            "Mandatory. Verbatim quotes from the text that justify the extracted liabilities "
            "and sentiment. Used for human verification."
        )
    )


# ── Prompt 2: Gemini 2.5 Flash — Newsletter deep-dive writer ─────────────────
class AdditionalSection(BaseModel):
    """
    An optional extra insight section for the featured deep-dive, based on notable
    filing content (e.g. capital allocation, geographic risk, regulatory exposure).
    Only include if the content genuinely adds investor value — do not pad.
    """
    title: str = Field(
        description=(
            "Short section title (3-6 words). Examples: 'Capital Allocation', "
            "'Geographic Exposure', 'Regulatory Tailwinds'. No generic headings."
        )
    )
    content: str = Field(
        description="1-3 sentences of substantive analytical content for this section."
    )


class NewsletterNarrative(BaseModel):
    """
    Full narrative output for both the Featured Deep Dive and the Top 5 list.
    All fields must be populated  as a direct analyst voice — never reference
    'the provided text', 'the filing', 'the AI analysis', or any data source.
    Write as if you are a financial analyst reporting on the company directly.
    """
    why: str = Field(
        description=(
            "Featured — 'Why' (Value case): Why this company presents a potential "
            "value opportunity. Cite specific numbers (P/E, MoS, FCF, dividend yield). "
            "2-4 sentences. No section header. No meta-references to data sources."
        )
    )
    watch_out: str = Field(
        description=(
            "Featured — 'Watch Out' (Risks): The most material risks, liabilities, or "
            "management concerns an investor must weigh. Specific and factual. "
            "2-4 sentences. No section header."
        )
    )
    additional_sections: List[AdditionalSection] = Field(
        default=[],
        description=(
            "Featured — 0 to 2 optional extra insight sections worth highlighting from the "
            "filing (e.g. 'Capital Allocation', 'Geographic Risk', 'Debt Maturity Profile'). "
            "Only include sections with genuinely material content. Leave empty if nothing "
            "else is worth featuring."
        )
    )
    context: str = Field(
        description=(
            "Top-5 — 2 sentences: what this company does and its current financial situation. "
            "Factual and concise. No opinions."
        )
    )
    the_good: str = Field(
        description=(
            "Top-5 — 1 sentence: the single most compelling reason this is a value opportunity."
        )
    )
    the_bad: str = Field(
        description=(
            "Top-5 — 1 sentence: the single most significant risk or concern."
        )
    )
