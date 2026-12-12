---
name: claim-verification
description: "Source discipline for every factual claim in this repo: how to record a claim (JSONL with URL, exact quote, retrieval date, as-of date), grade its source, and assign a verdict (VERIFIED, PARTIAL, UNVERIFIED, CONTRADICTED, STALE). Use whenever an agent writes or checks a market size, funding round, competitor fact, customer or pricing number, regulatory statement, accelerator term or deadline, paper citation, or any number that will appear under venture-scout/, in an application draft, an MVP README, or the profile README, even for a single 'is this number right?' check. Follow-ups: re-verify, check the sources, is this still true, update the claims, trace this draft to evidence. Not for scoring ideas (use idea-scorecard) and not for backtest statistics (use backtest-integrity)."
---

# Claim verification

A scout is optimistic by construction: it is looking for reasons an idea works. One false
number in a scorecard or an application discredits every true number beside it, and the reader
cannot tell which is which. So in this repo a fact is recorded by one agent (the producer) and
checked by a different one (the reviewer) that sees only the record, not the pitch around it.
Nothing unverified reaches a scorecard, an application, an MVP README or the profile README.

This skill has a producer side, a reviewer side and a consumer side. Read the part for your
role, plus the verdict table, which everyone needs.

| Role | Who | What it writes |
|------|-----|----------------|
| Producer | `opportunity-scout`; `application-writer` (program facts); `quant-researcher` (paper citations); the orchestrator (repo-artifact claims) | claim records |
| Reviewer | `fact-checker` | verdict records, never the producer's files |
| Consumer | `idea-judge`, `application-writer`, anyone editing a README | sentences that cite claim ids, limited by verdict |

The full record schemas and three worked examples are in `references/claim-schema.md`. Use the
field names there exactly; do not invent fields.

## 1. The claim record

A claim is one atomic, checkable statement: a single quote from a single page can support or
refute it. "Company X raised 5 million dollars in a seed round announced on 2026-03-02" is one
claim. "Company X is well funded and growing fast" is not checkable and is not a claim.

Each claim is one JSON object on one line of a `.jsonl` file. The fields, in brief:

| Field | Meaning |
|-------|---------|
| `id` | Unique and never reused. `<lane>-C001` onward for a scout lane, `<idea>-D001` onward for deepen claims; other producers use the scope given in their spawn prompt |
| `idea` or `doc` | The idea slug or document the claim serves |
| `text` | The statement, written so it stands alone without the brief around it |
| `type` | `market`, `funding`, `competitor`, `customer`, `pricing`, `regulatory`, `technical`, `program`, `literature` or `repo-artifact` |
| `value`, `unit`, `as_of` | For a number: the figure, its unit, and the date or period it describes |
| `source_url`, `publisher`, `published_date` | Where it comes from and when that page was published |
| `retrieved_date` | The day you opened the page |
| `quote` | The verbatim words on the page that support the claim |
| `source_tier` | 1, 2 or 3 (section 2) |
| `load_bearing` | `true` when the idea's buyer, market size, why-now, competitor picture, score or decision would change if this claim failed |
| `derived_from` | For a computed number: the input claim ids and the arithmetic |
| `producer` | The agent and mode that wrote the record |

