"""
Quacking - Verification-Driven Development (VDD) Framework

A multi-agent orchestration system for high-integrity software engineering
that eliminates code quality issues through generative review loops.
"""

__version__ = "0.1.0"

from quacking.core.config import QuackingConfig
from quacking.core.orchestrator import VDDOrchestrator

__all__ = ["VDDOrchestrator", "QuackingConfig", "__version__"]
