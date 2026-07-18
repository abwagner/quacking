"""
Configuration management for Quacking VDD Framework.

Supports configuration via:
- Configuration file (.quacking/config.toml)
- Environment variables (loaded from .env if present)
- Programmatic configuration
"""

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import toml
from dotenv import find_dotenv, load_dotenv

# =============================================================================
# MODEL SPECIFICATIONS (Single Source of Truth)
# =============================================================================

# Current model versions - update these when new versions are released
CLAUDE_OPUS_4_6 = "claude-opus-4-6"
CLAUDE_SONNET_4_6 = "claude-sonnet-4-6"
CLAUDE_SONNET_4_5 = "claude-sonnet-4-5-20250929"
CLAUDE_HAIKU_4_5 = "claude-haiku-4-5-20251001"

# Legacy model constants (for backwards compatibility)
CLAUDE_OPUS_4_5 = "claude-opus-4-5-20251101"

# Model pricing per 1M tokens (USD)
MODEL_PRICING = {
    CLAUDE_OPUS_4_6: {"input": 5.00, "output": 25.00},
    CLAUDE_SONNET_4_5: {"input": 3.00, "output": 15.00},
    CLAUDE_HAIKU_4_5: {"input": 1.00, "output": 5.00},
    # Legacy model names (for backwards compatibility)
    CLAUDE_OPUS_4_5: {"input": 5.00, "output": 25.00},
    "claude-opus-4": {"input": 5.00, "output": 25.00},
    "claude-sonnet-4": {"input": 3.00, "output": 15.00},
    "claude-haiku-4": {"input": 1.00, "output": 5.00},
}

# Model context window limits (tokens)
MODEL_CONTEXT_LIMITS = {
    CLAUDE_OPUS_4_6: 200000,
    CLAUDE_SONNET_4_5: 200000,
    CLAUDE_HAIKU_4_5: 200000,
    # Legacy model names (for backwards compatibility)
    CLAUDE_OPUS_4_5: 200000,
    "claude-opus-4": 200000,
    "claude-sonnet-4": 200000,
    "claude-haiku-4": 200000,
}

# Model max output tokens
MODEL_MAX_OUTPUT_TOKENS = {
    CLAUDE_OPUS_4_6: 32000,
    CLAUDE_SONNET_4_6: 64000,
    CLAUDE_SONNET_4_5: 64000,
    CLAUDE_HAIKU_4_5: 8192,
    # Legacy model names
    CLAUDE_OPUS_4_5: 32000,
    "claude-opus-4": 32000,
    "claude-sonnet-4": 64000,
    "claude-haiku-4": 8192,
}

# Default pricing for unknown models (Sonnet-tier)
DEFAULT_PRICING = {"input": 3.00, "output": 15.00}
DEFAULT_CONTEXT_LIMIT = 200000
DEFAULT_MAX_OUTPUT_TOKENS = 16000


def get_model_pricing(model: str) -> dict[str, float]:
    """
    Get pricing for a model.

    Args:
        model: Model name or identifier

    Returns:
        Dict with 'input' and 'output' prices per 1M tokens
    """
    if model in MODEL_PRICING:
        return MODEL_PRICING[model]

    # Check partial matches for versioned model names
    model_lower = model.lower()
    if "opus" in model_lower:
        return MODEL_PRICING[CLAUDE_OPUS_4_6]
    elif "haiku" in model_lower:
        return MODEL_PRICING[CLAUDE_HAIKU_4_5]
    elif "sonnet" in model_lower or "claude" in model_lower:
        return MODEL_PRICING[CLAUDE_SONNET_4_5]

    return DEFAULT_PRICING


def get_model_context_limit(model: str) -> int:
    """
    Get context window limit for a model.

    Args:
        model: Model name or identifier

    Returns:
        Context window size in tokens
    """
    if model in MODEL_CONTEXT_LIMITS:
        return MODEL_CONTEXT_LIMITS[model]

    # Check partial matches for versioned model names
    model_lower = model.lower()
    if "claude" in model_lower:
        return DEFAULT_CONTEXT_LIMIT

    # Conservative default for unknown models
    return 100000


