"""
Anthropic API Authentication for Feud.

Simple API key-based authentication via environment variable.
"""

import os
from typing import Optional


def get_api_key() -> Optional[str]:
    """
    Get Anthropic API key from environment.

    Returns:
        API key if set, None otherwise
    """
    return os.environ.get("ANTHROPIC_API_KEY")


def is_authenticated() -> bool:
    """Check if API key is configured."""
    return get_api_key() is not None
