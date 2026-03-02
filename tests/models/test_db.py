"""
Tests for src/models/db.py

Covers the new helpers introduced alongside QuantSnapshot and NarrativeCache:
- save_quant_snapshot  — inserts a row, fails silently on error
- get_narrative_cache  — returns None on miss, row on hit
- save_narrative_cache — inserts on first call, upserts on second
- get_all_known_tickers — returns only tickers present in Valuation
- get_stored_accession  — returns None vs stored value
"""

import unittest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.models.db import (
    Base,
    Valuation,
    QuantSnapshot,
    NarrativeCache,
    init_db,
    get_stored_accession,
    get_all_known_tickers,
    save_quant_snapshot,
    get_narrative_cache,
    save_narrative_cache,
)


def _make_session():
    """Create an in-memory SQLite DB and return a fresh session."""
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    return Session()


class TestGetStoredAccession(unittest.TestCase):
    def setUp(self):
        self.session = _make_session()

    def tearDown(self):
        self.session.close()

    def test_returns_none_for_unknown_ticker(self):
        self.assertIsNone(get_stored_accession(self.session, "AAPL"))

    def test_returns_accession_when_present(self):
        v = Valuation(ticker="MSFT", accession_number="0000789019-24-000001")
        self.session.add(v)
        self.session.commit()
        result = get_stored_accession(self.session, "MSFT")
        self.assertEqual(result, "0000789019-24-000001")


class TestGetAllKnownTickers(unittest.TestCase):
    def setUp(self):
        self.session = _make_session()

    def tearDown(self):
        self.session.close()

    def test_empty_db_returns_empty_set(self):
        self.assertEqual(get_all_known_tickers(self.session), set())

    def test_returns_all_tickers(self):
        for t in ["AAPL", "GOOG", "MSFT"]:
            self.session.add(Valuation(ticker=t))
        self.session.commit()
        known = get_all_known_tickers(self.session)
        self.assertEqual(known, {"AAPL", "GOOG", "MSFT"})


class TestSaveQuantSnapshot(unittest.TestCase):
    def setUp(self):
        self.session = _make_session()

    def tearDown(self):
        self.session.close()

    def _sample_yf_info(self):
        return {
            "currentPrice": 150.0,
            "trailingPE": 14.5,
            "forwardPE": 13.0,
            "priceToBook": 1.2,
            "trailingEps": 10.34,
            "forwardEps": 11.0,
            "freeCashflow": 2_000_000,
            "operatingCashflow": 3_000_000,
            "totalDebt": 500_000,
            "totalCash": 200_000,
            "ebitda": 1_000_000,
            "sharesOutstanding": 5_000_000,
            "dividendYield": 0.03,
            "sector": "Healthcare",
            "industry": "Biotechnology",
        }

    def test_inserts_row_with_correct_values(self):
        save_quant_snapshot(self.session, "JNJ", self._sample_yf_info(),
                            aaa_yield_pct=4.5, graham_score=8, prelim_mos=0.22)
        rows = self.session.query(QuantSnapshot).filter_by(ticker="JNJ").all()
        self.assertEqual(len(rows), 1)
        snap = rows[0]
        self.assertEqual(snap.graham_score, 8)
        self.assertAlmostEqual(snap.prelim_mos, 0.22)
        self.assertEqual(snap.sector, "Healthcare")

    def test_multiple_runs_create_multiple_rows(self):
        """History is preserved — each run inserts, never upserts."""
        for _ in range(3):
            save_quant_snapshot(self.session, "COST", self._sample_yf_info(),
                                aaa_yield_pct=4.5, graham_score=6, prelim_mos=0.15)
        count = self.session.query(QuantSnapshot).filter_by(ticker="COST").count()
        self.assertEqual(count, 3)

    def test_does_not_raise_on_missing_fields(self):
        """Partial yf_info (many Nones) must not crash the pipeline."""
        save_quant_snapshot(self.session, "XYZ", {}, aaa_yield_pct=5.0,
                            graham_score=0, prelim_mos=0.0)
        snap = self.session.query(QuantSnapshot).filter_by(ticker="XYZ").first()
        self.assertIsNotNone(snap)
        self.assertIsNone(snap.trailing_pe)


class TestNarrativeCache(unittest.TestCase):
    def setUp(self):
        self.session = _make_session()

    def tearDown(self):
        self.session.close()

    def test_cache_miss_returns_none(self):
        result = get_narrative_cache(self.session, "AAPL", "acc-001")
        self.assertIsNone(result)

    def test_save_then_retrieve(self):
        save_narrative_cache(
            self.session, "AAPL", "acc-001",
            narrative_dict={"why": "Strong FCF.", "watch_out": "Tariff risk.",
                            "additional_sections": [], "context": "ctx",
                            "the_good": "good", "the_bad": "bad"},
        )
        cached = get_narrative_cache(self.session, "AAPL", "acc-001")
        self.assertIsNotNone(cached)
        import json
        data = json.loads(cached.narrative_json)
        self.assertEqual(data["why"], "Strong FCF.")
        self.assertEqual(data["watch_out"], "Tariff risk.")
        self.assertEqual(cached.model_used, "gemini-2.5-flash")

    def test_upsert_updates_existing_row(self):
        """Second save on same (ticker, accession) must update, not insert duplicate."""
        _nd = lambda v: {"why": v, "watch_out": v, "additional_sections": [],
                         "context": v, "the_good": v, "the_bad": v}
        save_narrative_cache(self.session, "AAPL", "acc-001", narrative_dict=_nd("v1"))
        save_narrative_cache(self.session, "AAPL", "acc-001", narrative_dict=_nd("v2"))
        count = self.session.query(NarrativeCache).filter_by(
            ticker="AAPL", accession_number="acc-001"
        ).count()
        self.assertEqual(count, 1)
        cached = get_narrative_cache(self.session, "AAPL", "acc-001")
        import json
        data = json.loads(cached.narrative_json)
        self.assertEqual(data["why"], "v2")

    def test_different_accession_creates_new_row(self):
        """Each unique accession number (i.e. new 10-K) gets its own cache entry."""
        _nd = lambda v: {"why": v, "watch_out": v, "additional_sections": [],
                         "context": v, "the_good": v, "the_bad": v}
        save_narrative_cache(self.session, "AAPL", "acc-001", narrative_dict=_nd("v1"))
        save_narrative_cache(self.session, "AAPL", "acc-002", narrative_dict=_nd("v2"))
        count = self.session.query(NarrativeCache).filter_by(ticker="AAPL").count()
        self.assertEqual(count, 2)


if __name__ == "__main__":
    unittest.main()