def get_model_max_output_tokens(model: str) -> int:
    """Get max output tokens for a model."""
    if model in MODEL_MAX_OUTPUT_TOKENS:
        return MODEL_MAX_OUTPUT_TOKENS[model]

    model_lower = model.lower()
    if "opus" in model_lower:
        return MODEL_MAX_OUTPUT_TOKENS[CLAUDE_OPUS_4_6]
    elif "haiku" in model_lower:
        return MODEL_MAX_OUTPUT_TOKENS[CLAUDE_HAIKU_4_5]
    elif "sonnet" in model_lower:
        return MODEL_MAX_OUTPUT_TOKENS[CLAUDE_SONNET_4_6]

    return DEFAULT_MAX_OUTPUT_TOKENS


def calculate_cost(
    model: str,
    input_tokens: int,
    output_tokens: int,
    cache_creation_tokens: int = 0,
    cache_read_tokens: int = 0,
) -> float:
    """
    Calculate the cost of an API call with prompt caching support.

    Anthropic prompt caching pricing:
    - Cache writes (creation): 1.25x base input price
    - Cache reads: 0.1x base input price (90% discount)
    - Regular input: 1x base input price

    Args:
        model: Model name
        input_tokens: Number of input tokens (non-cached)
        output_tokens: Number of output tokens
        cache_creation_tokens: Tokens written to cache (1.25x cost)
        cache_read_tokens: Tokens read from cache (0.1x cost)

    Returns:
        Cost in USD
    """
    pricing = get_model_pricing(model)
    base_input_price = pricing["input"]

    # Regular input tokens at base price
    # Note: input_tokens from API already excludes cache tokens
    regular_input_cost = (input_tokens / 1_000_000) * base_input_price

    # Cache write tokens at 1.25x
    cache_write_cost = (cache_creation_tokens / 1_000_000) * base_input_price * 1.25

    # Cache read tokens at 0.1x (90% discount)
    cache_read_cost = (cache_read_tokens / 1_000_000) * base_input_price * 0.1

    # Output tokens
    output_cost = (output_tokens / 1_000_000) * pricing["output"]

    return regular_input_cost + cache_write_cost + cache_read_cost + output_cost


# =============================================================================
# MODEL CONFIGURATION
# =============================================================================


@dataclass
class ModelConfig:
    """Configuration for AI model usage."""

    builder: str = CLAUDE_OPUS_4_6
    reviewer: str = CLAUDE_OPUS_4_6
    planning: str = CLAUDE_OPUS_4_6
    spec_manager: str = CLAUDE_OPUS_4_6
    analysis: str = CLAUDE_HAIKU_4_5  # Lightweight model for step analysis/classification


@dataclass
class AgentRuntimeConfig:
    """Select the transport used for role invocations."""

    provider: str = "anthropic"
    claude_executable: str = "claude"
    timeout_seconds: float = 900.0
    openai_api_key: str = ""
    openai_base_url: str | None = None
    umans_api_key: str = ""
    umans_base_url: str = "https://api.code.umans.ai/v1"


@dataclass
class PlaneTrackingConfig:
    """Optional Plane synchronization settings."""

    enabled: bool = False
    base_url: str = "https://plane.swagner.tech"
    workspace: str = ""
    project_id: str = ""
    api_key: str = ""


@dataclass
class PlanningAgentConfig:
    """Configuration for the Planning Agent."""

    max_tokens: int = 32000  # Large specs need full 32K for build_plan + ci_config + builder_spec
    temperature: float = 0.7


@dataclass
class BuilderAgentConfig:
    """Configuration for the Builder Agent."""

    max_tokens_per_step: int | None = None  # None = use model's max output tokens
    temperature: float = 0.7
    max_retries: int = 3


