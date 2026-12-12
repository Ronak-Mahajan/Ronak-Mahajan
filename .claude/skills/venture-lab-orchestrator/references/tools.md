# Tools registry

The harness names tools by **role**, not by product. Agents and skills in this repo say "use
the `market-sizing` role"; this file says which tool currently fills that role and what to do
when it is missing. Swapping a tool is then a one-row change here, and nothing else in the
harness needs editing.

Every role has an alternative that needs nothing installed, so a run never stops because a
plugin is absent.

## Registry

Last reviewed for every row: 2026-12-12.

| Role | Preferred tool | Kind | Alternative | Status | Last reviewed |
|------|----------------|------|-------------|--------|---------------|
| `investor-red-team` | `founderos:skeptical-investor` | agent | `general-purpose` agent with the investor brief: from `idea-scorecard` ("Red-team briefs") for an idea, from `accelerator-application` (reference file, "Red-team brief for a draft") for a draft | installed | 2026-12-12 |
| `customer-proxy` | `founderos:customer-proxy` | agent | `general-purpose` agent with the customer-proxy brief from `idea-scorecard` ("Red-team briefs") | installed | 2026-12-12 |
| `founder-coaching` | `founderos:founder-coach` | agent | The orchestrator answers itself: it states the riskiest assumption from the latest scorecard and asks what the cheapest test of it is | installed | 2026-12-12 |
| `architecture` | `feature-dev:code-architect` | agent | The built-in `Plan` agent with the same brief; if that is also unavailable, `mvp-builder` adds a blueprint section to the slice | installed | 2026-12-12 |
| `code-review` | `pr-review-toolkit:code-reviewer` | agent | `qa-verifier` works through the "Code-quality pass" of `mvp-slice/references/boundary-checklist.md` | installed | 2026-12-12 |
| `lit-search` | `research-superpowers:literature-scout` | agent | `general-purpose` agent with web search, following `claim-verification` (every citation becomes a `literature` claim) | installed | 2026-12-12 |
| `tdd` | `superpowers:test-driven-development` | skill | The red-green-refactor loop written out in `mvp-slice`, section "The build loop" | installed | 2026-12-12 |
| `verification-gate` | `superpowers:verification-before-completion` | skill | The gate written out in `mvp-slice`, section "The verification gate" | installed | 2026-12-12 |
| `market-sizing` | `venture-capital-intelligence:market-size` | skill | The manual method in `idea-scorecard`, section "Manual bottom-up market sizing" | installed | 2026-12-12 |
| `accelerator-matching` | `incubae:incmatch` | skill | The manual fit table in `accelerator-application`, section "Check program fit" | installed | 2026-12-12 |

**Status values.** `installed`: the tool's definition was present on this machine on the
review date; it has not yet been exercised in a harness run. `verified`: it has completed its
role in a harness run (write the date). `fallback`: the preferred tool is missing or turned
out unsuitable, so the alternative is the default until someone reviews the row. `removed`:
the row is kept for history and the role runs on its alternative.

`installed` is a statement about files on one machine on one day. Whether a tool is usable in
the current session is checked at run time, as described next.

## Resolving a role at run time

1. Find the role's row.
2. Check that the preferred tool is offered in this session: an agent must appear among the
   agent types the Agent tool lists, a skill among the skills the Skill tool lists.
3. If it is, use it with the brief or the input named in the notes below. If it is not, use
   the alternative and write "role <role> ran on its fallback: <reason>" in `RUN.md`.
4. An agent-kind tool returns text and writes no file. The orchestrator saves the returned
   text, unedited, to the planned path, under one header line: role, tool used, date.
5. If the preferred tool answers with questions instead of a report, or its output is off the
   subject, restate the brief once. If that fails too, switch to the alternative and record it.
6. Tell an agent in its spawn prompt when a role it depends on ran on its fallback, because
   some agents do extra work in that case (`mvp-builder` adds a blueprint section; `qa-verifier`
   adds the code-quality pass).

**Who invokes what.** Agents never spawn agents. Agent-kind roles are spawned by the
orchestrator. Skill-kind roles are loaded with the Skill tool by the agent that needs them.

