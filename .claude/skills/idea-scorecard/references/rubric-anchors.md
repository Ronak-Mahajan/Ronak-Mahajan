# Rubric anchors

What a score of 0, 1, 3 and 5 looks like for each criterion in `idea-scorecard`. A 2 sits
between the 1 and 3 descriptions, a 4 between 3 and 5. Apply the evidence gate first: without a
verified claim the ceiling is 2, with only a PARTIAL claim it is 3, whatever the description
below would otherwise allow.

"Verified" means a claim with the verdict VERIFIED under `claim-verification`. "On record" means
a named person or organisation in a source that was opened, not a general impression.

## 1. Problem acuteness and buyer evidence (weight 15)

| Score | Looks like |
|-------|-----------|
| 0 | No named buyer, or the problem is one the scout inferred and nobody on record has |
| 1 | A plausible buyer type, but the only sign of pain is general commentary. Nobody on record describes it or pays to work around it |
| 3 | A specific buyer role, with verified evidence that the pain exists and that buyers spend money or staff time on a workaround today: paid tools that partly solve it, job postings for the manual work, public complaints from named practitioners |
| 5 | Verified primary-source evidence that specific buyers pay now for an inadequate workaround, with the size of that spend, plus something that forces action soon: a deadline, a rule, a rising cost |

## 2. Founder-market fit for this founder (weight 15)

Judge from `README.md`, read at run time, and the repositories it links.

| Score | Looks like |
|-------|-----------|
| 0 | Nothing in `README.md` relates to the domain or to the technology the product needs. The founder would be learning both |
| 1 | General engineering ability applies, but there is no shipped work in this domain or on this technology |
| 3 | `README.md` shows shipped, measured work in either the domain or the core technology |
| 5 | `README.md` shows shipped, measured work in both, the product reuses code or methods already in the founder's repositories, and that work gives the founder knowledge of the problem that most entrants lack |

Whether the founder can credibly reach and sell to the buyer is scored under distribution, not
here.

## 3. 2-week solo MVP feasibility and demo-ability (weight 15)

| Score | Looks like |
|-------|-----------|
| 0 | One person cannot demo it in ten working days. This also trips hard gate G4 |
| 1 | A demo is possible only by faking the hard part, so the riskiest assumption would stay untested |
| 3 | One end-to-end path fits in ten working days on a stack the founder already uses, every external dependency has a verified claim that it is obtainable now, and the demo tests the riskiest assumption on realistic input |
| 5 | As for 3, and much of the hard part already exists in the repo (paths cited), the demo runs on data a buyer would recognise, and its result can be checked by running commands |

## 4. Market size, bottom-up (weight 10)

| Score | Looks like |
|-------|-----------|
| 0 | No count of buyers and no basis for a price |
| 1 | Only a top-down figure from a research report or a weak source. No bottom-up calculation |
| 3 | A bottom-up calculation with a verified buyer count and a price basis that is a comparable product's price or a PARTIAL claim. The first segment is modest and the expansion path is stated as a hypothesis |
| 5 | A bottom-up calculation in which both the buyer count and what buyers pay now are verified, and the base case across the expansion market is at least 100 million USD of annual revenue opportunity |

The 100 million USD line is this repo's convention for "large enough that a modest share is a
substantial company". It may be tuned by the owner.

## 5. Why now (weight 10)

| Score | Looks like |
|-------|-----------|
| 0 | No change is named. The product could have been built five years ago, and was |
| 1 | A general trend ("models keep improving") with no dated event |
| 3 | One verified, dated change in roughly the last 24 months that makes the product newly possible or newly needed: a release, a price change, a rule, a deprecation, a published result |
| 5 | A verified, dated change from a primary source that both enables the product and gives buyers a deadline or a budget for it, with evidence that incumbents are slow to respond |

## 6. Competition and wedge (weight 10)

| Score | Looks like |
|-------|-----------|
| 0 | Funded competitors already ship the same product to the same buyer and the brief names no difference; or the brief says "no competitors" without showing a search |
| 1 | The competitor map is partial, and the wedge is a generic adjective: better, cheaper, AI-powered |
| 3 | Funded competitors and incumbents are mapped with verified funding and product claims. The wedge is a specific segment or capability they do not serve, with evidence. The model-lab question is answered as a hypothesis |
| 5 | The map is complete and verified. The wedge rests on something competitors cannot copy quickly (data, an integration, a measured capability shown in the repo), and a model lab shipping the general capability would help the product rather than replace it, argued from verified facts |

A crowded, well-funded space is scored on the gap that remains, not on the size of the crowd.
A space with no competitors at all deserves suspicion about the problem score.

## 7. Distribution to the first ten customers (weight 10)

| Score | Looks like |
|-------|-----------|
| 0 | No path. "They will find us" |
| 1 | A channel is named only generically (content, cold email), with no evidence that these buyers can be reached there |
| 3 | The buyers can be listed (verified: where they are listed or where they gather), the plan for the first ten is something a solo founder can do in weeks, and no purchase needs a procurement cycle |
| 5 | As for 3, plus verified evidence that a comparable product reached this buyer through the same channel, or an asset the repo shows the founder already has (an open-source project with users, an audience) reaches them directly |

## 8. Defensibility (weight 5)

| Score | Looks like |
|-------|-----------|
| 0 | A weekend clone. Nothing accumulates with use |
| 1 | Speed of execution only |
| 3 | A stated mechanism by which an advantage accumulates (usage data, integrations, a record others come to rely on), consistent with the verified facts, held as a hypothesis |
| 5 | Verified evidence that the advantage already exists or that it accumulated for comparable products |

## 9. Accelerator fit (weight 5)

Checked against the program's own live page, as `program` claims inside their freshness window.

| Score | Looks like |
|-------|-----------|
| 0 | The program's own page shows the founder or the company is ineligible, or that it does not fund this category |
| 1 | Eligibility or timing is unclear, or the page could not be opened and fit is asserted from memory |
| 3 | Verified from the live page: eligible, the deadline is ahead and the MVP can exist by then, and nothing in the terms conflicts with the founder's stated constraints |
| 5 | As for 3, plus a verified statement in the program's own published material that it is looking for this category or stage, quoted |

When more than one program is targeted, score the best-fitting one and list the others.

## 10. Evidence quality (weight 5)

Computed from the share of the idea's load-bearing claims whose current verdict is VERIFIED.

| Share VERIFIED | Score |
|----------------|-------|
| under 20% | 0 |
| 20% to 39% | 1 |
| 40% to 59% | 2 |
| 60% to 74% | 3 |
| 75% to 89% | 4 |
| 90% or more | 5 |

With fewer than five load-bearing claims the score is capped at 2. A claim that is UNVERIFIED
because its host was blocked still counts as not verified; note the blocked hosts so the owner
can see how much of the gap is access rather than absence of evidence.
