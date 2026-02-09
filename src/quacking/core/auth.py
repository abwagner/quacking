"""
Anthropic API Authentication for Quacking.

Supports API key loading from multiple sources (in priority order):
1. Environment variable (ANTHROPIC_API_KEY)
2. Project .env file (.quacking/.env)
3. User credentials file (~/.quacking/credentials)

Also provides validation and persistence of API keys.
"""

import os
from pathlib import Path

from quacking.core.logging import get_logger

logger = get_logger(__name__)

# Credential file locations (new paths with legacy fallbacks)
USER_QUACKING_DIR = Path.home() / ".quacking"
_USER_FEUD_DIR_LEGACY = Path.home() / ".feud"  # backward compat
USER_CREDENTIALS_FILE = USER_QUACKING_DIR / "credentials"
USER_ENV_FILE = USER_QUACKING_DIR / ".env"
PROJECT_ENV_FILE = Path(".quacking") / ".env"

# Legacy credential file locations (backward compat)
_USER_CREDENTIALS_FILE_LEGACY = _USER_FEUD_DIR_LEGACY / "credentials"
_USER_ENV_FILE_LEGACY = _USER_FEUD_DIR_LEGACY / ".env"
_PROJECT_ENV_FILE_LEGACY = Path(".feud") / ".env"


def _load_from_env_file(path: Path) -> str | None:
    """Load ANTHROPIC_API_KEY from a .env file."""
    if not path.exists():
        return None

    try:
        with open(path) as f:
            for line in f:
                line = line.strip()
                if line.startswith("#") or not line:
                    continue
                if "=" in line:
                    key, value = line.split("=", 1)
                    key = key.strip()
                    value = value.strip().strip('"').strip("'")
                    if key == "ANTHROPIC_API_KEY" and value:
                        return value
    except Exception as e:
        logger.warning("env_file_read_failed", path=str(path), error=str(e))

    return None


def _load_from_credentials_file(path: Path) -> str | None:
    """Load API key from credentials file (simple key=value format)."""
    if not path.exists():
        return None

    try:
        with open(path) as f:
            for line in f:
                line = line.strip()
                if line.startswith("#") or not line:
                    continue
                if "=" in line:
                    key, value = line.split("=", 1)
                    key = key.strip()
                    value = value.strip().strip('"').strip("'")
                    if key in ("ANTHROPIC_API_KEY", "api_key") and value:
                        return value
                elif line.startswith("sk-"):
                    # Raw key on a line
                    return line
    except Exception as e:
        logger.warning("credentials_file_read_failed", path=str(path), error=str(e))

    return None


def get_api_key() -> str | None:
    """
    Get Anthropic API key from available sources.

    Checks in order:
    1. ANTHROPIC_API_KEY environment variable
    2. Project .env file (.quacking/.env, then .feud/.env for backward compat)
    3. User .env file (~/.quacking/.env, then ~/.feud/.env for backward compat)
    4. User credentials file (~/.quacking/credentials, then ~/.feud/credentials for backward compat)

    Returns:
        API key if found, None otherwise
    """
    # 1. Environment variable (highest priority)
    if api_key := os.environ.get("ANTHROPIC_API_KEY"):
        logger.debug("api_key_source", source="environment")
        return api_key

    # 2. Project .env file (new path, then legacy fallback)
    if api_key := _load_from_env_file(PROJECT_ENV_FILE):
        logger.debug("api_key_source", source="project_env")
        return api_key
    if api_key := _load_from_env_file(_PROJECT_ENV_FILE_LEGACY):
        logger.debug("api_key_source", source="project_env_legacy")
        return api_key

    # 3. User .env file (new path, then legacy fallback)
    if api_key := _load_from_env_file(USER_ENV_FILE):
        logger.debug("api_key_source", source="user_env")
        return api_key
    if api_key := _load_from_env_file(_USER_ENV_FILE_LEGACY):
        logger.debug("api_key_source", source="user_env_legacy")
        return api_key

    # 4. User credentials file (new path, then legacy fallback)
    if api_key := _load_from_credentials_file(USER_CREDENTIALS_FILE):
        logger.debug("api_key_source", source="user_credentials")
        return api_key
    if api_key := _load_from_credentials_file(_USER_CREDENTIALS_FILE_LEGACY):
        logger.debug("api_key_source", source="user_credentials_legacy")
        return api_key

    return None


