---
name: review
description: Review the current diff - regression-guard for breakage, theory-reviewer for formulas/metrics/stats/ports (if gcp-research is installed), code-cleaner for style - and merge their findings.
argument-hint: [intent of the change]
allowed-tools: Bash, Read, Agent
---

Intent: $ARGUMENTS (if empty, ask for it in one line before starting)

1. `git diff --stat` and `git diff` for the changed files.
2. In parallel:
   - `regression-guard` (always; pass the intent);
   - `theory-reviewer` only if it exists and the diff touches metrics, losses, statistics, calibration, model ports or any formula;
   - `code-cleaner` on the changed `.py` files.
3. Merge into one list ordered by severity: WRONG/FAIL first, then UNCERTAIN, then style. Each with file:line and the proposed fix. Do not apply fixes to logic without asking the user.
