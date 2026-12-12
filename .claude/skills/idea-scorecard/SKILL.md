---
name: idea-scorecard
description: "This repo's evidence-gated rubric for judging startup ideas for a YC or a16z Speedrun-style application: weighted criteria with score anchors, hard kill gates, founder fit for a solo technical founder, 2-week MVP feasibility, red-team integration, and a GO / TEST-FIRST / KILL decision with kill criteria and the cheapest next test. Use whenever ideas are compared, ranked, scored, shortlisted, red-teamed or re-scored: which idea is best, score these, is this fundable, rank the candidates, re-score idea X with the new evidence, why did this idea lose. Scores may cite only claims already verified under claim-verification. Not for collecting evidence (claim-verification), not for scoping a build (mvp-slice), not for writing the application (accelerator-application)."
---

# Idea scorecard

This is the rubric the `idea-judge` applies, and the list of fields the `opportunity-scout` must
supply so the judge has something to score. It answers one question: given what has actually
been verified, should this founder spend the next two weeks on this idea?

Three things to keep in mind while using it.

- **It is this repo's own rubric.** The criteria, weights and thresholds are conventions chosen
  for a solo technical founder applying to an accelerator. They are not a calibrated predictor
  of funding and they are not YC's or a16z's criteria. Do not attribute any wording here to a
  program; a statement about what a program wants needs a verified `program` claim.
- **Evidence decides the ceiling.** A score is capped by what the fact-checker verified, not by
  how convincing the brief reads.
- **No winner is required.** "Every idea is KILL or TEST-FIRST" is a valid result and more
  useful than a GO that rests on unverified claims.

Who reads which part: the scout reads "Candidate brief fields" and "Hard gates" only. The judge
reads everything, plus `references/rubric-anchors.md` for what each score looks like. The
orchestrator uses "Red-team briefs" when it spawns the red-team roles.

## Candidate brief fields

One block per candidate, in this order. Every factual sentence ends with its claim ids in
square brackets; every inference starts with "Hypothesis:".

1. **One-line description.** What it does and for whom, in plain words.
2. **Buyer.** The role that pays and its budget line; the user, if different. Name a kind of
   organisation specific enough that a list of them could be compiled.
3. **Pain and current workaround.** What buyers do today, what it costs them in money or staff
   time, and evidence that they are doing it.
4. **Why now.** The dated change that makes this newly possible or newly needed.
5. **Funded competitors and incumbents.** Who already sells to this buyer, with funding and
   dates; include the ones that weaken the idea. State what happens if a model lab ships the
   general capability.
6. **Wedge.** The narrow first product and why this buyer picks it over the alternatives; the
   pricing hypothesis; how the first ten customers would be reached; what would accumulate into
   an advantage.
7. **2-week MVP sketch.** The one demo a single person could show after ten working days, the
   assumption it tests, and every external dependency it needs (APIs, datasets, accounts,
   licences), each with a claim that it is obtainable now.
8. **Founder-fit note.** Which lines of `README.md` the fit rests on. Read the file at run time.
9. **Open questions.** What could not be established, which sources could not be opened, and
   any hard gate the idea may trip.

## Hard gates

A hard gate overrides the total. It is never averaged away by strong scores elsewhere.

| Gate | Trips when |
|------|------------|
| G1 Not obtainable in the window | The MVP or the first sale needs a licence, regulatory approval, hardware, capital or data access that cannot be obtained inside the two-week MVP window |
| G2 No buyer with budget | No identifiable role that pays, or the only named buyers have no budget line for this |
| G3 Contradicted foundation | A load-bearing claim has the verdict CONTRADICTED and the idea's case depends on it as stated |
| G4 Not demoable | One person cannot show a working end-to-end demo in ten working days |
| G5 Legal or ethical red flag | The product depends on violating terms of service or law, on deceiving users, or on harm to third parties |

For each gate the scorecard records `tripped` (true or false), the reason, and whether a cheap
test could clear it. An idea with a tripped gate is KILL, unless a test that costs days rather
than weeks could clear the gate, in which case it is TEST-FIRST and that test is the next step.

