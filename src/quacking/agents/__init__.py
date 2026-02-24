"""
Quacking Agent implementations.

This module contains the agent base classes and implementations for:
- Planning Agent: Creates build plans and derives builder specs
- Builder Agent: Implements features step by step
- Spec Reviewer: Evaluates proposed spec changes
- Code Reviewer: Reviews implementations against canonical spec
- Spec Manager: Processes reviewer output and generates feedback
"""

from quacking.agents.base import Agent, AgentError
from quacking.agents.builder import BuilderAgent
from quacking.agents.cc_builder import CCBuilderAgent
from quacking.agents.code_reviewer import CodeReviewerAgent
from quacking.agents.planning import PlanningAgent
from quacking.agents.spec_manager import SpecManagerAgent
from quacking.agents.spec_reviewer import SpecReviewerAgent

__all__ = [
    "Agent",
    "AgentError",
    "PlanningAgent",
    "BuilderAgent",
    "CCBuilderAgent",
    "SpecReviewerAgent",
    "CodeReviewerAgent",
    "SpecManagerAgent",
]
