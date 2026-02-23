"""GUI settings persistence.

Saves/loads user preferences to ~/.config/quacking/gui_settings.json.
Auth tokens and API keys are NOT persisted for security.
"""

import json
from dataclasses import asdict, dataclass
from pathlib import Path

from quacking.core.logging import get_logger

logger = get_logger("quacking.gui_next.utils.settings")

DEFAULT_SETTINGS_PATH = Path.home() / ".config" / "quacking" / "gui_settings.json"


@dataclass
class GUISettings:
    """Persistent GUI settings (excludes auth token for security)."""

    daemon_url: str = "ws://localhost:8765"
    sidebar_collapsed: bool = False
    theme: str = "light"
    auto_connect: bool = True
    history_page_size: int = 25
    api_key_configured: bool = False

    def save(self, path: Path | None = None) -> None:
        """Save settings to JSON file."""
        path = path or DEFAULT_SETTINGS_PATH
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asdict(self), indent=2))
        logger.info("settings_saved", path=str(path))

    @classmethod
    def load(cls, path: Path | None = None) -> "GUISettings":
        """Load settings from JSON file, falling back to defaults."""
        path = path or DEFAULT_SETTINGS_PATH
        if not path.exists():
            return cls()
        try:
            data = json.loads(path.read_text())
            return cls(
                daemon_url=data.get("daemon_url", "ws://localhost:8765"),
                sidebar_collapsed=data.get("sidebar_collapsed", False),
                theme=data.get("theme", "light"),
                auto_connect=data.get("auto_connect", True),
                history_page_size=data.get("history_page_size", 25),
                api_key_configured=data.get("api_key_configured", False),
            )
        except Exception as e:
            logger.warning("settings_load_failed", path=str(path), error=str(e))
            return cls()


def validate_api_key_format(key: str) -> bool:
    """Validate that a string looks like an Anthropic API key.

    Checks for the ``sk-ant-`` prefix and minimum length.
    """
    if not key:
        return False
    return key.startswith("sk-ant-") and len(key) >= 20


def mask_api_key(key: str) -> str:
    """Mask an API key for display, showing only prefix and last 4 chars.

    Example: "sk-ant-api03-abc...7890"
    """
    if not key:
        return ""
    if len(key) <= 12:
        return key[:7] + "..."
    return key[:7] + "..." + key[-4:]