def is_authenticated() -> bool:
    """Check if API key is configured."""
    return get_api_key() is not None


def validate_api_key(api_key: str) -> tuple[bool, str | None]:
    """
    Validate an API key by making a test call to Anthropic.

    Args:
        api_key: The API key to validate

    Returns:
        Tuple of (is_valid, error_message)
    """
    if not api_key:
        return False, "API key is empty"

    if not api_key.startswith("sk-"):
        return False, "API key should start with 'sk-'"

    try:
        import anthropic

        client = anthropic.Anthropic(api_key=api_key)
        # Make a minimal API call to validate the key
        # Using messages.count_tokens is lightweight and doesn't cost anything
        client.messages.count_tokens(
            model="claude-sonnet-4-20250514",
            messages=[{"role": "user", "content": "test"}],
        )
        logger.info("api_key_validated")
        return True, None

    except anthropic.AuthenticationError:
        return False, "Invalid API key - authentication failed"
    except anthropic.APIConnectionError:
        return False, "Could not connect to Anthropic API - check your internet connection"
    except Exception as e:
        # If count_tokens isn't available, try a different approach
        error_str = str(e).lower()
        if "authentication" in error_str or "unauthorized" in error_str:
            return False, "Invalid API key - authentication failed"
        if "connection" in error_str:
            return False, "Could not connect to Anthropic API"
        # For other errors, assume the key format is valid but there's another issue
        logger.warning("api_key_validation_error", error=str(e))
        return True, None  # Assume valid if we can't determine otherwise


def save_api_key(api_key: str, location: str = "user") -> tuple[bool, str | None]:
    """
    Save an API key to a persistent location.

    Args:
        api_key: The API key to save
        location: Where to save - "user" (~/.quacking/credentials) or "project" (.quacking/.env)

    Returns:
        Tuple of (success, error_message)
    """
    if location == "user":
        target_dir = USER_QUACKING_DIR
        target_file = USER_CREDENTIALS_FILE
    elif location == "project":
        target_dir = Path(".quacking")
        target_file = PROJECT_ENV_FILE
    else:
        return False, f"Unknown location: {location}"

    try:
        # Create directory if needed
        target_dir.mkdir(parents=True, exist_ok=True)

        # Write credentials file
        with open(target_file, "w") as f:
            f.write("# Anthropic API Key for Quacking\n")
            f.write(f"ANTHROPIC_API_KEY={api_key}\n")

        # Set restrictive permissions (owner read/write only)
        target_file.chmod(0o600)

        logger.info("api_key_saved", location=location, path=str(target_file))
        return True, None

    except PermissionError:
        return False, f"Permission denied writing to {target_file}"
    except Exception as e:
        return False, f"Failed to save API key: {e}"


def get_api_key_source() -> str | None:
    """
    Get the source of the current API key.

    Returns:
        Source description or None if no key found
    """
    if os.environ.get("ANTHROPIC_API_KEY"):
        return "environment variable"
    if _load_from_env_file(PROJECT_ENV_FILE):
        return f"project file ({PROJECT_ENV_FILE})"
    if _load_from_env_file(_PROJECT_ENV_FILE_LEGACY):
        return f"project file ({_PROJECT_ENV_FILE_LEGACY}) [legacy]"
    if _load_from_env_file(USER_ENV_FILE):
        return f"user file ({USER_ENV_FILE})"
    if _load_from_env_file(_USER_ENV_FILE_LEGACY):
        return f"user file ({_USER_ENV_FILE_LEGACY}) [legacy]"
    if _load_from_credentials_file(USER_CREDENTIALS_FILE):
        return f"credentials file ({USER_CREDENTIALS_FILE})"
    if _load_from_credentials_file(_USER_CREDENTIALS_FILE_LEGACY):
        return f"credentials file ({_USER_CREDENTIALS_FILE_LEGACY}) [legacy]"
    return None


def clear_saved_api_key(location: str = "user") -> bool:
    """
    Remove saved API key from a location.

    Args:
        location: "user" or "project"

    Returns:
        True if removed, False otherwise
    """
    if location == "user":
        target_file = USER_CREDENTIALS_FILE
    elif location == "project":
        target_file = PROJECT_ENV_FILE
    else:
        return False

    try:
        if target_file.exists():
            target_file.unlink()
            logger.info("api_key_cleared", location=location)
            return True
    except Exception as e:
        logger.warning("api_key_clear_failed", error=str(e))

    return False
