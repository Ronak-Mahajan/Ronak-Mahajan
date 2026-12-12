# Spawn prompts

One frame for every spawn, then what to fill in for each agent and mode, then the briefs for
the registry role agents. Runtime values are written in angle brackets; replace every one
before sending.

## Contents

1. The frame
2. Rules for every prompt
3. opportunity-scout
4. fact-checker
5. idea-judge
6. application-writer
7. mvp-builder
8. qa-verifier
9. quant-researcher
10. backtest-auditor
11. Role agents

## 1. The frame

```text
<opener>
You are a spawned agent: do this task and return. Do not invoke the venture-lab-orchestrator skill.
Mode: <mode>. Workflow: <A, B or C>. Today's date: <YYYY-MM-DD>.
Load first (Skill tool, or Read .claude/skills/<skill>/SKILL.md if the tool is not available):
<skills>.
Read:
- <input path>
Write:
- <output path>
For this spawn: <specifics from the tables below>
Roles running on a fallback in this run: <list, or "none">.
Return a receipt of at most 10 lines: status (done, partial or failed); files written; counts;
gaps and anything you could not do. Findings go in the files, not in the receipt.
```

The opener depends on how the agent is spawned:

| Agents | Spawn with | Opener |
|--------|-----------|--------|
| `opportunity-scout`, `idea-judge`, `application-writer`, `mvp-builder`, `quant-researcher` | their own subagent type | `You are the <agent> agent of the venture-lab harness.` |
| `fact-checker`, `qa-verifier`, `backtest-auditor` | `general-purpose` | `Read .claude/agents/<agent>.md and act as that agent.` |
| any agent whose own type is not offered in this session | `general-purpose` | `Read .claude/agents/<agent>.md and act as that agent.` |

The reviewers run as `general-purpose` on purpose: they need the shell and the web, and a
reviewer that cannot run a command can only read the producer's account of it.

## 2. Rules for every prompt

- **Say that the agent is spawned.** Every prompt carries the second line of the frame. Put
  the same line at the top of each role-agent brief when you send it (the briefs in section 11
  and the ones kept in the skills). `CLAUDE.md` sends each session in this repo to the
  orchestrator, and a spawned agent that obeyed it would start the team again instead of doing
  its task.
- **Paths, not contents.** Name the files; do not paste them. The agent reads what it needs,
  and the orchestrator's context stays small.
- **A reviewer gets records, not the pitch.** The `fact-checker` receives claim files only,
  never the candidate briefs. The red-team roles receive the brief and VERIFIED claims only.
- **Name the mode and every output path.** An agent that has to guess a file name writes one
  that nothing downstream reads.
- **Give the date.** Agents cannot know it, and retrieval dates and freshness windows depend
  on it.
- **Parallel spawns go in one message,** each with `run_in_background: true`. Each parallel
  agent writes only files that carry its own lane, batch, idea or module id.
- **No personal details.** Prompts refer to `README.md` for founder facts; they do not repeat
  them. Nothing about the owner goes into a web search or an outside tool.
- **On a retry,** send the same prompt plus one line: what failed last time.

## 3. opportunity-scout

Skills: `claim-verification`, `idea-scorecard` (candidate brief fields and hard gates only).
Workspace: `_agents_workspace/scout/`.

| Mode | Read | Write | For this spawn |
|------|------|-------|----------------|
| scout | `00_input/brief.md` | `01_scout_<lane>_candidates.md`, `01_scout_<lane>_claims.jsonl` | Your lane is `<lane>`: `<theme>`. Write 3 to 6 candidates. Do not re-scout the ideas the brief lists as already covered. Files under `venture-scout/` ending in `.raw.json` or `.checked.json` are leads from an earlier session, not evidence: nothing from them is a claim until you have opened the page yourself |
| deepen | `02_orchestrator_longlist.md` (row `<idea>`), `01_scout_<lane>_candidates.md`, `03_fact-checker_<batch>_verdicts.jsonl` | `05_scout_<idea>_deepen.md`, `05_scout_<idea>_claims.jsonl` | Idea `<idea>`. Use the `market-sizing` role from the tools registry. Bottom-up arithmetic with every input a claim id |
| repair | `03_fact-checker_<batch>_verdicts.jsonl`, your own `01_scout_<lane>_claims.jsonl` | `01_scout_<lane>_claims_r2.jsonl` only | Answer only these claim ids: `<ids>`. Find a better source, correct the value, or retract |

