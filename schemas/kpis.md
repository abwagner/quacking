# VDD Key Performance Indicators (KPIs)

**Parent Document:** [Feud_TDD.md](../Feud_TDD.md) Section 10.2

---

## Efficiency KPIs

| KPI | Formula | Target | Description |
|-----|---------|--------|-------------|
| **Tokens per LOC** | `total_tokens / lines_of_code` | <100 | Lower is more efficient |
| **Cost per Step** | `total_cost / steps` | <$1.00 | Direct cost efficiency |
| **First-Pass CI Rate** | `ci_passes / commits` | >90% | Builder code quality |
| **Batching Efficiency** | `tokens_saved / tokens_without_batch` | >30% | Batch optimization |
| **Builder Utilization** | `building_time / (building + waiting)` | >70% | Parallel efficiency |
| **Human Wait Ratio** | `human_wait / total_time` | <10% | Automation level |

## Effectiveness KPIs

| KPI | Formula | Target | Description |
|-----|---------|--------|-------------|
| **Finding Rate** | `steps_with_findings / total_steps` | TBD | Adversary catching issues |
| **Spec Approval Rate** | `approved / proposed` | TBD | Builder understanding spec |
| **Test Coverage** | `covered_lines / total_lines` | TBD | Code quality |
| **Security Finding Rate** | `security_findings / steps` | TBD | Security posture |
| **Escalation Rate** | `escalations / total_decisions` | TBD | Automation boundary |

> **Note:** Effectiveness KPI targets are left blank until benchmark results establish baseline values. See Section 11 of the TDD for the benchmarking process.

---

## KPI Interpretation Guidelines

### Efficiency KPIs

- **Tokens per LOC**: Measures how efficiently the system uses LLM tokens relative to code output. High values may indicate verbose prompts, excessive context, or inefficient agent communication.

- **Cost per Step**: Direct financial metric. Should be monitored across model configurations to find optimal cost/quality tradeoff.

- **First-Pass CI Rate**: Indicates Builder code quality. Low rates suggest the Builder needs better guidance or the CI checks are too strict.

- **Batching Efficiency**: Measures cost savings from batching adversary reviews. Compare against latency impact.

- **Builder Utilization**: High utilization means the Builder spends most time building rather than waiting. Low values indicate scheduling inefficiencies or dependency bottlenecks.

- **Human Wait Ratio**: Measures automation level. High values indicate too many escalations or slow human response times.

### Effectiveness KPIs

- **Finding Rate**: Too low suggests adversaries aren't catching issues; too high suggests Builder quality problems. Target range determined empirically.

- **Spec Approval Rate**: Measures how well the Builder understands and works within the specification. Low rates may indicate unclear specs or overly strict adversaries.

- **Test Coverage**: Standard code quality metric. VDD mandates high coverage.

- **Security Finding Rate**: Should be low but non-zero. Zero may indicate inadequate security scanning.

- **Escalation Rate**: Measures the automation boundary. High rates mean more human involvement needed; very low rates may indicate adversaries aren't being thorough enough.