Three dates are easy to confuse. `as_of` is when the fact was true (the round date, the
statistic's reference year). `published_date` is when the source was published.
`retrieved_date` is when you opened it. Write all three as ISO dates (`2026-12-12`) or, for a
period, a year or quarter (`2025`, `2026-Q3`).

## 2. Source tiers

| Tier | What counts | Typical examples |
|------|-------------|------------------|
| 1, primary | The party that owns the fact, or the record itself | regulatory filings; official documentation and pricing pages; a company's own announcement of its own round or product; an accelerator's own page for its terms and deadlines; the paper itself; a repo artifact with the command that produces it |
| 2, reputable secondary | Independent reporting or research with a stated method | established news outlets; a research firm's published estimate with its method; a government or industry-body statistical summary |
| 3, weak | No accountable method, or an interest in the answer | aggregators and listicles; vendor marketing about a market; forums and social posts; AI-generated summaries; search-result snippets |

Two rules keep the tiers honest.

**Attribution.** A source is primary only for what it is in a position to know. A company's
press release is primary for "the company announced a 5 million dollar seed round" and not for
"the company has the best product in the category". When a source reports its own claim about
the world, word the claim as that party's statement ("Company X states that ...").

**Independence.** Two sources are independent only when neither derives from the other and both
do not derive from one original. Two articles that restate the same press release are one
source. When you find the original, cite it instead.

## 3. Verdicts

The reviewer issues exactly one of five verdicts per claim id.

| Verdict | Rule |
|---------|------|
| VERIFIED | In this run the reviewer opened a tier-1 source, or two independent tier-2 sources, whose text supports the claim in value, unit, as-of date and scope |
| PARTIAL | The text supports the direction of the claim but not as written: the number, the scope or the date differs, or the only support is a single tier-2 source. Usable only in the corrected wording the reviewer records |
| UNVERIFIED | No accessible source supports it: the page could not be opened (blocked host, paywall, login), the page does not say it, only tier-3 sources say it, or the claim is not checkable as written |
| CONTRADICTED | A source of equal or higher tier than the producer's says something that reverses the claim or changes it enough that a conclusion built on it would change. Both sources are kept |
| STALE | The last successful check is older than the freshness window for the claim's type (section 8) |

How the reviewer decides, in order:

1. Did you retrieve text in this run? If not, UNVERIFIED with the reason. A search snippet, a
   cached summary and your own memory are not retrieved text.
2. Does the text address the claim? If the page never states it, UNVERIFIED, reason
   `source_does_not_support`.
3. Does it agree in value, unit, as-of date and scope (section 7)?
   - Agrees, and the support is tier 1 or two independent tier 2: VERIFIED.
   - Agrees, but the support is one tier-2 source: PARTIAL. The corrected wording attributes it
     ("According to <publisher> (<year>), ...").
   - Only tier-3 support: UNVERIFIED, reason `weak_source_only`.
   - Same direction and order of magnitude but a different figure, a narrower scope or another
     date: PARTIAL, with the corrected value, unit and date.
   - Opposite direction, a different order of magnitude, or a different entity or period, from
     a source at least as strong as the producer's: CONTRADICTED.
4. When a document is about to use the claim, is the last check inside the freshness window?
   If not, STALE until rechecked.

UNVERIFIED does not mean false. It means nobody has shown it to be true, and that is enough to
keep it out of anything a reader will rely on.

## 4. What each verdict lets you write

| Verdict | Scorecard evidence | Application, MVP README, profile README | Opportunity brief under `venture-scout/` |
|---------|--------------------|------------------------------------------|-------------------------------------------|
| VERIFIED | yes, cite the id | yes, as stated, number with its as-of date | yes |
| PARTIAL | yes, in the corrected wording only | yes, in the corrected wording only | yes, in the corrected wording |
| UNVERIFIED | no credit | no | only in a section headed "Unverified - do not cite" |
| CONTRADICTED | no credit; a contradicted load-bearing claim is a hard gate in `idea-scorecard` | no | both sources shown side by side |
| STALE | no credit until rechecked | no, recheck first | marked stale with its last check date |

A sentence that states a plan ("we plan to", "the next test is") or an opinion labelled as one
is not a factual claim and needs no id. A sentence that states anything about the world that
could be false does.

## 5. Producer rules

- **No source, no claim.** A statement enters a claim file only with a page you opened in this
  run, the verbatim quote and the retrieval date. Anything else goes in your prose as a sentence
  starting "Hypothesis:". This is what lets a reader separate what was found from what was
  inferred.
- **Open the page.** Search results tell you where to look. The record cites the page you read,
  and `quote` is copied from it, not paraphrased, long enough to contain the number and what it
  refers to (one or two sentences).
- **Earlier research is a lead.** Files such as `venture-scout/scout/*.raw.json` hold facts
  taken from search summaries. A fact from them counts only after you re-open its source and
  write a new claim record.
- **Prefer the primary source,** and record the tier you actually found, not the one you hoped
  for.
- **Mark load-bearing claims.** The reviewer checks them first and the judge treats a failed
  one as serious, so the flag must be honest in both directions.
- **Label projections.** A forecast is recorded as the source's forecast: set `is_projection`
  to `true`, put the target year in `as_of`, and word the text "<publisher> projects ...".
- **Show derivations.** A number you computed lists its input claim ids and the arithmetic in
  `derived_from`. Its verdict can be no better than its weakest input, and the reviewer redoes
  the arithmetic.
- **One fact, one record.** If two parts of a sentence could fail separately (the amount and
  the lead investor, say), write two records.
- **Repair without erasing.** After a verdict, a replacement is a new record with a new id and
  a `replaces` field; a retraction is a `retraction` record naming the old id and the reason.
  Never edit or delete a line already written.

## 6. Reviewer rules

- **Work from the claim record alone.** In verify and recheck mode you are not given the
  producer's brief, so the pitch cannot prime you. Do not go looking for it.
- **Fetch independently.** Open `source_url` yourself. If it supports the claim but is tier 2,
  look for the primary source or a second independent one. If it is tier 3 or does not support
  the claim, search for a better source before settling. Search finds candidate URLs; only a
  page you opened counts.
- **Record what you actually did:** the URL you opened (`checked_url`), the words you found
  (`found_quote`), the tier, the date, and for an off claim the corrected value, unit and
  as-of date plus a ready-to-use `corrected_text`.
- **Keep both sides.** For CONTRADICTED, record the disagreeing source in `second_source_url`
  and `second_quote`. Nothing is reconciled by guessing.
- **Load-bearing first.** Check `load_bearing` claims before the rest, so that if the run is cut
  short the claims that matter most have verdicts.
- **Count in equals count out.** Every claim id received gets exactly one verdict record. End
  the report with the line `claims received = N, verdicts issued = N`. If you could not finish,
  return status `partial` and list the remaining ids; the orchestrator re-spawns for them.
- **Never edit the producer's files.** Verdicts are separate records keyed by claim id. A
  recheck writes a new verdict record; the earlier one stays as history.
- **You have no stake.** You are not asked whether the idea is good, and a batch where most
  claims fail is a correct result if that is what the sources say.

## 7. Matching numbers

A number matches only when all four of these agree with the retrieved text:

- **Value.** The claim may round in the way the source's own precision allows ("5.2 million"
  supports "about 5 million" and "more than 5 million", not "nearly 6 million").
