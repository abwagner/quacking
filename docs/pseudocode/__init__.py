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

from .benchmark import (
    BenchmarkRun,
    BenchmarkSuite,
    ComparisonReport,
)
from .context_manager import (
    BuilderContext,
    CodeAdvContext,
    ContextManager,
    SpecAdvContext,
)
from .github_sync import (
    GitHubConfig,
    GitHubProjectsSync,
    StatusUpdate,
)
from .history_manager import (
    HistoryManager,
    HistoryNode,
    NodeType,
)
from .metrics import (
    AgentMetrics,
    GitMetricsStore,
    ProjectMetrics,
    StepMetrics,
    StepTrackingRecord,
)
from .orchestrator import (
    Config,
    ProjectResult,
    VDDOrchestrator,
)
from .work_scheduler import (
    BuildQueueItem,
    CIManager,
    CIResults,
    ReviewBatch,
    ReviewQueueItem,
    WorkScheduler,
)
