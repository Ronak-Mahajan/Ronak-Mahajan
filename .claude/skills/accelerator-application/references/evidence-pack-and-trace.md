# Evidence pack, trace table and review formats

Templates for the files `application-writer` produces and the reviews it receives. The example
rows use an invented idea (`bike-shop-reorder`, a reorder tool for independent bike shops), an
invented program name (`exampleprogram`) and invented numbers, to show the shape only.

All files live under `_agents_workspace/scout/` during a run and are copied to
`venture-scout/applications/<program>/<idea>/` after review.

## Contents

1. Program snapshot
2. Evidence pack (startup profile)
3. Fit report
4. Draft
5. Trace table
6. Owner-input list
7. Trace review (fact-checker)
8. Red-team brief for a draft
9. Checklist before handing to review

## 1. Program snapshot

`08_application-writer_<program>_questions.md`

```markdown
# <program>: application snapshot

Retrieved: <YYYY-MM-DD>. Valid for use until: <retrieved date + 7 days>.
Source of the questions: <URL>, or "supplied by the owner on <date>".

## Dates
| Item | Value as the page words it | URL | Claim id |
|------|----------------------------|-----|----------|
| Deadline | <date, time, time zone> | <URL> | app-<program>-C001 |

## Terms
| Item | Value as the page words it | URL | Claim id |

## Eligibility
| Rule | Wording on the page | URL | Claim id | Owner must confirm? |

## Questions, in the form's order
| # | Question (verbatim) | Limit | Required? |

## Attachments
| Item | Limit or format | Required? |

## Not retrievable
<pages that could not be opened, with host and reason; questions behind a login>
```

The matching claim records go in `08_application-writer_<program>_claims.jsonl`, one JSON
object per line, with the fields defined in `claim-verification` (`type` is `program`).

## 2. Evidence pack (startup profile)

`08_application-writer_<program>_profile.md`. This is both the list of what the draft may say
and the profile handed to the `accelerator-matching` role. Every row has a source; a row
without one does not belong here.

```markdown
# Startup profile: <idea>

Built on <YYYY-MM-DD> from the evidence pack only. Decision on the scorecard: <GO or TEST-FIRST>.

## One line
<what the product does, for whom>

## Problem and buyer
| Statement | Source | Verdict | As of |
|-----------|--------|---------|-------|

## Market size (bottom-up)
| Input | Value | Unit | Source | Verdict | As of |
Arithmetic: <inputs multiplied out, with the result>

## Competitors and incumbents
| Name | What it does | Funding or scale | Source | Verdict | As of |

## Why now
| Dated change | Source | Verdict |

## Product today
| Capability or number | Command | Observed | Date | Source |
(PASS rows of <target_dir>/VERIFICATION.md only. If no MVP exists, write "No product yet".)

## Progress
| What happened | Date | Artifact path |

## Founder
| Fact | Window and conditions | Artifact (path or link opened in this run) |

## Riskiest assumption and next test
<from the final scorecard: the assumption, the kill criteria, the cheapest next test and its pass line>

## Not yet
<what does not exist yet, stated plainly: users, revenue, pilots, a team, a company. An
application answer may say "not yet" for each of these; it may not imply otherwise.>

## Plans (not facts)
- <each plan, worded as a plan>

## Not in the pack
<facts that were wanted but have no verified source: the evidence gaps for the scout>
```

Example rows:

```markdown
| Statement | Source | Verdict | As of |
| Independent bike shops in the sample reorder parts by phone or spreadsheet | smb-tools-C014 | VERIFIED | 2026-10 |
| A typical shop carries about 2,000 stock-keeping units | smb-tools-C017 | PARTIAL, corrected to "1,500 to 2,500" | 2025 |

| Capability or number | Command | Observed | Date | Source |
| Imports a supplier price list and flags items below reorder level | python -m pytest tests/test_reorder.py -q | 14 passed | 2026-12-12 | mvp/bike-shop-reorder/VERIFICATION.md, AC-2 |
```

## 3. Fit report

`08_application-writer_<program>_fit.md` holds the `accelerator-matching` tool's report, or the
manual table. When several programs are compared, use one column per program.

```markdown
# Program fit: <idea>

Method: <tool name>, or "manual table (the role ran on its fallback because <reason>)".

| Test | <program A> | <program B> |
|------|-------------|-------------|
| Thesis match | fits: <reason> [app-<program>-C004] | unknown: not stated on the page |
| Stage | | |
| Terms | | |
| Eligibility | | |
| Timing | | |

Recommendation: <apply now / apply next cycle / do not apply>, because <one line>.
What would change it: <one fact>.
Statements in the tool's report that have no program claim behind them: <list, or "none">.
```

## 4. Draft

`08_application-writer_<program>_draft.md`

```markdown
# <program> application draft: <idea>

Snapshot retrieved <YYYY-MM-DD>; deadline <value> [app-<program>-C001].
Status: <draft / revised, round n>. Blanks for the owner: <count>.

## Change list (revise mode only)
- Applied: <review item> -> <what changed>
- Accepted as open risk: <objection>
- Cut, and what evidence would let it back in: <sentence> -> <evidence>

## Unresolved after review (only if the loop ended with open items)

## Q1. <question, verbatim>
<answer>

Words: <count> of <limit>.

## Q2. ...

## Founder video script (only if the program asks for a video)
Length limit: <from the snapshot>.
<spoken sentences>
```

