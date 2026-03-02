"""
Module: config.py
Purpose: Load environment variables securely from the .env file.
"""

import os
from dotenv import load_dotenv

def load_environment() -> None:
    """
    Call load_dotenv() to populate os.environ with variables from the .env file.
    Check if 'GEMINI_API_KEY' exists in os.environ.
    If it does not exist, raise a RuntimeError warning the user to set their API key.
    """
    load_dotenv()
    
    if "GEMINI_API_KEY" not in os.environ:
        raise RuntimeError("GEMINI_API_KEY environment variable is missing. Please set your API key in the .env file.")