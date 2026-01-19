"""
Feud - Verification-Driven Development (VDD) Framework

A multi-agent orchestration system for high-integrity software engineering
that eliminates code quality issues through generative adversarial loops.
"""

__version__ = "0.1.0"

from feud.core.orchestrator import VDDOrchestrator
from feud.core.config import FeudConfig

__all__ = ["VDDOrchestrator", "FeudConfig", "__version__"]