A blank is written as `[OWNER: <the question>]`. The draft never contains a guessed value in
its place.

## 5. Trace table

`08_application-writer_<program>_trace.md`

```markdown
# Trace: <program> draft, <idea>

Factual sentences in the draft: <N>. Rows below: <N>.

| # | Q | Sentence (quoted) | Evidence | Verdict | Action |
|---|---|-------------------|----------|---------|--------|

## Plans (no evidence needed, worded as plans)
- Q<n>: "<sentence>"

## Owner blanks
- Q<n>: [OWNER: <question>]
```

Rules for the columns:

- **Sentence:** quoted exactly as it stands in the draft. One row per sentence; a sentence with
  two facts cites both.
- **Evidence:** claim ids, or a repo path with the row or line that shows the fact
  (`<target_dir>/VERIFICATION.md, AC-2`), or "owner-supplied, <date>".
- **Verdict:** the claim's current verdict from the ledger; for a repo artifact, "observed
  <date>".
- **Action:** filled by the writer as `keep` before review; the fact-checker's review may
  change it to `reword to the corrected value` or `cut`.

Example rows:

```markdown
| # | Q | Sentence (quoted) | Evidence | Verdict | Action |
| 1 | Q1 | "We flag parts that will run out before the next delivery for independent bike shops." | mvp/bike-shop-reorder/VERIFICATION.md, AC-2 | observed 2026-12-12 | keep |
| 2 | Q3 | "A typical shop carries 1,500 to 2,500 stock-keeping units." | smb-tools-C017 | PARTIAL | keep (corrected wording) |
| 3 | Q5 | "Examplar Labs raised a seed round in 2026 to sell inventory software to restaurants." | smb-tools-C021 | VERIFIED | keep |
```

What counts as a factual sentence: any sentence with a number, a name, a date, a comparison,
or a statement that something exists or happened. "We plan to test with ten shops in January"
is a plan. "Ten shops have agreed to test" is a fact and needs a dated artifact.

## 6. Owner-input list

`08_application-writer_<program>_owner-input-needed.md`

```markdown
# Owner input needed: <program>, <idea>

| # | Question for the owner | Blocks | Why the repo cannot answer it |
|---|------------------------|--------|-------------------------------|
| 1 | <direct question, answerable in a line> | Q<n> | <reason> |

## To confirm (stated in README.md, artifact not opened in this run)
| Fact as README.md states it | What would confirm it |

## Form questions not retrievable without your login
```

## 7. Trace review (fact-checker)

`09_fact-checker_<program>_trace-review.md`, written in the trace mode of `claim-verification`.

```markdown
# Trace review: <program> draft, <idea>, round <n>

Sentences reviewed: <N>. keep <a>, reword <b>, cut <c>.

| # | Sentence (quoted) | Claim ids or artifact path | Verdict | Action |

## Sentences with no evidence at all
## Numbers missing a unit, window or as-of date
## Program claims: verdict and days left in the freshness window
## Factual sentences the trace table missed
```

The reviewer reads the draft itself, not only the writer's table: a factual sentence that the
table left out is listed in the last section and counts as untraced.

## 8. Red-team brief for a draft

The orchestrator resolves the `investor-red-team` role through its tools registry and saves
the returned text to `09_redteam_investor_<program>.md`. The same brief serves the preferred
tool and the general-purpose fallback.

```text
Act as a partner reading applications for <program>. You have two minutes for this one and
you are looking for the reason to say no.
Read the draft at <draft path> and the program snapshot at <snapshot path>.
Treat every statement as unproven unless the trace table at <trace path> shows a verified
source for it.
Write a report, not a conversation: do not ask questions back.
Return your 5 strongest objections, most damaging first. For each give:
- the answer it concerns (question number)
- the objection in one or two sentences
- severity: fatal, serious or minor
- what the applicant could show, truthfully, that would answer it
Then list: any answer that does not answer its question; any sentence that reads as inflated
or vague; the first question you would ask in an interview.
Do not suggest adding facts that are not in the trace table.
```

The last line matters: a red team that proposes invented strengths turns the review loop into
a source of unverified claims.

## 9. Checklist before handing to review

- [ ] The snapshot was fetched in this run and every program fact used has a `program` claim.
- [ ] Every question in the snapshot has a section in the draft, in the same order.
- [ ] Every answer is within its limit, with the count written under it.
- [ ] Factual sentences counted equals rows in the trace table.
- [ ] No sentence rests on an UNVERIFIED, CONTRADICTED or STALE claim.
- [ ] Every number carries its unit, window and as-of date.
- [ ] Every blank is written as `[OWNER: ...]` and appears on the owner-input list.
- [ ] The decision on the scorecard is stated as it stands; a TEST-FIRST idea names its test.
- [ ] `git status --short` shows nothing of yours at the repository root.
- [ ] Nothing was submitted, sent or posted.
