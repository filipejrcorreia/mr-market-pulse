import unittest
from unittest.mock import patch, MagicMock
from src.analysis.analyzer import get_gemini_client, analyze_mda
from src.models.schemas import GrahamMetrics

class TestAnalyzer(unittest.TestCase):
    @patch('src.analysis.analyzer.os.environ', {})
    def test_get_gemini_client_missing_key(self):
        with self.assertRaises(ValueError):
            get_gemini_client()

    @patch('src.analysis.analyzer.os.environ', {'GEMINI_API_KEY': 'test_key'})
    @patch('src.analysis.analyzer.genai.Client')
    def test_get_gemini_client_success(self, MockClient):
        client = get_gemini_client()
        MockClient.assert_called_once()

    @patch('src.analysis.analyzer.get_gemini_client')
    def test_analyze_mda_success(self, mock_get_client):
        # Setup mock client and response
        mock_client = MagicMock()
        mock_response = MagicMock()
        
        # Create a mock GrahamMetrics object to act as our "parsed" response
        expected_metrics = GrahamMetrics(
            eps_ttm=1.5,
            projected_growth_rate=0.08,
            hidden_liabilities_and_risks=["Supply chain risk"],
            management_sentiment="Cautious",
            direct_citations=["We foresee constraints."]
        )
        mock_response.parsed = expected_metrics
        mock_client.models.generate_content.return_value = mock_response
        
        mock_get_client.return_value = mock_client
        
        # Test
        text = "Sample MD&A text about supply chains and an EPS of $1.50."
        result = analyze_mda(text)
        
        # Verify
        self.assertEqual(result.eps_ttm, 1.5)
        self.assertEqual(result.hidden_liabilities_and_risks[0], "Supply chain risk")
        
        # Verify the client was called with correct configuration type
        mock_client.models.generate_content.assert_called_once()
        call_args = mock_client.models.generate_content.call_args[1]
        self.assertEqual(call_args['config'].response_schema, GrahamMetrics)
        self.assertEqual(call_args['config'].response_mime_type, "application/json")

if __name__ == '__main__':
    unittest.main()
