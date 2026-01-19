"""
Hashing utilities for Feud.

Provides consistent hashing for content and files.
"""

import hashlib
from pathlib import Path
from typing import Union


def compute_hash(content: Union[str, bytes], algorithm: str = "sha256") -> str:
    """
    Compute a hash of the given content.

    Args:
        content: String or bytes to hash
        algorithm: Hash algorithm to use (default: sha256)

    Returns:
        Hex digest of the hash
    """
    if isinstance(content, str):
        content = content.encode("utf-8")

    hasher = hashlib.new(algorithm)
    hasher.update(content)
    return hasher.hexdigest()


def compute_file_hash(file_path: Union[str, Path], algorithm: str = "sha256") -> str:
    """
    Compute a hash of a file's contents.

    Args:
        file_path: Path to the file
        algorithm: Hash algorithm to use (default: sha256)

    Returns:
        Hex digest of the hash
    """
    path = Path(file_path)

    hasher = hashlib.new(algorithm)
    with path.open("rb") as f:
        # Read in chunks for large files
        for chunk in iter(lambda: f.read(8192), b""):
            hasher.update(chunk)

    return hasher.hexdigest()


def compute_content_hash(content: str) -> str:
    """
    Compute a short hash for content identification.

    Returns the first 12 characters of SHA256.
    """
    return compute_hash(content)[:12]
