"""
VDD Pseudocode - Implementation sketches for the VDD Orchestrator.

These modules contain pseudocode/implementation sketches that illustrate
the design of the VDD system. They are not production-ready code.

Modules:
- work_scheduler: Queue structures and scheduling algorithm
- context_manager: Agent context isolation
- history_manager: Process history DAG
- orchestrator: Core orchestration loop
- metrics: Tracking schemas and KPIs
- benchmark: Comparative benchmarking framework
- github_sync: GitHub Projects integration
"""

from .work_scheduler import (
    BuildQueueItem,
    ReviewQueueItem,
    ReviewBatch,
    CIResults,
    CIManager,
    WorkScheduler,
)

from .context_manager import (
    BuilderContext,
    SpecAdvContext,
    CodeAdvContext,
    ContextManager,
)

from .history_manager import (
    NodeType,
    HistoryNode,
    HistoryManager,
)

from .orchestrator import (
    VDDOrchestrator,
    Config,
    ProjectResult,
)

from .metrics import (
    StepMetrics,
    ProjectMetrics,
    AgentMetrics,
    StepTrackingRecord,
    GitMetricsStore,
)

from .benchmark import (
    BenchmarkRun,
    BenchmarkSuite,
    ComparisonReport,
)

from .github_sync import (
    GitHubConfig,
    GitHubProjectsSync,
    StatusUpdate,
)
