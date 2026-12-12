---
name: mvp-slice
description: "How to scope, build and verify a 2-week MVP in this repo: pick the riskiest assumption, cut to one end-to-end demo path, write acceptance checks as runnable commands, define module contracts, build test-first module by module, and verify each module by cross-boundary comparison (producer and consumer read together) before the next one starts. Use whenever the work involves build the MVP, prototype, scaffold, ship in two weeks, what is the minimum, implement module N, fix module N, verify the build, is it done, does the demo work, update the README numbers, or any QA pass over code in this repo. Follow-ups: continue the build, cut scope, re-run QA, re-verify. Not for deciding which idea to build (idea-scorecard) and not for judging whether a backtest result is valid (backtest-integrity)."
---

# MVP slice: scope, build, verify

An MVP here is not a small version of the product. It is the cheapest working thing that tests
the idea's riskiest assumption, built so that every statement made about it afterwards is backed
by a command someone ran. Two agents share this skill:

- `mvp-builder` scopes the slice, builds one module at a time test-first, fixes what QA
  reports, and writes the README and `VERIFICATION.md` from QA evidence.
- `qa-verifier` checks each module as it lands by reading both sides of every boundary
  together, runs the acceptance checks itself, and produces the evidence the README is built
  from.

Templates are in `references/slice-template.md` (slice, handoff note, QA report,
`VERIFICATION.md`). The boundary checks, adapted to this repo's code, are in
`references/boundary-checklist.md`.

## 1. The slice

Write the slice before any product code. It starts from two sentences in the idea's final
scorecard: the riskiest assumption and the cheapest next test.

- **One riskiest assumption.** State it and the observation that would falsify it. If it is
  about demand (someone wants this), the demo must end in something a real buyer can react to:
  a report on their kind of data, a command they can run, a page with one specific ask. If it
  is technical (this can be computed, fast enough, accurately enough), the demo must measure
  exactly that on realistic input. A feature that does not help answer the question goes on the
  cut list.
- **One demo path.** A numbered sequence from input to visible result that one person can run
  in a few minutes. No branches, no settings screen, no second user type.
- **Acceptance checks as commands.** Each check is a command plus the observation that counts
  as a pass ("exit code 0 and the last line reports 0 failed"). "Works correctly" is not a
  check. Give each an id (`AC-1`, `AC-2`, ...). At least one check exercises the whole demo
  path, and at least one tests the riskiest assumption directly.
- **At most 5 modules,** in dependency order, each with the files it owns. If you need a sixth,
  the slice is too wide: cut.
- **A contract table** for every boundary between modules (section 3).
- **A cut list.** What was considered and left out, so nobody re-adds it mid-build.
- **Stop conditions.** When to stop building and report: the riskiest assumption is falsified
  early (that is a result, not a failure); a blocker needs an owner decision; a module still
  fails QA after two fix rounds.
- **Owner decisions needed.** Accounts, API keys, paid services, data licences, new
  dependencies. List them; do not sign up for anything and do not stub them silently.

Agents never contact people. If the test of a demand assumption needs a buyer to see the demo,
the slice says what the owner shows to whom and what response counts as a pass.

## 2. Ten working days

| Day | Work | Exit condition |
|-----|------|----------------|
| 1 | Slice, contract table, walking skeleton | The demo path runs end to end with stubs; the full-path acceptance check exists and fails only where stubs are |
| 2-7 | Modules, in dependency order, each built test-first and verified by QA before the next starts | Module's own checks pass and its boundaries with landed neighbours pass |
| 8 | Integration from a clean environment | The demo path runs from a fresh copy following only the README |
| 9 | Demo, README and `VERIFICATION.md` written from QA evidence | Every stated number appears in the claims-to-commands table |
| 10 | Buffer | Used for fixes, never for new scope |

The walking skeleton on day 1 matters because integration problems are cheapest to find before
any module is real. When a module will not fit its days, move part of it to the cut list and
say so in the handoff. Cut breadth before depth, and never cut the acceptance check that tests
the riskiest assumption or the verification of anything the README will state.

## 3. Contracts before code

For every place where one module's output is another's input, write a row before either side
exists:

| Id | Producer (file, function) | Consumer (file, function) | Shape | Units and conventions | One example |
|----|---------------------------|---------------------------|-------|------------------------|-------------|
| `K-1` | who writes it | who reads it | field names and types, file format, index | daily or annualized, bps or fraction, time zone, sign | a real row or value |

Shape and units both matter. Most integration bugs in this repo's kind of code are not crashes:
they are two modules that each pass their own tests while disagreeing about a field name, a
date offset or a unit. A boundary without a row cannot be verified, and QA reports an
uncontracted boundary as a FAIL against the slice.

## 4. The build loop

Build one module at a time. For each behaviour, use the `tdd` role from
`.claude/skills/venture-lab-orchestrator/references/tools.md`. If that tool is unavailable,
follow this loop, which is the same discipline:

1. **Red.** Write one test for the next behaviour. Run it and watch it fail, for the reason you
   expect. A test that passes before the code exists is testing nothing.
2. **Green.** Write the least code that makes it pass. Run the new test, then the whole suite.
3. **Refactor.** Clean up with the suite green. No new behaviour in this step.

Code written before its test is not kept as a starting point: write the test, then write the
code again against it. Configuration files and throwaway spikes are exempt; a spike is deleted
once it has answered its question.