@dataclass
class CCBuilderConfig:
    """Configuration for Claude Code (Agent SDK) builder backend.

    When enabled, the builder uses Claude Agent SDK's query() function
    instead of direct Anthropic API calls. The CC builder reads, writes,
    edits, and tests files directly using Claude Code's native tools.

    Authentication modes:
    - use_api_key_auth=False (default): Strips ANTHROPIC_API_KEY so the SDK
      subprocess falls back to OAuth/subscription auth (e.g., Claude Max plan).
    - use_api_key_auth=True: Passes ANTHROPIC_API_KEY to the SDK subprocess
      for per-token API billing. Required in environments without OAuth login.
    """

    enabled: bool = True
    use_api_key_auth: bool = False
    max_turns_per_step: int = 50
    max_budget_per_step_usd: float = 5.0
    allowed_tools: list[str] = field(
        default_factory=lambda: ["Read", "Write", "Edit", "Bash", "Glob", "Grep"]
    )
    allow_builder_testing: bool = True
    fallback_to_standard: bool = True
    sandbox_deny_paths: list[str] = field(
        default_factory=lambda: ["canonical_spec.md", "canonical-spec.md", ".quacking/"]
    )


@dataclass
class ReviewerConfig:
    """Configuration for Reviewer Agents."""

    temperature: float = 0.3
    max_tokens: int = 16000  # Sonnet 4 max is 64000, but 16k is plenty


# =============================================================================
# BATCHING CONFIGURATION
# =============================================================================


@dataclass
class BatchingConfig:
    """
    Configuration for reviewer batching.

    Batching combines multiple code reviews into a single API call,
    sharing the canonical spec and system prompt across reviews.
    This reduces API costs significantly for batched items.

    Default max_batch_size of 5 balances cost savings with context limits.
    Can be increased to 7 for projects with smaller diffs per step.
    """

    # Core parameters
    max_batch_size: int = 5  # Increased from 3 for better cost efficiency
    batch_timeout_seconds: int = 300
    min_batch_for_savings: int = 2

    # Bypass conditions
    critical_path_bypass: bool = True
    high_complexity_bypass: bool = True
    high_complexity_loc_threshold: int = 500
    different_component_bypass: bool = False

    # Context limits (150K tokens supports ~5-7 reviews with typical diffs)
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
# FORMULA CONFIGURATION
# =============================================================================


@dataclass
class FormulaConfig:
    """Configuration for formula usage in planning."""

    # Formula to use as template for build plan
    name: str | None = None
    # Variables to pass to the formula
    variables: dict[str, str] = field(default_factory=dict)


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

    webhook_url: str | None = None
    notify_on: list[str] = field(
        default_factory=lambda: [
            "escalation.created",
            "project.complete",
            "step.failed",
        ]
    )


# =============================================================================
# MAIN CONFIGURATION
# =============================================================================


