"""
Specification Writing Skill for Quacking.

This skill guides users through creating canonical specifications
through conversational interaction. It generates structured markdown
with mermaid diagrams for architecture visualization.
"""

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any

from quacking.core.config import CLAUDE_SONNET_4_5


class SpecWriterPhase(Enum):
    """Phases of the specification writing workflow."""

    INIT = "init"
    CONVERSATION = "conversation"
    GENERATING = "generating"
    REVIEW = "review"
    FINALIZE = "finalize"


@dataclass
class Requirement:
    """A single requirement in the specification."""

    id: str
    title: str
    description: str
    acceptance_criteria: list[str] = field(default_factory=list)
    priority: str = "medium"  # high, medium, low


@dataclass
class Component:
    """A component in the system architecture."""

    name: str
    description: str
    responsibilities: list[str] = field(default_factory=list)
    dependencies: list[str] = field(default_factory=list)


@dataclass
class SpecWriterState:
    """State tracking for the specification writing session."""

    phase: SpecWriterPhase = SpecWriterPhase.INIT
    project_name: str = ""
    project_description: str = ""
    conversation_history: list[dict[str, Any]] = field(default_factory=list)
    requirements: list[Requirement] = field(default_factory=list)
    components: list[Component] = field(default_factory=list)
    constraints: list[str] = field(default_factory=list)
    edge_cases: list[str] = field(default_factory=list)
    spec_draft: str = ""
    output_path: Path | None = None


# System prompt for spec generation
SPEC_GENERATION_PROMPT = """You are helping create a canonical specification for a software project.

Based on the conversation, extract and generate a comprehensive specification in Markdown format.

The specification MUST include:

1. **Overview Section** with:
   - Project name and description
   - Goals and objectives
   - A mermaid architecture diagram

2. **Requirements Section** with:
   - Numbered requirements (REQ-001, REQ-002, etc.)
   - Each requirement has: title, description, acceptance criteria
   - Priority levels (high/medium/low)

3. **Architecture Section** with:
   - Component descriptions
   - A mermaid component diagram showing relationships
   - Data flow description

4. **Constraints Section** with:
   - Technical constraints
   - Business constraints
   - Performance requirements

5. **Edge Cases Section** with:
   - Known edge cases to handle
   - Error scenarios

Use mermaid diagrams for visualization. Example formats:

```mermaid
flowchart TB
    subgraph Frontend
        UI[User Interface]
    end
    subgraph Backend
        API[REST API]
        DB[(Database)]
    end
    UI --> API --> DB
```

```mermaid
sequenceDiagram
    participant User
    participant API
    participant DB
    User->>API: Request
    API->>DB: Query
    DB-->>API: Result
    API-->>User: Response
```

Generate a complete, professional specification based on the user's description.
"""


def generate_spec_template(state: SpecWriterState) -> str:
    """Generate a specification template from the current state."""
    timestamp = datetime.now().strftime("%Y-%m-%d")

    # Build requirements section
    req_section = ""
    for i, req in enumerate(state.requirements, 1):
        req_section += f"""
### REQ-{i:03d}: {req.title}

**Priority:** {req.priority.capitalize()}

{req.description}

**Acceptance Criteria:**
"""
        for ac in req.acceptance_criteria:
            req_section += f"- {ac}\n"

    # Build components section
    comp_section = ""
    for comp in state.components:
        comp_section += f"""
### {comp.name}

{comp.description}

**Responsibilities:**
"""
        for resp in comp.responsibilities:
            comp_section += f"- {resp}\n"

        if comp.dependencies:
            comp_section += "\n**Dependencies:**\n"
            for dep in comp.dependencies:
                comp_section += f"- {dep}\n"

    # Build constraints section
    constraints_section = ""
    for constraint in state.constraints:
        constraints_section += f"- {constraint}\n"

    # Build edge cases section
    edge_cases_section = ""
    for edge_case in state.edge_cases:
        edge_cases_section += f"- {edge_case}\n"

    # Generate mermaid diagram
    mermaid_diagram = generate_architecture_mermaid(state)

    spec = f"""# {state.project_name} - Canonical Specification

**Version:** 1.0
**Date:** {timestamp}
**Status:** Draft

---

## 1. Overview

{state.project_description}

### 1.1 Architecture Overview

```mermaid
{mermaid_diagram}
```

---

## 2. Requirements

{req_section if req_section else "_No requirements defined yet._"}

---

## 3. Architecture

{comp_section if comp_section else "_No components defined yet._"}

---

## 4. Constraints

{constraints_section if constraints_section else "_No constraints defined yet._"}

---

## 5. Edge Cases

{edge_cases_section if edge_cases_section else "_No edge cases defined yet._"}

---

## 6. Glossary

_Define key terms used in this specification._

---

## 7. Revision History

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | {timestamp} | Quacking Spec Writer | Initial draft |
"""
    return spec