| Role | Invoked by | In phase |
|------|-----------|----------|
| `investor-red-team` | orchestrator | A6 (idea), A9 (application draft) |
| `customer-proxy` | orchestrator | A6; optionally B2 (reaction to the demo path) |
| `founder-coaching` | orchestrator | Phase 0, route R2 |
| `architecture` | orchestrator | B2 |
| `code-review` | orchestrator | B5 |
| `lit-search` | orchestrator | A2 (frontier-technology lane), C1 |
| `tdd` | `mvp-builder`; `quant-researcher` when it changes `aqr` code | B4 |
| `verification-gate` | `mvp-builder`, `qa-verifier`, `backtest-auditor` | B4 to B6, C4 |
| `market-sizing` | `opportunity-scout` in deepen mode | A6 |
| `accelerator-matching` | `application-writer` | A9 |

## Notes per role

These come from reading each tool's own definition on 2026-12-12. Re-read the definition if a
tool behaves differently from what is written here; plugins update.

**`investor-red-team`, `customer-proxy`, `founder-coaching`.** All three preferred tools are
written as conversational personas that expect a founder to talk to. A harness run needs a
written report instead, so every brief says "write a report, not a conversation: do not ask
questions back". Give the red-team roles the candidate brief and VERIFIED claims only, so they
attack the case as the evidence supports it. Their output is objections and hypotheses: it can
lower a score and never raise one, and a simulated customer is not customer evidence. The
coaching tool may point to other skills of its own plugin; for route R2 ask it for a direct
answer and pass the paths of the durable state it should read.

**`architecture`.** The preferred tool has read-only tools and returns its blueprint as text;
save that text to `_agents_workspace/build/01_architect_blueprint.md`. Its definition pins a
model, so it does not follow the session's model. Give it the slice file and the target
directory, and ask for: file layout, module order, interfaces that match the slice's contract
table, and anything in the existing code the slice overlooked. It designs within the slice; it
does not add scope.

**`code-review`.** The preferred tool reviews the unstaged `git diff` by default. New files
that are not yet tracked do not appear in that diff, so name the files or the target directory
explicitly in the brief. It judges against the project's guidelines file; in this repo that
file carries only the harness pointer, so also give it the slice's contract table and the
"Repository rules" section of `mvp-slice` as the standard. Its definition pins a model. Save
the returned text to `_agents_workspace/build/03_code-review_report.md`.

**`lit-search`.** The preferred tool is written to be dispatched by its own parent skill, with
database groupings aimed at the humanities. For quant and computer-science topics pass an
explicit brief (the question, the fields, the kinds of venue, the years) and compare the
result with the subject; if it is off-domain, the alternative is the practical default.
Whichever tool runs, its output is a list of leads: each paper cited in a report becomes a
`literature` claim and goes through the `fact-checker`.

**`tdd`, `verification-gate`.** Both are skills that the working agent loads itself. If the
Skill tool does not offer them, the written-out versions in `mvp-slice` apply and nothing is
lost but wording.

**`market-sizing`.** The preferred tool searches the web for market figures, runs a Python
step, and keeps intermediate files in its own folder outside this repository. Figures from
research aggregators are tier 3 under `claim-verification`. So its output is a starting point:
every figure the scout keeps becomes a claim record and is fact-checked, and the scorecard
credits only the bottom-up arithmetic whose inputs are verified. When the tool is unavailable,
the manual method gives the same deliverable.

**`accelerator-matching`.** The preferred tool reads a startup profile from a file named
`STARTUP_PROFILE.md` in the working directory, looks there for an optional file whose name
starts with `incposer-`, and writes its report beside them as a file whose name starts with
`incmatch-`. The working directory here is the root of the owner's public profile repository,
so `application-writer` follows the copy, run, move and delete procedure in
`accelerator-application` and confirms with `git status --short` that nothing of its own is
left behind. Program facts in the tool's report that are not in the writer's live snapshot are
unverified until they become `program` claims.

## How this registry was built

- **Method:** inspection of the tools already installed on the machine on 2026-12-12. The ten
  definitions above were found on disk: six agents and four skills.
- **Live search for further tools:** offered and not run.
- **Installed by the harness:** nothing.
- **Not present in this repo:** a spec-driven development system and an issue tracker. The
  advisors that help choose them were offered and not run. If either is adopted later, add it
  here as a role.

## Changing the registry

- A tool is added, removed or found unsuitable: edit its row, set the status and the review
  date, and add a row to the change-history table in `CLAUDE.md`.
- A new role: add the row with an alternative that needs nothing installed, then reference the
  role by name from the agent or skill that uses it.
- Nothing is installed, upgraded or removed without the owner's explicit approval.
- Tools that send data to an outside service get no personal details of the owner and no
  unpublished material from `venture-scout/`.