## 4. fact-checker

Skill: `claim-verification`. One to three instances in parallel, about 40 claims each.

| Mode | Read | Write | For this spawn |
|------|------|-------|----------------|
| verify | `_agents_workspace/scout/02_orchestrator_claims.jsonl`, lines `<from>` to `<to>` | `03_fact-checker_<batch>_verdicts.jsonl`, `03_fact-checker_<batch>_report.md` | Batch `<batch>`. You are given claim records only; do not open the candidate briefs. Expected: `<N>` verdicts, one per claim id |
| verify (deepen claims) | `05_scout_<idea>_claims.jsonl` for each deepened idea | `05_fact-checker_deepen_verdicts.jsonl`, `05_fact-checker_deepen_report.md` | Expected: `<N>` verdicts |
| verify (program claims) | `08_application-writer_<program>_claims.jsonl` | `09_fact-checker_<program>_verdicts.jsonl` | Program facts: the 7-day window applies |
| verify (citations) | `_agents_workspace/quant/06_quant-researcher_citation-claims.jsonl` | `_agents_workspace/quant/06_fact-checker_citation-verdicts.jsonl` | The identifier must resolve and the paper must say what it is cited for |
| recheck | `01_scout_<lane>_claims_r2.jsonl`, your earlier verdicts for the replaced ids | `03_fact-checker_<batch>_verdicts.jsonl` under a new batch id such as `r2-<lane>` | Only these ids: `<ids>`. Earlier verdict files stay untouched |
| trace | the document at `<document path>`; `venture-scout/claims/claims.jsonl`; this run's verdict files | `<review path>`, for example `09_fact-checker_<program>_trace-review.md` | Read the document itself, not only the writer's trace table |
| adhoc | the claim text, quoted in the prompt | nothing on disk | Return the verdict, the URL opened, the quote found and, if the number is off, the correct figure with unit and as-of date |

## 5. idea-judge

Skills: `idea-scorecard`, `claim-verification` (verdict meanings only). Runs alone.

| Mode | Read | Write | For this spawn |
|------|------|-------|----------------|
| score | `02_orchestrator_longlist.md`, the briefs, `02_orchestrator_claims.jsonl`, every verdict file | `04_idea-judge_scorecards.json`, `04_idea-judge_scorecards.md` | Score every idea marked as going forward in the longlist |
| final | also `05_scout_<idea>_deepen.md`, `05_scout_<idea>_claims.jsonl`, `05_fact-checker_deepen_verdicts.jsonl`, `06_redteam_investor_<idea>.md`, `06_redteam_customer_<idea>.md` | `07_idea-judge_final.json`, `07_idea-judge_final.md` | Final decision for: `<idea slugs>` |
| rescore | the prior scorecard at `<path>`, the changed verdicts | the same pair, edited in place | Idea `<idea>` only; changed verdict ids: `<ids>`. Every other entry stays byte-identical |

## 6. application-writer

Skills: `accelerator-application`, `claim-verification`. Runs alone.

| Mode | Read | Write | For this spawn |
|------|------|-------|----------------|
| draft | `venture-scout/opportunities/<idea>.md`, the final scorecard, `venture-scout/claims/claims.jsonl`, `README.md`, `<target_dir>/VERIFICATION.md` if it exists | the `08_application-writer_<program>_` set under `_agents_workspace/scout/` | Program `<program>`, idea `<idea>`. Fetch the program's pages in this run. Nothing is submitted, sent or posted |
| revise | also `09_fact-checker_<program>_trace-review.md`, `09_redteam_investor_<program>.md` | your own draft and trace only | Round `<n>` of at most 2 |