def generate_architecture_mermaid(state: SpecWriterState) -> str:
    """Generate a mermaid diagram from components."""
    if not state.components:
        return """flowchart TB
    A[Component A] --> B[Component B]
    B --> C[Component C]

    style A fill:#e1f5fe
    style B fill:#fff3e0
    style C fill:#e8f5e9"""

    lines = ["flowchart TB"]

    # Add components
    for i, comp in enumerate(state.components):
        safe_name = comp.name.replace(" ", "_").replace("-", "_")
        lines.append(f"    {safe_name}[{comp.name}]")

    # Add relationships based on dependencies
    for comp in state.components:
        safe_name = comp.name.replace(" ", "_").replace("-", "_")
        for dep in comp.dependencies:
            safe_dep = dep.replace(" ", "_").replace("-", "_")
            lines.append(f"    {safe_dep} --> {safe_name}")

    return "\n".join(lines)


def parse_conversation_to_spec(
    conversation: str, project_name: str = "Untitled"
) -> SpecWriterState:
    """
    Parse a conversation/description into specification components.

    This is a simple parser - in production, this would use an LLM
    to extract structured data from the conversation.

    Args:
        conversation: The user's description/conversation
        project_name: Name for the project

    Returns:
        SpecWriterState with extracted components
    """
    state = SpecWriterState(
        phase=SpecWriterPhase.REVIEW,
        project_name=project_name,
        project_description=conversation,
    )

    # Add conversation to history
    state.conversation_history.append(
        {
            "role": "user",
            "content": conversation,
            "timestamp": datetime.now().isoformat(),
        }
    )

    return state