@dataclass
class QuackingConfig:
    """Main configuration for the Quacking orchestrator."""

    # Project info
    project_id: str = ""
    project_name: str = ""
    project_repo: Path = field(default_factory=lambda: Path("./project"))
    orchestrator_repo: Path = field(default_factory=lambda: Path("./orchestrator"))

    # Models
    models: ModelConfig = field(default_factory=ModelConfig)
    runtime: AgentRuntimeConfig = field(default_factory=AgentRuntimeConfig)
    plane: PlaneTrackingConfig = field(default_factory=PlaneTrackingConfig)

    # Agent settings
    planning: PlanningAgentConfig = field(default_factory=PlanningAgentConfig)
    builder: BuilderAgentConfig = field(default_factory=BuilderAgentConfig)
    reviewer: ReviewerConfig = field(default_factory=ReviewerConfig)
    batching: BatchingConfig = field(default_factory=BatchingConfig)

    # CI/CD
    ci: CISettings = field(default_factory=CISettings)

    # Formula
    formula: FormulaConfig = field(default_factory=FormulaConfig)

    # Context management
    context: ContextConfig = field(default_factory=ContextConfig)

    # Decomposition
    decomposition_enabled: bool = True
    decomposition_threshold: int = 12  # Minimum steps before considering decomposition

    # Notifications
    notifications: NotificationConfig = field(default_factory=NotificationConfig)

    # API settings
    anthropic_api_key: str = field(default_factory=str)
    use_batch_api: bool = False  # Set True for Anthropic's Batch API (50% cost savings, async)

    # Claude Code builder (opt-in)
    cc_builder: CCBuilderConfig = field(default_factory=CCBuilderConfig)

    # CC SDK transport: routes all agent API calls through Claude Code SDK
    # instead of direct Anthropic API (free with Max subscription)
    cc_sdk_transport: bool = False

    def __post_init__(self) -> None:
        """Load API key after initialization."""
        if not self.anthropic_api_key:
            self._load_api_key()

    def _load_api_key(self) -> None:
        """Load API key from environment."""
        from quacking.core.auth import get_api_key

        api_key = get_api_key()
        if api_key:
            self.anthropic_api_key = api_key

    @classmethod
    def load(cls, config_path: Path | None = None) -> "QuackingConfig":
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
            # Check .quacking/config.toml first, then .feud/config.toml (legacy), then user config
            for path in [
                Path(".quacking") / "config.toml",
                Path(".feud") / "config.toml",  # backward compat
                Path.home() / ".config" / "quacking" / "config.toml",
            ]:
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
    def _load_from_file(cls, path: Path) -> "QuackingConfig":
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

        # Paths section (alternative location for repo paths)
        if "paths" in data:
            paths = data["paths"]
            if "project_repo" in paths:
                config.project_repo = Path(paths["project_repo"])
            if "orchestrator_repo" in paths:
                config.orchestrator_repo = Path(paths["orchestrator_repo"])

        # API settings
        if "api" in data:
            api = data["api"]
            config.use_batch_api = api.get("use_batch_api", config.use_batch_api)

        # Model settings
        if "models" in data:
            models = data["models"]
            config.models = ModelConfig(
                builder=models.get("builder", config.models.builder),
                reviewer=models.get("reviewer", models.get("adversary", config.models.reviewer)),
                planning=models.get("planning", config.models.planning),
                spec_manager=models.get("spec_manager", config.models.spec_manager),
                analysis=models.get("analysis", config.models.analysis),
            )

        if "runtime" in data:
            runtime = data["runtime"]
            config.runtime = AgentRuntimeConfig(
                provider=runtime.get("provider", config.runtime.provider),
                claude_executable=runtime.get(
                    "claude_executable", config.runtime.claude_executable
                ),
                timeout_seconds=runtime.get("timeout_seconds", config.runtime.timeout_seconds),
                openai_api_key=runtime.get("openai_api_key", config.runtime.openai_api_key),
                openai_base_url=runtime.get("openai_base_url", config.runtime.openai_base_url),
                umans_api_key=runtime.get("umans_api_key", config.runtime.umans_api_key),
                umans_base_url=runtime.get("umans_base_url", config.runtime.umans_base_url),
            )

        if "plane" in data:
            plane = data["plane"]
            config.plane = PlaneTrackingConfig(
                enabled=plane.get("enabled", False), base_url=plane.get("base_url", config.plane.base_url),
                workspace=plane.get("workspace", ""), project_id=plane.get("project_id", ""),
            )

        # Agent settings
        if "agents" in data:
            if "planning" in data["agents"]:
                p = data["agents"]["planning"]
                config.planning = PlanningAgentConfig(
                    max_tokens=p.get("max_tokens", config.planning.max_tokens),
                    temperature=p.get("temperature", config.planning.temperature),
                )
            if "builder" in data["agents"]:
                b = data["agents"]["builder"]
                config.builder = BuilderAgentConfig(
                    max_tokens_per_step=b.get(
                        "max_tokens_per_step", config.builder.max_tokens_per_step
                    ),
                    temperature=b.get("temperature", config.builder.temperature),
                    max_retries=b.get("max_retries", config.builder.max_retries),
                )
            # Support both "reviewer" (new) and "adversary" (legacy) keys
            _reviewer_data = data["agents"].get("reviewer", data["agents"].get("adversary"))
            if _reviewer_data is not None:
                a = _reviewer_data
                config.reviewer = ReviewerConfig(
                    temperature=a.get("temperature", config.reviewer.temperature),
                    max_tokens=a.get("max_tokens", config.reviewer.max_tokens),
                )
                # Batching config is also under reviewer
                config.batching = BatchingConfig(
                    max_batch_size=a.get("batch_size", config.batching.max_batch_size),
                    batch_timeout_seconds=a.get(
                        "batch_timeout_seconds", config.batching.batch_timeout_seconds
                    ),
                )

        # CI settings
        if "ci" in data:
            ci = data["ci"]

            # Parse pre-commit hooks
            hooks = []
            for h in ci.get("pre_commit_hooks", []):
                hooks.append(
                    HookDefinition(
                        name=h.get("name", ""),
                        command=h.get("command", ""),
                        blocking=h.get("blocking", True),
                        timeout_seconds=h.get("timeout_seconds", 30),
                    )
                )

            # Parse post-commit runners
            runners = []
            for r in ci.get("post_commit_runners", []):
                runners.append(
                    RunnerDefinition(
                        name=r.get("name", ""),
                        command=r.get("command", ""),
                        blocking=r.get("blocking", True),
                        timeout_seconds=r.get("timeout_seconds", 300),
                        produces_coverage=r.get("produces_coverage", False),
                    )
                )

            # Parse coverage settings
            cov = ci.get("coverage", {})
            coverage_settings = CoverageSettings(
                minimum_overall=cov.get("minimum_overall", 80.0),
                minimum_new_code=cov.get("minimum_new_code", 90.0),
                fail_on_decrease=cov.get("fail_on_decrease", True),
            )

            config.ci = CISettings(
                pre_commit_timeout_seconds=ci.get(
                    "pre_commit_timeout_seconds", config.ci.pre_commit_timeout_seconds
                ),
                post_commit_timeout_seconds=ci.get(
                    "post_commit_timeout_seconds", config.ci.post_commit_timeout_seconds
                ),
                coverage_minimum=ci.get("coverage_minimum", config.ci.coverage_minimum),
                coverage_minimum_new_code=ci.get(
                    "coverage_minimum_new_code", config.ci.coverage_minimum_new_code
                ),
                fail_on_coverage_decrease=ci.get(
                    "fail_on_coverage_decrease", config.ci.fail_on_coverage_decrease
                ),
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

        # Formula configuration
        if "formula" in data:
            f = data["formula"]
            config.formula = FormulaConfig(
                name=f.get("name"),
                variables=f.get("variables", {}),
            )

        # CC SDK transport configuration
        if "cc_sdk" in data:
            cc_sdk = data["cc_sdk"]
            config.cc_sdk_transport = cc_sdk.get("transport", config.cc_sdk_transport)

        # CC Builder configuration
        if "cc_builder" in data:
            cc = data["cc_builder"]
            config.cc_builder = CCBuilderConfig(
                enabled=cc.get("enabled", True),
                use_api_key_auth=cc.get("use_api_key_auth", False),
                max_turns_per_step=cc.get("max_turns_per_step", 50),
                max_budget_per_step_usd=cc.get("max_budget_per_step_usd", 5.0),
                allowed_tools=cc.get(
                    "allowed_tools",
                    ["Read", "Write", "Edit", "Bash", "Glob", "Grep"],
                ),
                allow_builder_testing=cc.get("allow_builder_testing", True),
                fallback_to_standard=cc.get("fallback_to_standard", True),
                sandbox_deny_paths=cc.get(
                    "sandbox_deny_paths",
                    ["canonical_spec.md", "canonical-spec.md", ".quacking/"],
                ),
            )

        return config

    @classmethod
    def _apply_env_overrides(cls, config: "QuackingConfig") -> "QuackingConfig":
        """Apply environment variable overrides (loads .env if present)."""
        # Load .env — search upward from CWD (won't override existing env vars)
        load_dotenv(find_dotenv(usecwd=True))

        # API key
        if api_key := os.environ.get("ANTHROPIC_API_KEY"):
            config.anthropic_api_key = api_key

        # Project paths (new env var with legacy fallback)
        if project_repo := (
            os.environ.get("QUACKING_PROJECT_REPO") or os.environ.get("FEUD_PROJECT_REPO")
        ):
            config.project_repo = Path(project_repo)
        if orch_repo := (
            os.environ.get("QUACKING_ORCHESTRATOR_REPO") or os.environ.get("FEUD_ORCHESTRATOR_REPO")
        ):
            config.orchestrator_repo = Path(orch_repo)

        # Project ID
        if project_id := (
            os.environ.get("QUACKING_PROJECT_ID") or os.environ.get("FEUD_PROJECT_ID")
        ):
            config.project_id = project_id

        # Batch API mode (default: True for 50% cost savings)
        if batch_api := (
            os.environ.get("QUACKING_USE_BATCH_API") or os.environ.get("FEUD_USE_BATCH_API")
        ):
            config.use_batch_api = batch_api.lower() in ("true", "1", "yes")

        # CC SDK transport mode
        if cc_sdk_env := os.environ.get("QUACKING_CC_SDK_TRANSPORT"):
            config.cc_sdk_transport = cc_sdk_env.lower() in ("true", "1", "yes")

        if runtime_provider := os.environ.get("QUACKING_AGENT_RUNTIME"):
            config.runtime.provider = runtime_provider
        if openai_api_key := os.environ.get("OPENAI_API_KEY"):
            config.runtime.openai_api_key = openai_api_key
        if umans_api_key := os.environ.get("UMANS_API_KEY"):
            config.runtime.umans_api_key = umans_api_key
        config.plane.api_key = os.environ.get("PLANE_API_KEY", config.plane.api_key)
        config.plane.workspace = os.environ.get("PLANE_WORKSPACE", config.plane.workspace)

        # CC Builder mode
        if cc_builder_env := os.environ.get("QUACKING_CC_BUILDER"):
            if cc_builder_env.lower() in ("1", "true", "yes"):
                config.cc_builder.enabled = True
            elif cc_builder_env.lower() in ("0", "false", "no"):
                config.cc_builder.enabled = False

        # CC Builder API key auth mode
        if cc_api_key_auth := os.environ.get("QUACKING_CC_BUILDER_API_KEY_AUTH"):
            if cc_api_key_auth.lower() in ("1", "true", "yes"):
                config.cc_builder.use_api_key_auth = True
            elif cc_api_key_auth.lower() in ("0", "false", "no"):
                config.cc_builder.use_api_key_auth = False

        return config

    def validate(self) -> list[str]:
        """Validate configuration and return list of errors."""
        errors = []

        if not self.anthropic_api_key:
            if self.runtime.provider == "anthropic":
                errors.append("ANTHROPIC_API_KEY not set")

        if self.runtime.provider not in {"anthropic", "claude_print", "openai", "umans"}:
            errors.append(f"Unknown agent runtime provider: {self.runtime.provider}")
        if self.runtime.provider == "openai" and not self.runtime.openai_api_key:
            errors.append("OPENAI_API_KEY not set")
        if self.runtime.provider == "umans" and not self.runtime.umans_api_key:
            errors.append("UMANS_API_KEY not set")
        if self.plane.enabled and not all((self.plane.workspace, self.plane.project_id, self.plane.api_key)):
            errors.append("Plane tracking requires workspace, project_id, and PLANE_API_KEY")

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
            "api": {
                "use_batch_api": self.use_batch_api,
            },
            "models": {
                "builder": self.models.builder,
                "reviewer": self.models.reviewer,
                "planning": self.models.planning,
                "spec_manager": self.models.spec_manager,
                "analysis": self.models.analysis,
            },
            "runtime": {
                "provider": self.runtime.provider,
                "claude_executable": self.runtime.claude_executable,
                "timeout_seconds": self.runtime.timeout_seconds,
                "openai_base_url": self.runtime.openai_base_url,
                "umans_base_url": self.runtime.umans_base_url,
            },
            "agents": {
                "planning": {
                    "max_tokens": self.planning.max_tokens,
                    "temperature": self.planning.temperature,
                },
                "builder": {
                    "max_tokens_per_step": self.builder.max_tokens_per_step,
                    "temperature": self.builder.temperature,
                },
                "reviewer": {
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


def load_config(config_path: Path | None = None) -> QuackingConfig:
    """
    Load Quacking configuration from file.

    Convenience function that wraps QuackingConfig.load().

    Args:
        config_path: Optional path to config file. If not provided,
                     looks for .quacking/config.toml in current directory.

    Returns:
        Loaded QuackingConfig instance

    Raises:
        FileNotFoundError: If explicit config_path doesn't exist
    """
    if config_path is not None and not config_path.exists():
        raise FileNotFoundError(f"Config file not found: {config_path}")

    return QuackingConfig.load(config_path)
