"""
Configuration management for Feud VDD Framework.

Supports configuration via:
- Configuration file (.feud/config.toml)
- Environment variables
- Programmatic configuration
"""

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import toml


# =============================================================================
# MODEL CONFIGURATION
# =============================================================================


@dataclass
class ModelConfig:
    """Configuration for AI model usage."""
    builder: str = "claude-opus-4"
    adversary: str = "claude-opus-4"
    planning: str = "claude-sonnet-4"
    spec_manager: str = "claude-sonnet-4"


@dataclass
class BuilderAgentConfig:
    """Configuration for the Builder Agent."""
    max_tokens_per_step: int = 50000
    temperature: float = 0.7
    max_retries: int = 3


@dataclass
class AdversaryConfig:
    """Configuration for Adversary Agents."""
    temperature: float = 0.3
    max_tokens: int = 30000


# =============================================================================
# BATCHING CONFIGURATION
# =============================================================================


@dataclass
class BatchingConfig:
    """Configuration for adversary review batching."""
    # Core parameters
    max_batch_size: int = 3
    batch_timeout_seconds: int = 300
    min_batch_for_savings: int = 2

    # Bypass conditions
    critical_path_bypass: bool = True
    high_complexity_bypass: bool = True
    high_complexity_loc_threshold: int = 500
    different_component_bypass: bool = False

    # Context limits
    max_batch_context_tokens: int = 150000


# =============================================================================
# CI/CD CONFIGURATION
# =============================================================================


@dataclass
class HookDefinition:
    """Definition of a pre-commit hook."""
    name: str
    command: str
    blocking: bool = True
    timeout_seconds: int = 30


@dataclass
class RunnerDefinition:
    """Definition of a post-commit runner."""
    name: str
    command: str
    blocking: bool = True
    timeout_seconds: int = 300
    produces_coverage: bool = False


@dataclass
class CoverageSettings:
    """Coverage requirements."""
    minimum_overall: float = 80.0
    minimum_new_code: float = 90.0
    fail_on_decrease: bool = True


@dataclass
class CISettings:
    """CI/CD settings."""
    pre_commit_timeout_seconds: int = 30
    post_commit_timeout_seconds: int = 300
    coverage_minimum: float = 80.0
    coverage_minimum_new_code: float = 90.0
    fail_on_coverage_decrease: bool = True

    # Configurable hooks and runners (configured during planning phase)
    pre_commit_hooks: list[HookDefinition] = field(default_factory=list)
    post_commit_runners: list[RunnerDefinition] = field(default_factory=list)
    coverage: CoverageSettings = field(default_factory=CoverageSettings)


# =============================================================================
# CONTEXT MANAGEMENT
# =============================================================================


@dataclass
class ContextConfig:
    """Configuration for context window management."""
    # Thresholds (as percentage of model context limit)
    warning_threshold: float = 0.8
    critical_threshold: float = 0.9

    # Model context limits (tokens)
    opus_context_limit: int = 200000
    sonnet_context_limit: int = 200000

    # Summarization settings
    min_steps_before_summarize: int = 3
    keep_recent_steps: int = 3


# =============================================================================
# NOTIFICATION CONFIGURATION
# =============================================================================


@dataclass
class NotificationConfig:
    """Configuration for notifications."""
    webhook_url: Optional[str] = None
    notify_on: list[str] = field(default_factory=lambda: [
        "escalation.created",
        "project.complete",
        "step.failed",
    ])


# =============================================================================
# MAIN CONFIGURATION
# =============================================================================


