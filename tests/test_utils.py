"""Tests for Feud utilities."""

import pytest
import tempfile
from pathlib import Path

from feud.utils.hashing import compute_hash, compute_file_hash, compute_content_hash
from feud.utils.tokens import (
    estimate_tokens,
    truncate_to_tokens,
    estimate_message_tokens,
    fits_in_context,
    get_model_context_limit,
)


class TestHashing:
    """Tests for hashing utilities."""

    def test_compute_hash_string(self):
        hash1 = compute_hash("hello world")
        hash2 = compute_hash("hello world")
        hash3 = compute_hash("hello world!")

        assert hash1 == hash2  # Same input = same hash
        assert hash1 != hash3  # Different input = different hash
        assert len(hash1) == 64  # SHA256 produces 64 hex chars

    def test_compute_hash_bytes(self):
        hash1 = compute_hash(b"hello world")
        hash2 = compute_hash("hello world")

        assert hash1 == hash2  # Bytes and string should match

    def test_compute_file_hash(self):
        with tempfile.NamedTemporaryFile(mode="w", delete=False, suffix=".txt") as f:
            f.write("test content")
            temp_path = f.name

        try:
            hash_result = compute_file_hash(temp_path)
            assert len(hash_result) == 64
        finally:
            Path(temp_path).unlink()

    def test_compute_content_hash(self):
        short_hash = compute_content_hash("hello world")
        assert len(short_hash) == 12


class TestTokenEstimation:
    """Tests for token estimation utilities."""

    def test_estimate_tokens_empty(self):
        assert estimate_tokens("") == 0

    def test_estimate_tokens_text(self):
        # Approximate: 4 chars per token for text
        text = "This is a sample text for testing."
        tokens = estimate_tokens(text, "text")
        assert 5 <= tokens <= 15

    def test_estimate_tokens_code(self):
        code = """
def hello_world():
    print("Hello, World!")
"""
        tokens = estimate_tokens(code, "code")
        assert tokens > 0

    def test_truncate_to_tokens_no_truncation(self):
        text = "Short text"
        result = truncate_to_tokens(text, 1000)
        assert result == text

    def test_truncate_to_tokens_beginning(self):
        text = "A" * 10000  # Long text
        result = truncate_to_tokens(text, 100, preserve_end=False)
        assert len(result) < len(text)
        assert "[truncated]" in result

    def test_truncate_to_tokens_end(self):
        text = "A" * 10000
        result = truncate_to_tokens(text, 100, preserve_end=True)
        assert len(result) < len(text)
        assert "[truncated]" in result

    def test_estimate_message_tokens(self):
        messages = [
            {"role": "user", "content": "Hello, how are you?"},
            {"role": "assistant", "content": "I'm doing well, thank you!"},
        ]
        tokens = estimate_message_tokens(messages)
        assert tokens > 0

    def test_fits_in_context(self):
        short_text = "Hello"
        long_text = "A" * 1_000_000

        assert fits_in_context(short_text, 1000)
        assert not fits_in_context(long_text, 1000)

    def test_get_model_context_limit(self):
        assert get_model_context_limit("claude-opus-4-5") == 200000
        assert get_model_context_limit("claude-sonnet-4-5") == 200000
        assert get_model_context_limit("unknown-model") == 100000
