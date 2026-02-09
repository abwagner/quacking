# Planning Skill

Use this skill when planning new features, components, or significant changes to the Quacking codebase.

## Principles

### 1. Separate Files for Code and Pseudocode

- Write all code and pseudocode to separate, dedicated files
- Configuration should have its own files, not be embedded in documentation
- Pseudocode goes in `docs/pseudocode/` before implementation
- Implementation goes in `src/quacking/` with appropriate module structure

### 2. Comprehensive Test Scoping

- Scope all testing upfront during planning
- Ensure unit, regression, and integration tests are planned for all components
- Define test categories:
  - **Unit tests**: Individual functions/methods in isolation
  - **Integration tests**: Component interactions and API contracts
  - **Regression tests**: Known edge cases and previously fixed bugs
- Test files mirror source structure in `tests/unit/`, `tests/integration/`, `tests/regression/`

### 3. Minimize Document Size

- Optimize for context usage by keeping documents focused
- Optional or loosely tied subcomponents should have their own documents
- Large specifications should be split into:
  - Core document with essential information
  - Supplementary documents for details, examples, edge cases
- Use references/links rather than duplicating content

## Planning Workflow

When planning a new feature or component:

1. **Identify Scope**
   - What is the core functionality?
   - What are the dependencies?
   - What existing code will be affected?

2. **Create Pseudocode**
   - Write pseudocode to `docs/pseudocode/{component}.py`
   - Focus on interfaces, data flow, and key algorithms
   - Include type hints and docstrings

3. **Define Test Strategy**
   - List specific test cases for each category
   - Identify edge cases and error conditions
   - Note any fixtures or mocks needed

4. **Document Architecture Decisions**
   - Record key decisions and trade-offs
   - Note alternatives considered
   - Document integration points

5. **Estimate Implementation Order**
   - Identify dependencies between components
   - Suggest implementation sequence
   - Flag any blockers or unknowns

## File Organization

```
docs/
├── pseudocode/           # Pre-implementation sketches
│   └── {component}.py
├── {Feature}_Design.md   # Feature-specific design docs
└── Quacking_TDD.md          # Main technical design document

src/quacking/
├── core/                 # Core orchestration logic
├── agents/               # Agent implementations
├── skills/               # Interactive skill workflows
└── utils/                # Shared utilities

tests/
├── unit/                 # Unit tests
├── integration/          # Integration tests
└── regression/           # Regression tests
```

## Output Format

When using this skill, produce:

1. **Summary** - Brief description of what's being planned
2. **Files to Create/Modify** - List with paths
3. **Test Coverage Plan** - Tests needed per component
4. **Dependencies** - What this depends on, what depends on this
5. **Open Questions** - Anything requiring clarification
