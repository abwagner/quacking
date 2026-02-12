"""GUI settings persistence.

Saves/loads user preferences to ~/.config/quacking/gui_settings.json.
Auth tokens are NOT persisted for security.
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
            )
        except Exception as e:
            logger.warning("settings_load_failed", path=str(path), error=str(e))
            return cls()
