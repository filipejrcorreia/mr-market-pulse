import unittest
from unittest.mock import patch, MagicMock
from requests.exceptions import RequestException

from src.ingestion.edgar import (
    get_cik_from_ticker,
    get_latest_10k_accession_number,
    fetch_10k_document,
    fetch_10k_html,  # legacy alias – kept to verify backward-compat
    check_for_new_filing,
)

class TestEdgar(unittest.TestCase):
    @patch('src.ingestion.edgar.time.sleep')  # Prevent tests from actually sleeping
    @patch('src.ingestion.edgar.requests.get')
    def test_get_cik_from_ticker_success(self, mock_get, mock_sleep):
        # Setup mock response
        mock_response = MagicMock()
        mock_response.json.return_value = {
            "0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."},
            "1": {"cik_str": 789019, "ticker": "MSFT", "title": "Microsoft Corp."}
        }
        mock_get.return_value = mock_response

        # Test
        result = get_cik_from_ticker("aapl")
        
        # Verify
        self.assertEqual(result, "0000320193")
        mock_get.assert_called_once()
        mock_sleep.assert_called_once_with(0.1)

    @patch('src.ingestion.edgar.time.sleep')
    @patch('src.ingestion.edgar.requests.get')
    def test_get_cik_from_ticker_not_found(self, mock_get, mock_sleep):
        mock_response = MagicMock()
        mock_response.json.return_value = {
            "0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."}
        }
        mock_get.return_value = mock_response

        result = get_cik_from_ticker("UNKNOWN")
        
        self.assertIsNone(result)

    @patch('src.ingestion.edgar.time.sleep')
    @patch('src.ingestion.edgar.requests.get')
    @patch('builtins.print')
    def test_get_cik_from_ticker_request_exception(self, mock_print, mock_get, mock_sleep):
        mock_get.side_effect = RequestException("Network error")

        result = get_cik_from_ticker("AAPL")
        
        self.assertIsNone(result)
        mock_print.assert_called_once()

    @patch('src.ingestion.edgar.time.sleep')
    @patch('src.ingestion.edgar.requests.get')
    def test_get_latest_10k_accession_number_success(self, mock_get, mock_sleep):
        mock_response = MagicMock()
        mock_response.json.return_value = {
            "filings": {
                "recent": {
                    "form": ["8-K", "10-Q", "10-K", "8-K"],
                    "accessionNumber": ["000-111", "000-222", "0000320193-23-000106", "000-444"]
                }
            }
        }
        mock_get.return_value = mock_response

        result = get_latest_10k_accession_number("0000320193")
        
        self.assertEqual(result, "0000320193-23-000106")
        mock_get.assert_called_once()

    @patch('src.ingestion.edgar.time.sleep')
    @patch('src.ingestion.edgar.requests.get')
    def test_get_latest_10k_accession_number_not_found(self, mock_get, mock_sleep):
        mock_response = MagicMock()
        mock_response.json.return_value = {
            "filings": {
                "recent": {
                    "form": ["8-K", "10-Q"],
                    "accessionNumber": ["000-111", "000-222"]
                }
            }
        }
        mock_get.return_value = mock_response

        result = get_latest_10k_accession_number("0000320193")
        
        self.assertIsNone(result)

    @patch('src.ingestion.edgar.time.sleep')
    @patch('src.ingestion.edgar.requests.get')
    @patch('builtins.print')
    def test_get_latest_10k_accession_number_request_exception(self, mock_print, mock_get, mock_sleep):
        mock_get.side_effect = RequestException("API error")

        result = get_latest_10k_accession_number("0000320193")
        
        self.assertIsNone(result)
        mock_print.assert_called_once()

    @patch('src.ingestion.edgar.time.sleep')
    @patch('src.ingestion.edgar.requests.get')
    def test_fetch_10k_html_success(self, mock_get, mock_sleep):
        """Legacy alias fetch_10k_html delegates correctly to fetch_10k_document."""
        mock_response = MagicMock()
        mock_response.text = "<html><body>10-K Document</body></html>"
        mock_get.return_value = mock_response

        result = fetch_10k_html("0000320193", "000032019323000106", "0000320193-23-000106")

        self.assertEqual(result, "<html><body>10-K Document</body></html>")
        expected_url = "https://www.sec.gov/Archives/edgar/data/320193/000032019323000106/0000320193-23-000106.txt"
        mock_get.assert_called_once()
        self.assertEqual(mock_get.call_args[0][0], expected_url)

    @patch('src.ingestion.edgar.time.sleep')
    @patch('src.ingestion.edgar.requests.get')
    def test_fetch_10k_document_success(self, mock_get, mock_sleep):
        """fetch_10k_document fetches SGML wrapper when no primary_document supplied."""
        mock_response = MagicMock()
        mock_response.text = "<html><body>10-K Document</body></html>"
        mock_get.return_value = mock_response

        result = fetch_10k_document("0000320193", "000032019323000106", "0000320193-23-000106")

        self.assertEqual(result, "<html><body>10-K Document</body></html>")
        expected_url = "https://www.sec.gov/Archives/edgar/data/320193/000032019323000106/0000320193-23-000106.txt"
        mock_get.assert_called_once()
        self.assertEqual(mock_get.call_args[0][0], expected_url)

    @patch('src.ingestion.edgar.time.sleep')
    @patch('src.ingestion.edgar.requests.get')
    def test_fetch_10k_document_with_primary_document(self, mock_get, mock_sleep):
        """fetch_10k_document uses primary_document filename when supplied."""
        mock_response = MagicMock()
        mock_response.text = "<html>primary HTM</html>"
        mock_get.return_value = mock_response

        result = fetch_10k_document(
            "0000320193", "000032019323000106", "0000320193-23-000106",
            primary_document="aapl-20230930.htm"
        )

        self.assertEqual(result, "<html>primary HTM</html>")
        expected_url = "https://www.sec.gov/Archives/edgar/data/320193/000032019323000106/aapl-20230930.htm"
        mock_get.assert_called_once()
        self.assertEqual(mock_get.call_args[0][0], expected_url)

    @patch('src.ingestion.edgar.time.sleep')
    @patch('src.ingestion.edgar.requests.get')
    @patch('builtins.print')
    def test_fetch_10k_html_request_exception(self, mock_print, mock_get, mock_sleep):
        mock_get.side_effect = RequestException("Timeout error")

        result = fetch_10k_html("0000320193", "000032019323000106", "0000320193-23-000106")

        self.assertIsNone(result)
        mock_print.assert_called_once()