- **Unit.** Dollars against euros, users against accounts, annual against monthly, revenue
  against funding: a unit mismatch is not a rounding difference.
- **As-of date.** "2.0 billion in 2024" does not verify "2.4 billion in 2026". Record the date
  the source gives.
- **Scope.** United States against global, one segment against the whole market, a company's
  customers against its users. A narrower source scope makes the claim PARTIAL, with the scope
  stated in the corrected wording.

When the claim is off, record the correct figure even though the verdict is not VERIFIED: the
producer and the judge need the right number more than they need the wrong one flagged.

## 8. Freshness windows

Facts decay at different speeds, so a verdict is valid for a limited time after its
`checked_date`. These windows are this repo's conventions and may be tuned by the owner.

| Claim type | Window after the last check |
|------------|-----------------------------|
| `program` (accelerator deadlines, terms, eligibility, questions) | 7 days |
| `funding`, `competitor`, `pricing` | 90 days |
| `market`, `customer`, `regulatory`, `technical` | 12 months |
| `literature` | does not expire; the identifier must still resolve |
| `repo-artifact` | until the code or data it was measured on changes |

A claim past its window is STALE at the moment of use. The fix is a recheck, not a rewrite.
Whatever the window, a sentence that uses a number carries the number's as-of date.

## 9. When a source cannot be opened

