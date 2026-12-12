# Templates: slice, handoff, QA report, VERIFICATION.md

Four templates for `mvp-slice`. Text in angle brackets is filled in at run time. Keep the
headings as written: the orchestrator and the other agent look for them.

## 1. Slice: `_agents_workspace/build/01_mvp-builder_slice.md`

```markdown
# Slice: <idea slug>

Target directory: <target_dir>
Date: <YYYY-MM-DD>
Source: riskiest assumption and cheapest next test from <path to final scorecard>

## Riskiest assumption
<one sentence>
Falsified if: <the observation that would show it is wrong>
Kind: <demand | technical>

## Demo path
1. <input the user provides or the command they run>
2. <what happens>
3. <the visible result>
Who sees it (demand assumptions only): <what the owner shows to whom; what response is a pass>

## Acceptance checks
| Id | Command | Expected observation | Tests |
|----|---------|----------------------|-------|
| AC-1 | `<command>` | <what the output must show> | full demo path |
| AC-2 | `<command>` | <what the output must show> | riskiest assumption |
| AC-3 | `<command>` | <what the output must show> | <module or behaviour> |

## Modules (dependency order, at most 5)
| # | Module | Files it owns | Depends on | Days |
|---|--------|---------------|------------|------|
| 1 | <name> | <paths> | none | <n> |
| 2 | <name> | <paths> | 1 | <n> |

## Contract table
| Id | Producer (file, function) | Consumer (file, function) | Shape | Units and conventions | One example |
|----|---------------------------|---------------------------|-------|------------------------|-------------|
| K-1 | <...> | <...> | <field names and types, file format, index> | <daily or annualized, bps or fraction, time zone, sign> | <a real row or value> |

## Cut list
- <feature>: <why it does not help test the assumption>

## Ten-day plan
| Day | Work | Exit condition |
|-----|------|----------------|
| 1 | Slice, contracts, walking skeleton | AC-1 runs end to end with stubs |
| 2-7 | <modules by day> | each module PASS in QA before the next starts |
| 8 | Integration from a clean environment | AC-1 PASS from a fresh copy |
| 9 | Demo, README, VERIFICATION.md | every README number in the claims-to-commands table |
| 10 | Buffer | fixes only |

## Stop conditions
- The riskiest assumption is falsified: stop and report the result.
- A blocker needs an owner decision: stop that part and list it below.
- A module fails QA after two fix rounds: stop and ask the owner (cut, accept with a documented
  defect, or stop).

## Owner decisions needed
- <account, key, paid service, data licence or new dependency>: <what it blocks>

## Blueprint (only when the architecture role was unavailable)
<file layout, module order, interfaces>
```

## 2. Handoff: `_agents_workspace/build/02_mvp-builder_module-<n>_handoff.md`

```markdown
# Handoff: module <n> (<name>), <build | fix round r>

## Files changed
- <path>: <what changed>

## Contracts implemented
- K-<id>: <producer or consumer side>, at <file>:<line>

## Commands to verify (run in this session)
| Command | Observed output |
|---------|-----------------|
| `<command>` | <counts and last lines as observed, not "passes"> |

## Known gaps
- <what does not work yet, or was moved to the cut list>

## Fix items (fix mode only)
| Report item | Change made | Where |
|-------------|-------------|-------|
| <QA check id or review item> | <what changed> | <file>:<line> |

## Departures from the blueprint
- <where and why, or "none">

## Integrity code touched
<"none", or which of signal timing, trial ledger, statistics changed, so the auditor preflight
is re-run>

## Owner decisions needed
- <or "none">
```

## 3. QA report: `_agents_workspace/build/02_qa-verifier_module-<n>_report.md`

```markdown
# QA report: module <n> (<name>)

Date: <YYYY-MM-DD>
Summary: <p> PASS, <f> FAIL, <u> UNVERIFIED

## Checks
| Check id | Verdict | Command run | Output excerpt |
|----------|---------|-------------|----------------|
| AC-3 | PASS | `<command>` | <excerpt> |
| K-1 | FAIL | `<command>` | <excerpt> |

## Failures
### K-1: <one-line description>
- Producer side: <file>:<line> emits <what>
- Consumer side: <file>:<line> expects <what>
- Fix request: <one specific change>

## Boundaries compared
- <K ids compared, with the neighbour modules>

## Boundaries not compared
- <K ids and why>

## Recheck <YYYY-MM-DD> (appended after a fix; earlier findings stay above)
| Check id | Verdict | Command run | Output excerpt |
|----------|---------|-------------|----------------|
```

The final report, `_agents_workspace/build/03_qa-verifier_final_report.md`, uses the same
Checks and Failures sections for every acceptance check and adds two sections:

```markdown
## Clean-environment run
How the environment was made: <fresh copy location, virtual environment, install command>
| Step (from the README) | Command | Observed result |
|------------------------|---------|-----------------|

## Claims to commands
| Claim the README will make | Command | Observed value | Date | Verdict |
|----------------------------|---------|----------------|------|---------|
```

When the `code-review` role ran on its fallback, the final report also has a section
"Code-quality pass" with the findings from that part of the boundary checklist.

## 4. `<target_dir>/VERIFICATION.md`

```markdown
# Verification

Everything below was run on <YYYY-MM-DD> in <environment: OS, interpreter version, how the
environment was created>. Source: the final QA report of this build.

## What was run
| Claim | Command | Observed value |
|-------|---------|----------------|
| <statement the README makes> | `<command>` | <value as observed> |

## Demo path from a clean environment
<the steps followed and what was observed at each>

## Riskiest assumption
<the assumption> : <supported | falsified | not yet testable>, because <observation>

## Not verified
| Item | Why |
|------|-----|
| <claim or check> | <FAIL with the open defect, or UNVERIFIED with the reason it could not be run> |

## Cut from this build
- <feature>

## How to re-run
`<the one command that repeats the main checks>`
```

Rules for this file: no row appears under "What was run" unless its verdict in the final QA
report is PASS; nothing is copied from an earlier run; a number carries its unit and the input
it was measured on.
