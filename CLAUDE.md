## Harness: venture-lab

**Goal:** Find and evidence-test startup ideas worth an accelerator application, build a verified two-week MVP for the chosen one, and run quant research whose numbers hold up (no look-ahead, every trial counted).

**Entry point — applies to every prompt in this repo:** You MUST invoke the
`venture-lab-orchestrator` skill *before* responding to any request — new work, a follow-up, a
re-run, a question, or a change to a previous result. It is the single entry point; do not craft a
response outside it. The orchestrator decides what happens next: it answers trivial or
out-of-venture-lab requests directly and runs the full team only when the work warrants it.
A subagent is the one exception: an agent that was spawned with a task prompt does that task and
does not invoke the orchestrator.

**Change history:**
| Date | Change | Target | Reason |
|------|--------|--------|--------|
| 2026-12-12 | Initial setup | All | — |
