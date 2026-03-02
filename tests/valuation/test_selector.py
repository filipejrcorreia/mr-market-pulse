"""
Tests for src/valuation/selector.py

Covers split_candidates():
- Correct routing into new_queue vs known_queue
- Within-queue ordering (score desc → prelim_mos desc)
- Empty inputs and edge cases
- Known tickers do NOT appear in new_queue (and vice versa)
- Primary (new) queue exhausted before secondary (known) is touched
"""

import unittest
from src.valuation.selector import split_candidates


def _c(ticker: str, score: int, prelim_mos: float = 0.20) -> dict:
    """Shorthand factory for a candidate dict."""
    return {"ticker": ticker, "score": score, "prelim_mos": prelim_mos,
            "yf_eps": 1.0, "yf_info": {}}


class TestSplitCandidates(unittest.TestCase):

    # ── Basic routing ──────────────────────────────────────────────────────────
    def test_new_ticker_goes_to_new_queue(self):
        pool, _ = split_candidates([_c("AAPL", score=8)], known_tickers=set())
        self.assertEqual(len(pool), 1)
        self.assertEqual(pool[0]["ticker"], "AAPL")

    def test_known_ticker_goes_to_known_queue(self):
        _, reeval = split_candidates([_c("AAPL", score=8)], known_tickers={"AAPL"})
        self.assertEqual(len(reeval), 1)
        self.assertEqual(reeval[0]["ticker"], "AAPL")

    def test_mixed_set_splits_correctly(self):
        candidates = [_c("NEW1", 9), _c("KNOWN1", 8), _c("NEW2", 7), _c("KNOWN2", 6)]
        known = {"KNOWN1", "KNOWN2"}
        new_q, known_q = split_candidates(candidates, known)
        new_tickers   = {c["ticker"] for c in new_q}
        known_tickers_set = {c["ticker"] for c in known_q}
        self.assertEqual(new_tickers,       {"NEW1", "NEW2"})
        self.assertEqual(known_tickers_set, {"KNOWN1", "KNOWN2"})

    def test_no_overlap_between_queues(self):
        candidates = [_c(f"T{i}", score=8) for i in range(10)]
        known = {f"T{i}" for i in range(5)}
        new_q, known_q = split_candidates(candidates, known)
        new_set   = {c["ticker"] for c in new_q}
        known_set = {c["ticker"] for c in known_q}
        self.assertTrue(new_set.isdisjoint(known_set))

    # ── Ordering ───────────────────────────────────────────────────────────────
    def test_new_queue_sorted_by_score_desc(self):
        candidates = [_c("A", 6), _c("B", 10), _c("C", 8)]
        new_q, _ = split_candidates(candidates, known_tickers=set())
        scores = [c["score"] for c in new_q]
        self.assertEqual(scores, sorted(scores, reverse=True))

    def test_known_queue_sorted_by_score_desc(self):
        candidates = [_c("A", 7), _c("B", 9), _c("C", 6)]
        _, known_q = split_candidates(candidates, known_tickers={"A", "B", "C"})
        scores = [c["score"] for c in known_q]
        self.assertEqual(scores, sorted(scores, reverse=True))

    def test_mos_breaks_score_tie_within_new_queue(self):
        candidates = [
            _c("LOW",  score=8, prelim_mos=0.10),
            _c("HIGH", score=8, prelim_mos=0.45),
        ]
        new_q, _ = split_candidates(candidates, known_tickers=set())
        self.assertEqual(new_q[0]["ticker"], "HIGH")

    def test_mos_breaks_score_tie_within_known_queue(self):
        candidates = [
            _c("LOW",  score=8, prelim_mos=0.10),
            _c("HIGH", score=8, prelim_mos=0.45),
        ]
        _, known_q = split_candidates(candidates, known_tickers={"LOW", "HIGH"})
        self.assertEqual(known_q[0]["ticker"], "HIGH")

    # ── Primary-first guarantee ────────────────────────────────────────────────
    def test_known_tickers_do_not_displace_new_tickers(self):
        new_candidates   = [_c(f"NEW{i}",   score=8) for i in range(15)]
        known_candidates = [_c(f"KNOWN{i}", score=10) for i in range(15)]
        known_set = {f"KNOWN{i}" for i in range(15)}
        new_q, known_q = split_candidates(new_candidates + known_candidates, known_set)
        for c in new_q[:10]:
            self.assertNotIn(c["ticker"], known_set)

    # ── Empty / edge cases ─────────────────────────────────────────────────────
    def test_empty_candidates_returns_two_empty_lists(self):
        new_q, known_q = split_candidates([], set())
        self.assertEqual(new_q, [])
        self.assertEqual(known_q, [])

    def test_all_new_tickers(self):
        candidates = [_c(f"T{i}", score=8) for i in range(5)]
        new_q, known_q = split_candidates(candidates, known_tickers=set())
        self.assertEqual(len(new_q), 5)
        self.assertEqual(len(known_q), 0)

    def test_all_known_tickers(self):
        candidates = [_c(f"T{i}", score=8) for i in range(5)]
        known = {f"T{i}" for i in range(5)}
        new_q, known_q = split_candidates(candidates, known)
        self.assertEqual(len(new_q), 0)
        self.assertEqual(len(known_q), 5)

    # ── Dict structure preserved ───────────────────────────────────────────────
    def test_original_dict_keys_preserved(self):
        c = _c("JNJ", score=9, prelim_mos=0.25)
        new_q, _ = split_candidates([c], known_tickers=set())
        self.assertEqual(new_q[0]["ticker"], "JNJ")
        self.assertEqual(new_q[0]["score"], 9)
        self.assertAlmostEqual(new_q[0]["prelim_mos"], 0.25)


if __name__ == "__main__":
    unittest.main()
