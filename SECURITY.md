# Security Policy

## Reporting a Vulnerability

Please report security vulnerabilities **privately** rather than opening a public issue.

The preferred channel is GitHub's private security advisory feature:

1. Go to https://github.com/abwagner/quacking/security/advisories/new
2. Describe the vulnerability, reproduction steps, and impact.
3. We'll triage as quickly as we can.

If you cannot use GitHub advisories, contact the maintainers directly through any contact info listed on the repository profile.

## Supported Versions

Quacking is alpha (0.x). Only the latest `main` branch receives security fixes. There is no LTS or backporting policy yet.

## Scope

In scope:

- The Quacking framework code under `src/quacking/`.
- The benchmark runner under `benchmarks/`.
- Prompt-injection or jailbreak paths through the agent pipeline that could let a malicious specification cause unintended writes outside the target project directory.

Out of scope:

- Third-party dependencies (please report upstream).
- Issues that require the attacker to already control the user's Anthropic API key or local filesystem.
