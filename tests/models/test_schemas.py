import unittest
from src.models.schemas import GrahamMetrics, NewsletterNarrative


class TestGrahamMetrics(unittest.TestCase):
    def test_graham_metrics_instantiation(self):
        metrics = GrahamMetrics(
            eps_ttm=5.43,
            projected_growth_rate=0.08,
            hidden_liabilities_and_risks=["Supply chain shortage", "Impending lawsuit"],
            management_sentiment="Cautiously optimistic about H2. Strong balance sheet.",
            direct_citations=["We expect supply chain constraints to somewhat limit production."]
        )
        self.assertEqual(metrics.eps_ttm, 5.43)
        self.assertEqual(metrics.projected_growth_rate, 0.08)
        self.assertEqual(len(metrics.hidden_liabilities_and_risks), 2)

    def test_graham_metrics_optional_fields(self):
        metrics = GrahamMetrics(
            hidden_liabilities_and_risks=[],
            management_sentiment="Realistic.",
            direct_citations=["No severe risks identified."]
        )
        self.assertIsNone(metrics.eps_ttm)
        self.assertIsNone(metrics.projected_growth_rate)

    def test_graham_metrics_serialisation(self):
        """model_dump() must be JSON-serialisable (stored in ai_analysis_json)."""
        metrics = GrahamMetrics(
            eps_ttm=2.0,
            projected_growth_rate=0.03,
            hidden_liabilities_and_risks=["Debt covenant risk"],
            management_sentiment="Cautious.",
            direct_citations=["Leverage remains elevated."]
        )
        d = metrics.model_dump()
        self.assertEqual(d["eps_ttm"], 2.0)
        self.assertIsInstance(d["hidden_liabilities_and_risks"], list)


class TestNewsletterNarrative(unittest.TestCase):
    def _make(self, **kwargs):
        defaults = dict(
            why="Strong cash flow and undervalued by 30%.",
            watch_out="Pending antitrust investigation could weigh on multiples.",
            additional_sections=[],
            context="NetEase is a Chinese gaming and tech conglomerate.",
            the_good="Trading at a significant discount to intrinsic value.",
            the_bad="VIE structure introduces regulatory risk.",
        )
        defaults.update(kwargs)
        return NewsletterNarrative(**defaults)

    def test_narrative_instantiation(self):
        narrative = self._make()
        self.assertIn("undervalued", narrative.why)
        self.assertIn("antitrust", narrative.watch_out)
        self.assertEqual(narrative.additional_sections, [])
        self.assertIn("discount", narrative.the_good)
        self.assertIn("VIE", narrative.the_bad)

    def test_narrative_serialisation(self):
        """model_validate_json must round-trip cleanly (used by writer after Gemini response)."""
        import json
        narrative = self._make()
        json_str  = narrative.model_dump_json()
        restored  = NewsletterNarrative.model_validate_json(json_str)
        self.assertEqual(restored.why,      narrative.why)
        self.assertEqual(restored.the_good, narrative.the_good)
        self.assertEqual(restored.the_bad,  narrative.the_bad)

    def test_narrative_required_fields(self):
        """Missing required fields must raise ValidationError."""
        from pydantic import ValidationError
        with self.assertRaises(ValidationError):
            NewsletterNarrative(why="Why only")  # missing context, the_good, the_bad, watch_out

    def test_additional_sections_default_empty(self):
        """additional_sections defaults to an empty list."""
        narrative = self._make()
        self.assertIsInstance(narrative.additional_sections, list)
        self.assertEqual(len(narrative.additional_sections), 0)


if __name__ == "__main__":
    unittest.main()