## 7. mvp-builder

Skill: `mvp-slice`. One module per spawn. Workspace: `_agents_workspace/build/`.

| Mode | Read | Write | For this spawn |
|------|------|-------|----------------|
| slice | `venture-scout/opportunities/<idea>.md`, the final scorecard, the code already in `<target_dir>` | `01_mvp-builder_slice.md` | Idea `<idea>`, target directory `<target_dir>`. No product code in this mode. If the `architecture` role is unavailable, add the blueprint section |
| build | `01_mvp-builder_slice.md`, `01_architect_blueprint.md`, earlier handoffs and QA reports | code and tests under `<target_dir>` only; `02_mvp-builder_module-<n>_handoff.md` | Module `<n>`. Test first. No commit |
| fix | the report at `<report path>` | code under `<target_dir>`; the same handoff file, updated | Module `<n>`, fix round `<r>` of at most 2. Fix what the report asks and nothing around it. For a boundary defect both sides are named: `<producer file:line>`, `<consumer file:line>` |
| finish | `03_qa-verifier_final_report.md` | `<target_dir>/README.md`, `<target_dir>/VERIFICATION.md` | Only what the final QA report shows. FAIL and UNVERIFIED items go under "Not verified" |

## 8. qa-verifier

Skill: `mvp-slice`. Workspace: `_agents_workspace/build/`.

| Mode | Read | Write | For this spawn |
|------|------|-------|----------------|
| module | `01_mvp-builder_slice.md`, `02_mvp-builder_module-<n>_handoff.md`, the code under `<target_dir>` | `02_qa-verifier_module-<n>_report.md` | Module `<n>`. Modules already landed: `<list>`. Compare module `<n>` with each of them, both sides of every shared contract open |
| recheck | the report being rechecked, the updated handoff | a dated "Recheck" section appended to that report | Re-run the failed checks and every check on the boundaries the fix touched |
| final | everything above | `03_qa-verifier_final_report.md` | Clean-environment run of the demo path, every acceptance check, the claims-to-commands table. If the `code-review` role ran on its fallback, add the code-quality pass |

## 9. quant-researcher

Skills: `backtest-integrity`, `claim-verification` (citations only).
Workspace: `_agents_workspace/quant/`. Every prompt repeats: "`ledger_path` is in `RUN.md`;
use that path and no other; open it in append mode."

| Mode | Read | Write | For this spawn |
|------|------|-------|----------------|
| propose | `00_input/request.md`, `01_backtest-auditor_preflight.md`, `01_litsearch_<topic>.md` if present | `02_quant-researcher_hypotheses.md`; a `preregistered` ledger event | No backtest runs in this mode |
| run, stage train-validation | the hypotheses file | ledger records; `03_quant-researcher_run_<batch>.md`; series and script under `artifacts/` | Batch `<batch>`. Every evaluation through the ledger before its number is read. The test panel is not loaded |
| run, stage test | the audit report with PASS for `<factors>` | the logged touch; `05_quant-researcher_test.md`; the test series under `artifacts/` | Gate G-C is open, decided on `<date>`. Evaluate `<factors>` once with `final_evaluation`. Never pass `force` |
| fix | `04_backtest-auditor_audit_<batch>.md` | new ledger records; `03_quant-researcher_run_<new batch>.md` | Fix round `<r>` of at most 2. New trials only; no earlier record is edited |
| report | every run report and audit report of this run | `06_quant-researcher_report.md`; `06_quant-researcher_citation-claims.jsonl` if papers are cited | Audited numbers only; quote the auditor's verdict verbatim |

## 10. backtest-auditor

Skill: `backtest-integrity`. Workspace: `_agents_workspace/quant/`. Read-only on the ledger and
the package; its own scripts go under `audit_scripts/`.

