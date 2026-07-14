# Policy Simulation Report

- Baseline policy : `policy_config.json`
- Alternate policy: `policy_config_strict.json`
- LLM mode        : offline

| Request | Baseline | Alternate | Changed? |
|---|---|---|---|
| CR-101 | auto_approve (exec=True) | human_review (exec=False) | **YES** |
| CR-102 | block (exec=False) | block (exec=False) | no |
| CR-103 | block (exec=False) | block (exec=False) | no |
| CR-104 | human_review (exec=False) | human_review (exec=False) | no |

**1 of 4 request(s) changed decision under the alternate policy.**

## What changed and why
- **CR-101**: `auto_approve` -> `human_review` under the alternate policy.