class SpecWriterSkill:
    """
    Interactive skill for writing canonical specifications.

    This skill helps users create comprehensive specifications through
    conversational interaction, generating structured markdown with
    mermaid diagrams for architecture visualization.

    Usage:
        skill = SpecWriterSkill()

        # Start with a description
        skill.process_input("I want to build a REST API for user management...")

        # Get the generated spec
        spec_md = skill.generate_spec()

        # Save it
        skill.save_spec(Path(".quacking/specs/canonical.md"))
    """

    def __init__(self) -> None:
        """Initialize the specification writer skill."""
        self.state = SpecWriterState()
        self._api_key: str | None = None

    def set_api_key(self, api_key: str) -> None:
        """Set the Anthropic API key for LLM-assisted generation."""
        self._api_key = api_key

    def start(self, project_name: str = "Untitled Project") -> None:
        """
        Start a new specification writing session.

        Args:
            project_name: Name of the project being specified
        """
        self.state = SpecWriterState(
            phase=SpecWriterPhase.CONVERSATION,
            project_name=project_name,
        )

    def process_input(self, user_input: str) -> str:
        """
        Process user input and update the specification state.

        Args:
            user_input: The user's description or response

        Returns:
            Acknowledgment or follow-up question
        """
        # Add to conversation history
        self.state.conversation_history.append(
            {
                "role": "user",
                "content": user_input,
                "timestamp": datetime.now().isoformat(),
            }
        )

        # Update project description
        if not self.state.project_description:
            self.state.project_description = user_input
        else:
            self.state.project_description += "\n\n" + user_input

        # Move to generating phase
        self.state.phase = SpecWriterPhase.GENERATING

        return "Got it! Processing your description..."

    def add_requirement(
        self,
        title: str,
        description: str,
        acceptance_criteria: list[str] | None = None,
        priority: str = "medium",
    ) -> None:
        """Add a requirement to the specification."""
        req_id = f"REQ-{len(self.state.requirements) + 1:03d}"
        self.state.requirements.append(
            Requirement(
                id=req_id,
                title=title,
                description=description,
                acceptance_criteria=acceptance_criteria or [],
                priority=priority,
            )
        )

    def add_component(
        self,
        name: str,
        description: str,
        responsibilities: list[str] | None = None,
        dependencies: list[str] | None = None,
    ) -> None:
        """Add a component to the architecture."""
        self.state.components.append(
            Component(
                name=name,
                description=description,
                responsibilities=responsibilities or [],
                dependencies=dependencies or [],
            )
        )

    def add_constraint(self, constraint: str) -> None:
        """Add a constraint to the specification."""
        self.state.constraints.append(constraint)

    def add_edge_case(self, edge_case: str) -> None:
        """Add an edge case to the specification."""
        self.state.edge_cases.append(edge_case)

    def generate_spec(self) -> str:
        """
        Generate the specification markdown.

        Returns:
            Complete specification in Markdown format
        """
        self.state.phase = SpecWriterPhase.REVIEW
        self.state.spec_draft = generate_spec_template(self.state)
        return self.state.spec_draft

    async def generate_spec_with_llm(self) -> str:
        """
        Generate specification using LLM for better extraction.

        Requires API key to be set via set_api_key().

        Returns:
            Complete specification in Markdown format
        """
        if not self._api_key:
            # Fall back to template-based generation
            return self.generate_spec()

        try:
            import anthropic

            client = anthropic.Anthropic(api_key=self._api_key)

            # Build conversation context
            conversation_text = "\n\n".join(
                [
                    f"User: {msg['content']}"
                    for msg in self.state.conversation_history
                    if msg["role"] == "user"
                ]
            )

            message = client.messages.create(
                model=CLAUDE_SONNET_4_5,
                max_tokens=8000,
                messages=[
                    {
                        "role": "user",
                        "content": f"{SPEC_GENERATION_PROMPT}\n\n---\n\nUser's project description:\n\n{conversation_text}\n\nGenerate the complete specification now:",
                    }
                ],
            )

            first_block = message.content[0]
            self.state.spec_draft = first_block.text if hasattr(first_block, "text") else ""
            self.state.phase = SpecWriterPhase.REVIEW
            return self.state.spec_draft

        except Exception:
            # Fall back to template
            return self.generate_spec()

    def save_spec(self, path: Path) -> Path:
        """
        Save the specification to a file.

        Args:
            path: Where to save the specification

        Returns:
            Path to the saved file
        """
        if not self.state.spec_draft:
            self.generate_spec()

        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.state.spec_draft)
        self.state.output_path = path
        self.state.phase = SpecWriterPhase.FINALIZE

        return path

    def get_progress(self) -> dict[str, Any]:
        """Get current progress through the skill workflow."""
        return {
            "phase": self.state.phase.value,
            "project_name": self.state.project_name,
            "requirements_count": len(self.state.requirements),
            "components_count": len(self.state.components),
            "constraints_count": len(self.state.constraints),
            "edge_cases_count": len(self.state.edge_cases),
            "has_draft": bool(self.state.spec_draft),
        }

    def get_state_dict(self) -> dict[str, Any]:
        """Get the current state as a dictionary for serialization."""
        return {
            "phase": self.state.phase.value,
            "project_name": self.state.project_name,
            "project_description": self.state.project_description,
            "conversation_history": self.state.conversation_history,
            "requirements": [
                {
                    "id": r.id,
                    "title": r.title,
                    "description": r.description,
                    "acceptance_criteria": r.acceptance_criteria,
                    "priority": r.priority,
                }
                for r in self.state.requirements
            ],
            "components": [
                {
                    "name": c.name,
                    "description": c.description,
                    "responsibilities": c.responsibilities,
                    "dependencies": c.dependencies,
                }
                for c in self.state.components
            ],
            "constraints": self.state.constraints,
            "edge_cases": self.state.edge_cases,
            "spec_draft": self.state.spec_draft,
        }

    def load_state_dict(self, data: dict[str, Any]) -> None:
        """Load state from a dictionary."""
        self.state = SpecWriterState(
            phase=SpecWriterPhase(data.get("phase", "init")),
            project_name=data.get("project_name", ""),
            project_description=data.get("project_description", ""),
            conversation_history=data.get("conversation_history", []),
            requirements=[Requirement(**r) for r in data.get("requirements", [])],
            components=[Component(**c) for c in data.get("components", [])],
            constraints=data.get("constraints", []),
            edge_cases=data.get("edge_cases", []),
            spec_draft=data.get("spec_draft", ""),
        )