class TestCheckForNewFiling(unittest.TestCase):
    """Tests for the high-level check_for_new_filing() used by the main pipeline."""

    def _make_submissions_response(self, forms, accessions, primary_docs=None):
        """Helper: build a mock requests.Response for the submissions endpoint."""
        mock_response = MagicMock()
        mock_response.json.return_value = {
            "filings": {
                "recent": {
                    "form": forms,
                    "accessionNumber": accessions,
                    "primaryDocument": primary_docs or ["doc.htm"] * len(forms),
                }
            }
        }
        return mock_response

    @patch('src.ingestion.edgar.time.sleep')
    @patch('src.ingestion.edgar.requests.get')
    @patch('src.ingestion.edgar._company_tickers_cache', {
        "0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."}
    })
    def test_new_filing_detected(self, mock_get, mock_sleep):
        """Returns (True, metadata) when the latest accession differs from stored."""
        mock_get.return_value = self._make_submissions_response(
            forms=["8-K", "10-K"],
            accessions=["old-acc", "new-acc-123"],
            primary_docs=["ignore.htm", "aapl10k.htm"],
        )
        is_new, metadata = check_for_new_filing("AAPL", stored_accession="old-stored-acc")

        self.assertTrue(is_new)
        self.assertEqual(metadata["accession_number"], "new-acc-123")
        self.assertEqual(metadata["form_type"], "10-K")
        self.assertEqual(metadata["cik_padded"], "0000320193")

    @patch('src.ingestion.edgar.time.sleep')
    @patch('src.ingestion.edgar.requests.get')
    @patch('src.ingestion.edgar._company_tickers_cache', {
        "0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."}
    })
    def test_same_filing_no_update(self, mock_get, mock_sleep):
        """Returns (False, metadata_stub) when accession matches the stored one."""
        mock_get.return_value = self._make_submissions_response(
            forms=["10-K"],
            accessions=["same-acc-456"],
        )
        is_new, metadata = check_for_new_filing("AAPL", stored_accession="same-acc-456")

        self.assertFalse(is_new)
        self.assertEqual(metadata["accession_number"], "same-acc-456")

    @patch('src.ingestion.edgar.time.sleep')
    @patch('src.ingestion.edgar.requests.get')
    @patch('src.ingestion.edgar._company_tickers_cache', {
        "0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."}
    })
    def test_no_10k_in_filings(self, mock_get, mock_sleep):
        """Returns (False, None) when submissions list has no 10-K or 20-F."""
        mock_get.return_value = self._make_submissions_response(
            forms=["8-K", "10-Q"],
            accessions=["acc-1", "acc-2"],
        )
        is_new, metadata = check_for_new_filing("AAPL", stored_accession=None)

        self.assertFalse(is_new)
        self.assertIsNone(metadata)

    @patch('src.ingestion.edgar.time.sleep')
    @patch('src.ingestion.edgar.requests.get')
    @patch('src.ingestion.edgar._company_tickers_cache', {
        "0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."}
    })
    def test_request_exception_returns_false(self, mock_get, mock_sleep):
        """Returns (False, None) cleanly on a network error."""
        mock_get.side_effect = RequestException("Timeout")
        is_new, metadata = check_for_new_filing("AAPL", stored_accession=None)

        self.assertFalse(is_new)
        self.assertIsNone(metadata)

    @patch('src.ingestion.edgar.get_cik_from_ticker', return_value=None)
    def test_unknown_ticker_returns_false(self, mock_cik):
        """Returns (False, None) immediately when the ticker isn't in SEC data."""
        is_new, metadata = check_for_new_filing("UNKNOWN", stored_accession=None)
        self.assertFalse(is_new)
        self.assertIsNone(metadata)

    @patch('src.ingestion.edgar.time.sleep')
    @patch('src.ingestion.edgar.requests.get')
    @patch('src.ingestion.edgar._company_tickers_cache', {
        "0": {"cik_str": 320193, "ticker": "NOVOB", "title": "Novo Nordisk"}
    })
    def test_20f_filing_accepted(self, mock_get, mock_sleep):
        """Foreign filers use 20-F; check_for_new_filing must accept it too."""
        mock_get.return_value = self._make_submissions_response(
            forms=["20-F"],
            accessions=["novo-acc-789"],
            primary_docs=["novonordisk20f.htm"],
        )
        is_new, metadata = check_for_new_filing("NOVOB", stored_accession=None)

        self.assertTrue(is_new)
        self.assertEqual(metadata["form_type"], "20-F")


if __name__ == "__main__":
    unittest.main()