Use the stack already in the repo. As observed on 2026-12-12 the working code is Python 3.10+
with numpy, pandas and pytest under `agentic-quant-research/`, and its tests run with
`python -m pytest -q` from that directory. Read the project's own `pyproject.toml` for the
current state. A new language, framework or paid service is an owner decision.

When a build touches `agentic-quant-research/aqr/`, the causality tests in `tests/test_dsl.py`
and the timing tests in `tests/test_backtest.py` are part of every module's acceptance checks.
Never weaken, skip or delete a test to get green. A change to signal timing, the trial ledger
or the statistics goes in the handoff so the orchestrator re-runs the auditor's preflight.

## 5. The handoff note

After each module (and each fix) the builder writes
`_agents_workspace/build/02_mvp-builder_module-<n>_handoff.md`:

- files changed;
- contracts implemented, by row id;
- the exact commands that verify the module, each with the output observed in this session;
- known gaps, and anything moved to the cut list;
- in fix mode, each report item with what was changed and where.

QA re-runs these commands; it does not accept the recorded output. The note exists so QA knows
where to look, not so it can skip looking.

## 6. How QA verifies

**Read both sides at once.** For each contract row, open the producer and the consumer together
and compare what one emits with what the other expects: names, types, shape, index alignment,
units, sign. "The function exists" and "its output is what the caller reads" are different
questions, and only the second finds boundary bugs. Work through
`references/boundary-checklist.md`.

**Run it.** A check is PASS only when its command was run in this session and the output shows
the expected observation. Reading the code and concluding that it should work is not a PASS.

**Verify as each module lands,** against every already-landed neighbour, so a mismatch does not
spread into the modules built on top of it. A single QA pass at the end finds the same bugs
after they have been built upon.

**Verdicts.** One per check:

| Verdict | Meaning |
|---------|---------|
| PASS | The command ran here and the output shows the expected observation |
| FAIL | The command ran and the observation differs, or two sides of a boundary disagree |
| UNVERIFIED | The check could not be run here (missing interpreter, blocked network, no key), with the reason |

UNVERIFIED is never rounded up to PASS. A test that cannot fail (it asserts nothing, or still
passes when the code under test is broken) is a FAIL of the test; try the break on a scratch
copy under `_agents_workspace/build/qa_scripts/`, never in the target directory.

**Fix requests name both locations.** For a FAIL give the producer side (file and line, what it
emits), the consumer side (file and line, what it expects), and one specific request. QA does
not rewrite the builder's code.

**The loop is capped.** FAIL, fix, recheck: at most two fix rounds per module. After that the
open defects are recorded and the owner chooses: cut the module, accept it with a documented
defect, or stop. The next module starts only after a PASS or that decision.

## 7. The verification gate

Before any statement that something works, passes or is done, use the `verification-gate` role
from the tools registry. If that tool is unavailable, the gate is:

1. **Name** the command that would prove the statement.
2. **Run** it fresh and in full, in this session.
3. **Read** the whole output: exit code, counts, failures, warnings.
4. **Compare** the output with the statement. If it does not confirm it, state what the output
   shows instead.
5. Only then **write** the statement, with the command and the observed result beside it.

A previous run, a partial run, a passing linter and another agent's report are not evidence
for the statement. This gate applies to the builder's handoffs, to QA's verdicts and to the
`backtest-auditor`'s checks table.

## 8. Claims to commands, and VERIFICATION.md

In its final report QA builds the claims-to-commands table: one row for every number or
capability the README will state.

| Claim the README will make | Command | Observed value | Date | Verdict |
|----------------------------|---------|----------------|------|---------|

A claim with no command is UNVERIFIED. The final report also contains the clean-environment
run: a fresh copy of the target directory outside the working tree, a new virtual environment,
dependencies installed from the project's own files, and only the README's instructions
followed. If a fresh environment cannot be created in the session, that check is UNVERIFIED
with the reason.

The builder then writes `<target_dir>/README.md` and `<target_dir>/VERIFICATION.md` from that
report and nothing else:

- every number in the README appears in the table with a matching observed value;
- PASS rows become results;
- FAIL and UNVERIFIED rows are listed under the heading "Not verified", with the reason;
- nothing is added from memory or from an earlier run.

`VERIFICATION.md` is what the `application-writer` later quotes as product fact, and what the
orchestrator records as repo-artifact claims, so an item under "Not verified" must never read
like a result.

## 9. Done

A module is done when its acceptance checks and every boundary with landed neighbours are PASS
in a QA report, or the owner has accepted a documented defect.

The MVP is done when:

- every acceptance check has a verdict in the final QA report, and the full-path check is PASS
  from a clean environment;
- the riskiest assumption has an answer (supported, falsified, or not yet testable, with why);
- README and `VERIFICATION.md` exist and match the claims-to-commands table;
- the cut list and the open defects are written down;
- the next test with a real user is stated for the owner.

"Falsified" is a complete outcome. An MVP that shows the assumption is wrong in four days has
done its job; stop and report instead of building the rest.

## 10. Repository rules

- This is the owner's public profile repository. No secrets, keys, tokens or personal data in
  any file. Keys come from environment variables, and the demo path either runs without them or
  says which step needs one.
- No `git commit`, `git push`, deploy or publish unless the owner asked for it.
- The root `README.md` is the owner's profile. The builder never edits it; the MVP's README
  lives inside the target directory.
- Other sessions may share the working tree. Write only inside the target directory and the
  run's workspace. If a file changed since you read it, re-read and merge; never overwrite or
  delete work you did not create.
- Helper and scratch scripts belong under `_agents_workspace/build/`, not in the target
  directory.