## The evidence gate

Apply this before choosing any score. Verdicts come from `claim-verification`.

| Evidence cited for the criterion | Highest score allowed |
|----------------------------------|-----------------------|
| Nothing verified (only hypotheses, UNVERIFIED, CONTRADICTED or STALE claims) | 2 |
| At least one PARTIAL claim, used in its corrected wording | 3 |
| At least one VERIFIED claim (a primary source, or two independent secondary sources) | 5 |

The ceiling is not the score. A verified claim that shows a small market still earns a low
market score. When evidence capped a score, write which missing evidence capped it, so the
scout knows what to look for.

For founder-market fit and MVP feasibility the evidence may be a `README.md` line or a path in
this repo instead of a claim id. Those are artifacts the judge reads directly, and they count as
verified when the file shows what the score says it shows.

## Criteria and weights

Score each criterion from 0 to 5 using the anchors in `references/rubric-anchors.md`.

| # | Key | Criterion | Weight | The question |
|---|-----|-----------|--------|--------------|
| 1 | `problem` | Problem acuteness and buyer evidence | 15 | Is a specific buyer on record with this pain and paying for a workaround? |
| 2 | `founder_fit` | Founder-market fit for this founder | 15 | Does `README.md` show shipped work in this domain and this technology? |
| 3 | `mvp_feasibility` | 2-week solo MVP feasibility and demo-ability | 15 | Can one person demo the riskiest part in ten working days with dependencies that exist? |
| 4 | `market_size` | Market size, bottom-up | 10 | Buyers times price, each input verified: is it big enough to matter? |
| 5 | `why_now` | Why now | 10 | Is there a dated enabling change? |
| 6 | `competition_wedge` | Competition and wedge | 10 | Who is funded here, what is the gap, and what if a model lab ships it? |
| 7 | `distribution` | Distribution to the first ten customers | 10 | Can a solo founder reach ten buyers in weeks? |
| 8 | `defensibility` | Defensibility | 5 | Does anything accumulate that a copy would lack? |
| 9 | `accelerator_fit` | Accelerator fit | 5 | Does the live program page show eligibility, workable timing and acceptable terms? |
| 10 | `evidence_quality` | Evidence quality | 5 | What share of the load-bearing claims is VERIFIED? |

Weights sum to 100. Three criteria have their own evidence rules:

- **MVP feasibility** cannot score above 2 while any external dependency in the MVP sketch
  lacks a VERIFIED claim that it is obtainable now.
- **Accelerator fit** cannot score above 2 unless a `program` claim from the program's own page
  was verified inside its freshness window. If the page could not be opened, say so.
- **Evidence quality** is computed, not judged. Take the idea's load-bearing claims and the
  share whose current verdict is VERIFIED:

  | Share VERIFIED | under 20% | 20-39% | 40-59% | 60-74% | 75-89% | 90% or more |
  |----------------|-----------|--------|--------|--------|--------|-------------|
  | Score | 0 | 1 | 2 | 3 | 4 | 5 |

  With fewer than five load-bearing claims the score is capped at 2: the idea has not been
  examined enough to rate its evidence.

## Arithmetic

Points for a criterion are `weight x score / 5`. The total is the sum of the ten, out of 100.
Write the arithmetic out so anyone can recompute it. For scores of 3, 4, 4, 2, 3, 2, 3, 2, 3, 3
in table order:

```text
9 + 12 + 12 + 4 + 6 + 4 + 6 + 2 + 3 + 3 = 61
```

## Decision

| Decision | Rule |
|----------|------|
| GO | Total of 70 or more, no hard gate tripped, evidence quality score 3 or more, and no open red-team objection that would trip a hard gate if true |
| TEST-FIRST | Total 50 to 69; or a total of 70 or more that fails one of the other GO conditions; or a tripped gate that a cheap test could clear |
| KILL | Total below 50, or a hard gate that no cheap test can clear |