Sessions in this repo often run behind a network allowlist, and some hosts (news sites,
accelerator sites) may be refused. When a fetch fails:

1. Retry once.
2. If it fails again, the producer leaves the statement as a hypothesis and the reviewer
   issues UNVERIFIED with `unverified_reason` set to `blocked_host`, `paywalled`,
   `login_required` or `fetch_error`.
3. Put the host and the reason in your receipt and report. The orchestrator gives the owner
   the list of blocked hosts so they can allow them; the claims are then rechecked.
4. Do not probe for mirror hosts and do not upgrade the claim from a snippet. If you know the
   same record is officially published on a host that is reachable (a regulator's filing
   system, the paper's repository), use that and cite it.

A run in which many claims are UNVERIFIED for access reasons is reported as exactly that:
"N load-bearing claims unverified because these hosts were blocked". It is not smoothed over.

## 10. Trace mode: checking a document

Use this for an application draft, an MVP README, a research report or the profile README.

1. List every factual sentence: any sentence with a number, a name, a date, a comparison or a
   statement that something exists or happened.
2. For each, find the claim ids or the repo artifact that supports it, and the latest verdict.
3. Write one table row per sentence: `sentence (quoted) | claim ids or artifact path | verdict
   | action`, where the action is `keep`, `reword to the corrected value` or `cut`.
4. Below the table, list sentences with no evidence at all, and numbers missing their unit,
   window or as-of date.

A sentence supported only by an UNVERIFIED, CONTRADICTED or STALE claim gets `cut`, or
`reword` when it can honestly become a stated plan or an attributed statement.

## 11. The durable ledger

Working claim and verdict files live in the run's workspace. At the integrate step the
orchestrator appends them to `venture-scout/claims/claims.jsonl`, which holds three kinds of
line: `claim`, `verdict` and `retraction`, told apart by the `record` field.

- The file is append-only. No line is edited or removed.
- The current verdict of a claim is the verdict record with the latest `checked_date`; on a tie,
  the later line. Earlier verdicts remain as history, which is how a corrected number can be
  traced back to the wrong one.
- Only the orchestrator writes this file. Agents write their own workspace files.
- `venture-scout/` is listed in this repository's `.gitignore`, so the ledger persists on this
  machine but is not committed. Do not force-add it.

## 12. Paper citations

A citation is a claim of type `literature` and has two parts that can fail separately.

- **The paper exists as cited.** The identifier (DOI, arXiv id or URL) resolves, and the title,
  authors and year match.
- **The paper says what it is cited for.** The quote comes from the paper itself (abstract or
  body), not from a blog post about it.

A real paper cited for something it does not say is CONTRADICTED or UNVERIFIED, never VERIFIED.
A result is worded with the paper's own scope ("on <dataset>, <period>") and not generalized.

## 13. Repo-artifact claims

A number measured by code in this repo (a test count, a Sharpe ratio, a latency) is a claim of
type `repo-artifact`. Its source is not a URL but a command: record the command, the path of
the saved output, the observed value and the date in the fields listed in the schema. The
reviewer verifies it by running the command, or by reading the saved output when the command is
recorded beside it in `VERIFICATION.md`. Reading the code is not a substitute for the observed
output. Backtest statistics additionally need the `backtest-auditor` verdict required by
`backtest-integrity`; this skill does not judge them.

Founder facts in an application trace to `README.md` and to the repositories it links. A fact
the README states but whose linked artifact cannot be opened in this run goes on the
owner-input list for confirmation rather than being cited as verified.

## 14. A single quick check

For "is this number right?" there is no need for files. The reviewer treats the sentence as one
claim, applies sections 3 and 7, and returns the verdict, the URL opened, the quote found and,
when the number is off, the correct figure with its unit and as-of date.
