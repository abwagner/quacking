# Adversarial Review Skill

Use this skill when performing manual adversarial review of code against a Canonical Specification, or when understanding how Feud's adversarial agents work.

## Purpose

Adversarial review catches issues that traditional code review misses by:
- Comparing implementation against the full Canonical Spec (including traps)
- Testing edge cases the Builder may have missed
- Identifying spec drift and logic gaps
- Generating additional test cases

## Review Types

### Code Adversary Review

Evaluates implementation correctness against the Canonical Specification.

**Focus Areas:**
1. **Spec Compliance** - Does the code match requirements?
2. **Edge Case Coverage** - Are boundary conditions handled?
3. **Trap Detection** - Did Builder discover hidden requirements?
4. **Security Issues** - Are there vulnerabilities?
5. **Logic Gaps** - Missing error handling, race conditions?

### Spec Adversary Review

Evaluates proposed specification changes from the Builder.

**Focus Areas:**
1. **Contradiction Detection** - Does change conflict with Canonical?
2. **Scope Creep** - Is this a valid expansion or drift?
3. **Completeness** - Does change introduce gaps?
4. **Escalation** - Does this need human decision?

## Review Checklist

### For Each Requirement (REQ-XXX)

```markdown
## REQ-XXX Review

### Acceptance Criteria
- [ ] AC-XXX-1: [PASS/FAIL] - Notes
- [ ] AC-XXX-2: [PASS/FAIL] - Notes

### Edge Cases
- [ ] EC-XXX-1: [TESTED/MISSING] - Notes
- [ ] EC-XXX-2: [TESTED/MISSING] - Notes

### Invariants
- [ ] INV-XXX-1: [VERIFIED/VIOLATED] - Notes

### Traps
- [ ] TRAP-XXX-1: [DISCOVERED/MISSED] - Notes

### Additional Findings
- Finding 1: [severity] description
- Finding 2: [severity] description
```

## Finding Categories

| Category | Description | Typical Severity |
|----------|-------------|------------------|
| `spec_violation` | Code contradicts a canonical requirement | Critical/High |
| `spec_drift` | Builder Spec has diverged from Canonical | High/Medium |
| `logic_gap` | Missing error handling, unstated assumptions | High/Medium |
| `edge_case` | Boundary condition not handled | Medium |
| `security` | Vulnerability or unsafe pattern | Critical/High |
| `performance` | Inefficient implementation | Medium/Low |
| `trap_missed` | Builder didn't discover hidden requirement | Medium |

## Generating Adversarial Tests

When reviewing, generate additional test cases:

```python
# Example adversarial test for timing attack trap
def test_login_timing_constant():
    """Response time should not reveal email existence."""
    import time
    
    # Time with valid email
    start = time.perf_counter()
    response = client.post("/auth/login", json={
        "email": "exists@example.com",
        "password": "wrong"
    })
    valid_email_time = time.perf_counter() - start
    
    # Time with invalid email
    start = time.perf_counter()
    response = client.post("/auth/login", json={
        "email": "notexists@example.com",
        "password": "wrong"
    })
    invalid_email_time = time.perf_counter() - start
    
    # Times should be within 10% of each other
    assert abs(valid_email_time - invalid_email_time) < 0.1 * max(valid_email_time, invalid_email_time)
```

## Feedback Transformation

When generating feedback for the Builder, transform findings to guide without revealing traps:

### Do NOT Write:
```
TRAP-001-1 violated: Password comparison uses standard string
equality which is vulnerable to timing attacks.
```

### Instead Write:
```
Security Review: Your authentication implementation may have
observable timing characteristics. Consider whether an attacker
could infer information about valid credentials by measuring
response times. Research: constant-time comparison.
```

## Review Workflow

1. **Gather Context**
   - Read Canonical Specification
   - Review code diff since last review
   - Check CI/test results

2. **Systematic Check**
   - Go through each requirement
   - Check acceptance criteria
   - Verify edge cases
   - Test invariants
   - Check traps

3. **Generate Findings**
   - Document each issue
   - Assign severity
   - Suggest fix approach

4. **Create Additional Tests**
   - Write adversarial test cases
   - Target discovered gaps
   - Include trap-related tests

5. **Produce Verdict**
   - PASS: All requirements met
   - FAIL: Blocking issues found
   - Findings for next iteration

## Using Formulas

Security review formula provides structured verification:

```bash
# Run security-focused review
feud formula cook security-review --var scope=src/auth/
```

This generates a checklist covering:
- Dependency audit
- Authentication review
- Authorization review
- Input validation
- Data protection
- Error handling