These thresholds are conventions and may be tuned by the owner. When a total sits within three
points of a boundary, say so in the decision reason instead of presenting the result as clear.

A missing input limits the decision: with no red-team file in the final pass the idea is capped
at TEST-FIRST, and a brief field that was not supplied scores 0 with the reason "not supplied".

## Kill criteria and cheapest next test

Every scored idea, including a GO, carries both.

**Riskiest assumption.** The single belief that, if false, ends the idea, stated so it can be
tested ("Owners of independent bike shops will pay a monthly fee to stop reordering parts by
hand"). The `mvp-builder` starts its slice from this sentence.

**Kill criteria.** One to three observations that would end the idea, each with a number and a
limit: "Stop if fewer than 2 of 10 contacted buyers agree to a call within 14 days."

**Cheapest next test.** The least expensive action that would move the decision:

| Field | Content |
|-------|---------|
| Who | How many people of which role, or what is built |
| What | What they are shown or asked; no leading questions |
| How long | Days, and any money cost |
| Pass line | The number that counts as a pass, fixed before the test |
| If it fails | Kill, or the one change worth a second test |

Prefer a test that takes days and involves real buyers over a build. Agents do not contact
anyone: a test that involves people is written for the owner to run.

## Red-team integration

In the final pass each top idea has two objection files: one from the `investor-red-team` role
and one from the `customer-proxy` role.

- Give every objection a status: `answered` (name the claim ids that answer it), `open risk`
  (nothing verified answers it), or `rejected` (you disagree; write why). Never drop one.
- An accepted objection lowers the criterion it attacks. Record the change and the reason.
- Red-team output never raises a score. Both roles produce objections and hypotheses. The
  customer proxy is a simulation of a buyer; nothing it says is customer evidence.
- An open objection that would trip a hard gate if true blocks GO. The cheapest next test is
  then aimed at that objection.
- Name the strongest objection in the scorecard and say whether verified evidence answers it.

### Red-team briefs

The orchestrator resolves both roles through its tools registry and saves the returned text. The
same brief serves the preferred tool and the general-purpose fallback. Red-team agents receive
the brief and VERIFIED claims only, so they attack the case as the evidence supports it.

Investor red-team, saved to `06_redteam_investor_<idea>.md`:

```text
Act as a skeptical seed investor reviewing one startup idea for a solo technical founder.
You want to find a real company, and you assume every claim is unproven until shown.
Read the candidate brief at <brief path> (idea <idea>) and the verified claims at <claims path>.
Treat anything in the brief without a verified claim id as unproven.
Write a report, not a conversation: do not ask questions back.
Return your 5 strongest objections, most damaging first. For each give:
- the objection in one or two sentences
- which part of the case it attacks: problem, founder fit, MVP, market size, why now,
  competition, distribution, defensibility or program fit
- severity: fatal, serious or minor
- the specific evidence that would answer it
End with the first question you would ask in a partner meeting, and the one fact that would
most change your mind in the idea's favour.
```

Customer proxy, saved to `06_redteam_customer_<idea>.md`:

```text
Act as one specific buyer: <buyer role> at <kind of organisation>, busy and protective of
budget. Stay that person throughout.
Here is the product in one line: <one-line description>. Here is the demo you would be shown:
<MVP sketch>. Here is the price being considered: <pricing hypothesis>.
Write a report, not a conversation: do not ask questions back.
Return:
- what you do about this problem today, and what it costs you
- whether you would take a 20-minute call about this, and why or why not
- your objections, most serious first (price, trust, switching cost, "not my problem")
- what would have to be true for you to act this quarter
- what you would pay, if anything, and who else would have to approve it
State that you are a simulation of a buyer and that your reactions are hypotheses to test with
real people.
```

## Manual bottom-up market sizing

Use this when the `market-sizing` role is unavailable, and to check its output when it is. A
top-down figure from a research report is context at most; it is never the basis of the score.

1. **Count the buyers.** The number of organisations or people of the buyer type, from a
   source that counts them. This is a claim.
2. **Set the price basis.** What comparable buyers pay now for the workaround or a comparable
   product, per year. This is a claim. If no evidence exists, state a price as a hypothesis and
   the criterion stays capped.
3. **Compute the wedge market.** Buyers in the first segment times annual price.
4. **Compute the expansion market.** All buyers of the type times annual price, and separately
   any adjacent buyer type, each with its own count.
5. **Give a range.** Low, base and high cases by varying the reachable share and the price, and
   say which input moves the result most.
6. **Record the result as a derived claim** with `derived_from` listing the input claim ids and
   the arithmetic. Its verdict is no better than its weakest input.

Worked form:

```text
wedge market = <buyers in first segment> x <annual price> = <amount> per year
  inputs: buyers [<claim id>], price [<claim id> or "Hypothesis"]
expansion market = <all buyers of this type> x <annual price> = <amount> per year
```

## Outputs

The judge writes a JSON file and a markdown file per pass (`04_idea-judge_scorecards.*` for
pass 1, `07_idea-judge_final.*` for the final pass). The JSON file is a list with one object per
idea:

```json
{"idea": "bike-shop-reorder", "pass": "final", "date": "2026-12-12",
 "criteria": [{"key": "problem", "weight": 15, "score": 3, "points": 9,
               "evidence": ["smb-tools-C004", "bike-shop-reorder-D002"],
               "capped_by": null, "reason": "Two named buyer roles on record paying for a workaround."}],
 "hard_gates": [{"gate": "G1", "tripped": false, "reason": "No licence or data deal needed.",
                 "clearable_by_cheap_test": null}],
 "total": 61, "arithmetic": "9 + 12 + 12 + 4 + 6 + 4 + 6 + 2 + 3 + 3 = 61",
 "evidence_quality": {"load_bearing_total": 12, "verified": 8, "share": 0.67},
 "decision": "TEST-FIRST", "decision_reason": "Total in the 50-69 band; price evidence is a hypothesis.",
 "riskiest_assumption": "Shop owners will pay monthly rather than keep reordering by hand.",
 "kill_criteria": ["Stop if fewer than 2 of 10 contacted buyers agree to a call within 14 days."],
 "cheapest_next_test": {"who": "10 owners of independent bike shops", "what": "Show the demo on a sample parts list; ask how they reorder today.",
                        "duration_days": 14, "cost": "none", "pass_line": "2 or more calls booked",
                        "if_fails": "Kill, or retarget to multi-store chains."},
 "red_team": {"strongest_objection": "Their point-of-sale system already suggests reorders.", "status": "open risk",
              "answered_by": [], "objections": []},
 "missing_inputs": [], "notes": []}
```

The example values are illustrative. The `criteria` list always has all ten entries, in table
order. The markdown file opens with the ranking table and then repeats each idea's entry in
prose:

```text
| Rank | Idea | Total | Gates | Decision | One-line reason |
```

Killed and parked ideas stay in the table; the owner should see what was rejected and why.

## The three passes

- **Pass 1, score.** All ideas that went forward from the longlist, from briefs and verdicts.
  Purpose: pick the top three to deepen and red-team. Red-team status is "not yet run".
- **Pass 2, final.** The top ideas, with deepen evidence and both red-team files. Issues the
  decision, kill criteria and cheapest next test.
- **Rescore.** One idea after new verdicts. Change that idea's entry and the ranking table only,
  edit in place, and add a dated note naming the verdict ids that moved the score.

## Mistakes this rubric exists to prevent

- Crediting a claim because it sounds right. If it has no VERIFIED or PARTIAL verdict, it
  earns nothing.
- Scoring for an ideal team. Fit and feasibility are judged against what `README.md` shows.
- Letting a strong total hide a gate. Check the gates first and report them first.
- Raising a borderline score so that something reaches GO.
- Treating a crowded, well-funded space as a detail. It is a finding; score it.
- Quoting a simulated customer as if a customer had spoken.
