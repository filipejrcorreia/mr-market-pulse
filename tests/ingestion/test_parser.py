import unittest
from src.ingestion.parser import clean_html_to_text, extract_item_7_mda

class TestParser(unittest.TestCase):
    def test_clean_html_to_text(self):
        raw_html = """
        <html>
            <head>
                <style>body { font-size: 12px; }</style>
            </head>
            <body>
                <h1>10-K Data</h1>
                <p>This is some test content.</p>
                <table>
                    <tr><td>Useless data</td></tr>
                </table>
                <script>alert('hidden');</script>
            </body>
        </html>
        """
        
        result = clean_html_to_text(raw_html)
        
        # It should strip the style, script components.
        # Tables are intentionally retained so we do not strip hidden layouts used by some companies.
        self.assertNotIn("font-size", result)
        self.assertIn("Useless data", result)
        self.assertNotIn("alert", result)

    def test_extract_item_7_mda_success(self):
        # A mock version of a 10-K where Item 7 shows up in TOC and then later in detail
        text = (
            "Table of Contents: Item 7. MD&A ... Item 8. Financial Statements ... "
            "Lots of filler text here setting up the document... "
            "ITEM 7. MANAGEMENT'S DISCUSSION AND ANALYSIS "
            "This is the actual MD&A section which is quite long and contains lots of "
            "vital financial data and management sentiment regarding the upcoming year... "
            "and it goes on and on for many paragraphs. "
            "ITEM 8. FINANCIAL STATEMENTS AND SUPPLEMENTARY DATA"
        )
        
        result = extract_item_7_mda(text)
        self.assertIsNotNone(result)
        # Verify the actual content is in the result (the new regex might keep "MANAGEMENT'S..." or strip it)
        self.assertTrue("MANAGEMENT'S DISCUSSION AND ANALYSIS" in result or "This is the actual MD&A section" in result)
        self.assertTrue("vital financial data" in result)

    def test_extract_item_7_mda_not_found(self):
        text = "This document does not contain the required numbered sections."
        result = extract_item_7_mda(text)
        self.assertIsNone(result)
        
    def test_extract_item_7_too_short(self):
        # Matches found, but both versions are suspiciously short (bypassing the 100 char limit)
        text = "Item 7. Short text. Item 8. Financials"
        result = extract_item_7_mda(text)
        self.assertIsNone(result)

if __name__ == '__main__':
    unittest.main()
