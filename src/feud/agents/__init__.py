"""
Feud Agent implementations.

This module contains the agent base classes and implementations for:
- Planning Agent: Creates build plans and derives builder specs
- Builder Agent: Implements features step by step
- Spec Reviewer: Evaluates proposed spec changes
- Code Reviewer: Reviews implementations against canonical spec
- Spec Manager: Processes reviewer output and generates feedback
"""

from feud.agents.base import Agent, AgentError
from feud.agents.builder import BuilderAgent
from feud.agents.code_reviewer import CodeReviewerAgent
from feud.agents.planning import PlanningAgent
from feud.agents.spec_manager import SpecManagerAgent
from feud.agents.spec_reviewer import SpecReviewerAgent

__all__ = [
    "Agent",
    "AgentError",
    "PlanningAgent",
    "BuilderAgent",
    "SpecReviewerAgent",
    "CodeReviewerAgent",
    "SpecManagerAgent",
]
