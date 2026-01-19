"""
Token estimation utilities for Feud.

Provides approximate token counting for context window management.
"""

import re
from typing import Optional


# Approximate characters per token for different content types
CHARS_PER_TOKEN_CODE = 3.5
CHARS_PER_TOKEN_TEXT = 4.0
CHARS_PER_TOKEN_JSON = 3.0


def estimate_tokens(
    content: str,
    content_type: str = "mixed",
) -> int:
    """
    Estimate the number of tokens in content.

    This is an approximation. For exact counts, use the Anthropic
    token counting API.

    Args:
        content: The content to estimate
        content_type: Type of content ("code", "text", "json", "mixed")

    Returns:
        Estimated token count
    """
    if not content:
        return 0

    chars_per_token = {
        "code": CHARS_PER_TOKEN_CODE,
        "text": CHARS_PER_TOKEN_TEXT,
        "json": CHARS_PER_TOKEN_JSON,
        "mixed": 3.7,  # Average
    }.get(content_type, 3.7)

    # Basic estimation
    char_count = len(content)
    base_estimate = int(char_count / chars_per_token)

    # Adjust for whitespace-heavy content (code tends to have more)
    whitespace_ratio = len(re.findall(r"\s", content)) / max(char_count, 1)
    if whitespace_ratio > 0.3:
        base_estimate = int(base_estimate * 0.9)

    # Adjust for special characters (common in code)
    special_ratio = len(re.findall(r"[{}\[\]()<>:;,.]", content)) / max(char_count, 1)
    if special_ratio > 0.1:
        base_estimate = int(base_estimate * 1.1)

    return max(base_estimate, 1)


def truncate_to_tokens(
    content: str,
    max_tokens: int,
    content_type: str = "mixed",
    preserve_end: bool = False,
) -> str:
    """
    Truncate content to approximately fit within a token limit.

    Args:
        content: Content to truncate
        max_tokens: Maximum tokens allowed
        content_type: Type of content for estimation
        preserve_end: If True, keep the end rather than beginning

    Returns:
        Truncated content
    """
    current_tokens = estimate_tokens(content, content_type)

    if current_tokens <= max_tokens:
        return content

    # Calculate approximate character limit
    chars_per_token = {
        "code": CHARS_PER_TOKEN_CODE,
        "text": CHARS_PER_TOKEN_TEXT,
        "json": CHARS_PER_TOKEN_JSON,
        "mixed": 3.7,
    }.get(content_type, 3.7)

    target_chars = int(max_tokens * chars_per_token * 0.95)  # 5% buffer

    if preserve_end:
        truncated = content[-target_chars:]
        # Try to start at a line boundary
        newline_pos = truncated.find("\n")
        if newline_pos > 0 and newline_pos < 100:
            truncated = truncated[newline_pos + 1:]
        return "... [truncated]\n" + truncated
    else:
        truncated = content[:target_chars]
        # Try to end at a line boundary
        newline_pos = truncated.rfind("\n")
        if newline_pos > target_chars - 100:
            truncated = truncated[:newline_pos]
        return truncated + "\n... [truncated]"


def estimate_message_tokens(messages: list[dict]) -> int:
    """
    Estimate tokens for a list of messages.

    Args:
        messages: List of message dicts with 'role' and 'content'

    Returns:
        Estimated total tokens
    """
    total = 0

    for msg in messages:
        content = msg.get("content", "")
        if isinstance(content, str):
            total += estimate_tokens(content, "mixed")
        elif isinstance(content, list):
            # Handle content blocks
            for block in content:
                if isinstance(block, dict):
                    text = block.get("text", "")
                    total += estimate_tokens(text, "mixed")

        # Add overhead for message structure
        total += 4  # Approximate overhead per message

    return total


def fits_in_context(
    content: str,
    max_tokens: int,
    buffer_ratio: float = 0.1,
) -> bool:
    """
    Check if content fits within a context limit with buffer.

    Args:
        content: Content to check
        max_tokens: Maximum tokens
        buffer_ratio: Buffer ratio (default 10%)

    Returns:
        True if content fits
    """
    effective_limit = int(max_tokens * (1 - buffer_ratio))
    return estimate_tokens(content) <= effective_limit


# Token limits for different models
MODEL_CONTEXT_LIMITS = {
    "claude-opus-4": 200000,
    "claude-sonnet-4": 200000,
    "claude-haiku-4": 200000,
    "claude-3-opus": 200000,
    "claude-3-sonnet": 200000,
    "claude-3-haiku": 200000,
}


def get_model_context_limit(model: str) -> int:
    """
    Get the context window limit for a model.

    Args:
        model: Model name

    Returns:
        Context window size in tokens
    """
    # Check exact match first
    if model in MODEL_CONTEXT_LIMITS:
        return MODEL_CONTEXT_LIMITS[model]

    # Check partial matches
    for model_name, limit in MODEL_CONTEXT_LIMITS.items():
        if model_name in model or model in model_name:
            return limit

    # Default to 200k for unknown Claude models
    if "claude" in model.lower():
        return 200000

    # Conservative default for unknown models
    return 100000