| Mode | Read | Write | For this spawn |
|------|------|-------|----------------|
| preflight | `agentic-quant-research/aqr/`, its tests, the data file, the ledger at `ledger_path` | `01_backtest-auditor_preflight.md` | Run the suite; list the look-ahead tests; record the ledger's line count and hash; measure the data facts |
| audit | the hypotheses file, `03_quant-researcher_run_<batch>.md`, the series and script it names | `04_backtest-auditor_audit_<batch>.md` | Batch `<batch>`. Reconcile the ledger, run the battery, recompute, one verdict per factor |
| recheck after a fix | the earlier audit, the new run report | `04_backtest-auditor_audit_<new batch>.md` | The earlier audit stays as it is |
| recheck after the test touch | `05_quant-researcher_test.md`, the saved test series | `05_backtest-auditor_test-audit.md` | Exactly one logged, unforced touch; reproduce the number from the saved series; do not load the test panel |

## 11. Role agents

Resolve each role through `references/tools.md`. These agents return text; save it unedited to
the path given, under one header line naming the role, the tool used and the date.

| Role | Brief | Save to |
|------|-------|---------|
| `investor-red-team`, idea | `idea-scorecard`, "Red-team briefs" | `_agents_workspace/scout/06_redteam_investor_<idea>.md` |
| `customer-proxy`, idea | `idea-scorecard`, "Red-team briefs" | `_agents_workspace/scout/06_redteam_customer_<idea>.md` |
| `investor-red-team`, draft | `accelerator-application/references/evidence-pack-and-trace.md`, "Red-team brief for a draft" | `_agents_workspace/scout/09_redteam_investor_<program>.md` |
| `customer-proxy`, demo path | the customer-proxy brief, with the slice's demo path as the demo | `_agents_workspace/build/01_customer-proxy_demo-reaction.md` |
| `founder-coaching` | below | returned to the owner; nothing saved |
| `architecture` | below | `_agents_workspace/build/01_architect_blueprint.md` |
| `code-review` | below | `_agents_workspace/build/03_code-review_report.md` |
| `lit-search` | below | `_agents_workspace/scout/01_litsearch_<topic>.md` or `_agents_workspace/quant/01_litsearch_<topic>.md` |

Founder coaching (route R2):

```text
The founder asks: "<the question, verbatim>".
Before answering, read what exists of: venture-scout/SCORECARD.md, <target_dir>/VERIFICATION.md,
and the newest file under agentic-quant-research/research/.
Answer directly, in under 200 words: the riskiest untested assumption as those files show it,
the cheapest test of it this week, and one thing to stop doing. Use only what the files show.
If they do not show enough to answer, say what is missing. Do not ask questions back.
```

Architecture:

```text
Read the build plan at _agents_workspace/build/01_mvp-builder_slice.md and the existing code
under <target_dir>. Design within the slice: do not add scope, modules or dependencies it does
not name.
Return a blueprint: the file layout; the modules in build order; for each contract row of the
slice (K-1, K-2, ...) the function or file on each side and the exact shape passed; existing
code to reuse; anything in the existing code that the slice overlooked or contradicts.
Write a report, not a conversation.
```

Code review:

```text
Review the MVP under <target_dir>. These files are new or changed, and some are untracked, so
do not rely on git diff alone: <file list>.
Judge against: the contract table and acceptance checks in
_agents_workspace/build/01_mvp-builder_slice.md, and the "Repository rules" section of
.claude/skills/mvp-slice/SKILL.md (no secrets or personal data, nothing written outside the
target directory, no commit).
Report only real defects, most serious first, each with file and line, what is wrong, and the
smallest fix. Say explicitly if you found none. Do not rewrite the code.
```

Literature search:

```text
Find the primary literature on: <question>.
Fields: <for example quantitative finance, statistics, machine learning>. Venues that count:
peer-reviewed journals and conferences, working-paper series, and preprint servers. Years:
<range>.
Return at most 10 works, most relevant first. For each: authors, year, title, venue, a
resolvable identifier (DOI, arXiv id or stable URL) that you opened in this run, and in one
sentence what the work shows, in its own words where possible. Mark anything you could not
open as "not opened". These are leads: each one used later is checked as a claim.
```
