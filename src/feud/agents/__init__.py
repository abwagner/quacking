"""
Feud Agent implementations.

This module contains the agent base classes and implementations for:
- Planning Agent: Creates build plans and derives builder specs
- Builder Agent: Implements features step by step
- Spec Adversary: Evaluates proposed spec changes
- Code Adversary: Reviews implementations against canonical spec
- Spec Manager: Processes adversary output and generates feedback
"""

from feud.agents.base import Agent, AgentError
from feud.agents.builder import BuilderAgent
from feud.agents.code_adversary import CodeAdversaryAgent
from feud.agents.planning import PlanningAgent
from feud.agents.spec_adversary import SpecAdversaryAgent
from feud.agents.spec_manager import SpecManagerAgent

__all__ = [
    "Agent",
    "AgentError",
    "PlanningAgent",
    "BuilderAgent",
    "SpecAdversaryAgent",
    "CodeAdversaryAgent",
    "SpecManagerAgent",
]