@dataclass
class FeudConfig:
    """Main configuration for the Feud orchestrator."""
    # Project info
    project_id: str = ""
    project_name: str = ""
    project_repo: Path = field(default_factory=lambda: Path("./project"))
    orchestrator_repo: Path = field(default_factory=lambda: Path("./orchestrator"))

    # Models
    models: ModelConfig = field(default_factory=ModelConfig)

    # Agent settings
    builder: BuilderAgentConfig = field(default_factory=BuilderAgentConfig)
    adversary: AdversaryConfig = field(default_factory=AdversaryConfig)
    batching: BatchingConfig = field(default_factory=BatchingConfig)

    # CI/CD
    ci: CISettings = field(default_factory=CISettings)

    # Context management
    context: ContextConfig = field(default_factory=ContextConfig)

    # Notifications
    notifications: NotificationConfig = field(default_factory=NotificationConfig)

    # API credentials (loaded from OAuth or environment)
    anthropic_api_key: str = field(default_factory=str)
    _auth_type: str = field(default="none", repr=False)

    def __post_init__(self):
        """Load API credentials after initialization."""
        if not self.anthropic_api_key:
            self._load_api_credentials()

    def _load_api_credentials(self) -> None:
        """Load API credentials from OAuth or environment."""
        from feud.core.auth import get_api_credentials
        creds, auth_type = get_api_credentials()
        if creds:
            self.anthropic_api_key = creds
            self._auth_type = auth_type

    @classmethod
    def load(cls, config_path: Optional[Path] = None) -> "FeudConfig":
        """
        Load configuration from file and environment.

        Priority (highest to lowest):
        1. Environment variables
        2. Config file
        3. Defaults
        """
        config = cls()

        # Try to find config file
        if config_path is None:
            # Check .feud/config.toml first, then user config
            for path in [Path(".feud") / "config.toml", Path.home() / ".config" / "feud" / "config.toml"]:
                if path.exists():
                    config_path = path
                    break

        # Load from file if found
        if config_path and config_path.exists():
            config = cls._load_from_file(config_path)

        # Override with environment variables
        config = cls._apply_env_overrides(config)

        return config

    @classmethod
    def _load_from_file(cls, path: Path) -> "FeudConfig":
        """Load configuration from a TOML file."""
        data = toml.load(path)

        config = cls()

        # Project settings
        if "project" in data:
            proj = data["project"]
            config.project_id = proj.get("id", config.project_id)
            config.project_name = proj.get("name", config.project_name)
            if "project_repo" in proj:
                config.project_repo = Path(proj["project_repo"])
            if "orchestrator_repo" in proj:
                config.orchestrator_repo = Path(proj["orchestrator_repo"])

        # Model settings
        if "models" in data:
            models = data["models"]
            config.models = ModelConfig(
                builder=models.get("builder", config.models.builder),
                adversary=models.get("adversary", config.models.adversary),
                planning=models.get("planning", config.models.planning),
                spec_manager=models.get("spec_manager", config.models.spec_manager),
            )

        # Agent settings
        if "agents" in data:
            if "builder" in data["agents"]:
                b = data["agents"]["builder"]
                config.builder = BuilderAgentConfig(
                    max_tokens_per_step=b.get("max_tokens_per_step", config.builder.max_tokens_per_step),
                    temperature=b.get("temperature", config.builder.temperature),
                    max_retries=b.get("max_retries", config.builder.max_retries),
                )
            if "adversary" in data["agents"]:
                a = data["agents"]["adversary"]
                config.adversary = AdversaryConfig(
                    temperature=a.get("temperature", config.adversary.temperature),
                    max_tokens=a.get("max_tokens", config.adversary.max_tokens),
                )
                # Batching config is also under adversary
                config.batching = BatchingConfig(
                    max_batch_size=a.get("batch_size", config.batching.max_batch_size),
                    batch_timeout_seconds=a.get("batch_timeout_seconds", config.batching.batch_timeout_seconds),
                )

        # CI settings
        if "ci" in data:
            ci = data["ci"]

            # Parse pre-commit hooks
            hooks = []
            for h in ci.get("pre_commit_hooks", []):
                hooks.append(HookDefinition(
                    name=h.get("name", ""),
                    command=h.get("command", ""),
                    blocking=h.get("blocking", True),
                    timeout_seconds=h.get("timeout_seconds", 30),
                ))

            # Parse post-commit runners
            runners = []
            for r in ci.get("post_commit_runners", []):
                runners.append(RunnerDefinition(
                    name=r.get("name", ""),
                    command=r.get("command", ""),
                    blocking=r.get("blocking", True),
                    timeout_seconds=r.get("timeout_seconds", 300),
                    produces_coverage=r.get("produces_coverage", False),
                ))

            # Parse coverage settings
            cov = ci.get("coverage", {})
            coverage_settings = CoverageSettings(
                minimum_overall=cov.get("minimum_overall", 80.0),
                minimum_new_code=cov.get("minimum_new_code", 90.0),
                fail_on_decrease=cov.get("fail_on_decrease", True),
            )

            config.ci = CISettings(
                pre_commit_timeout_seconds=ci.get("pre_commit_timeout_seconds", config.ci.pre_commit_timeout_seconds),
                post_commit_timeout_seconds=ci.get("post_commit_timeout_seconds", config.ci.post_commit_timeout_seconds),
                coverage_minimum=ci.get("coverage_minimum", config.ci.coverage_minimum),
                coverage_minimum_new_code=ci.get("coverage_minimum_new_code", config.ci.coverage_minimum_new_code),
                fail_on_coverage_decrease=ci.get("fail_on_coverage_decrease", config.ci.fail_on_coverage_decrease),
                pre_commit_hooks=hooks,
                post_commit_runners=runners,
                coverage=coverage_settings,
            )

        # Notifications
        if "notifications" in data:
            n = data["notifications"]
            config.notifications = NotificationConfig(
                webhook_url=n.get("webhook_url"),
                notify_on=n.get("notify_on", config.notifications.notify_on),
            )

        return config

    @classmethod
    def _apply_env_overrides(cls, config: "FeudConfig") -> "FeudConfig":
        """Apply environment variable overrides."""
        # API key
        if api_key := os.environ.get("ANTHROPIC_API_KEY"):
            config.anthropic_api_key = api_key

        # Project paths
        if project_repo := os.environ.get("FEUD_PROJECT_REPO"):
            config.project_repo = Path(project_repo)
        if orch_repo := os.environ.get("FEUD_ORCHESTRATOR_REPO"):
            config.orchestrator_repo = Path(orch_repo)

        # Project ID
        if project_id := os.environ.get("FEUD_PROJECT_ID"):
            config.project_id = project_id

        return config

    def validate(self) -> list[str]:
        """Validate configuration and return list of errors."""
        errors = []

        if not self.anthropic_api_key:
            errors.append("ANTHROPIC_API_KEY not set")

        if not self.project_id:
            errors.append("project_id not configured")

        if not self.project_repo.exists():
            errors.append(f"Project repository does not exist: {self.project_repo}")

        return errors

    def to_dict(self) -> dict[str, Any]:
        """Convert configuration to dictionary (for serialization)."""
        return {
            "project": {
                "id": self.project_id,
                "name": self.project_name,
                "project_repo": str(self.project_repo),
                "orchestrator_repo": str(self.orchestrator_repo),
            },
            "models": {
                "builder": self.models.builder,
                "adversary": self.models.adversary,
                "planning": self.models.planning,
                "spec_manager": self.models.spec_manager,
            },
            "agents": {
                "builder": {
                    "max_tokens_per_step": self.builder.max_tokens_per_step,
                    "temperature": self.builder.temperature,
                },
                "adversary": {
                    "batch_size": self.batching.max_batch_size,
                    "batch_timeout_seconds": self.batching.batch_timeout_seconds,
                },
            },
            "ci": {
                "pre_commit_timeout_seconds": self.ci.pre_commit_timeout_seconds,
                "post_commit_timeout_seconds": self.ci.post_commit_timeout_seconds,
                "coverage_minimum": self.ci.coverage_minimum,
            },
        }

    def save(self, path: Path) -> None:
        """Save configuration to a TOML file."""
        with open(path, "w") as f:
            toml.dump(self.to_dict(), f)


def load_config(config_path: Optional[Path] = None) -> FeudConfig:
    """
    Load Feud configuration from file.

    Convenience function that wraps FeudConfig.load().

    Args:
        config_path: Optional path to config file. If not provided,
                     looks for .feud/config.toml in current directory.

    Returns:
        Loaded FeudConfig instance

    Raises:
        FileNotFoundError: If explicit config_path doesn't exist
    """
    if config_path is not None and not config_path.exists():
        raise FileNotFoundError(f"Config file not found: {config_path}")

    return FeudConfig.load(config_path)
