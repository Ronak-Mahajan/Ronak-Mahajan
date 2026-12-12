# Claim, verdict and retraction records

The schemas for `claim-verification`. Every record is one JSON object on one line of a `.jsonl`
file. Dates are ISO (`2026-12-12`); a period may be a year or quarter (`2025`, `2026-Q3`).
Unknown values are `null`, never an empty string and never a guess.

All company names, URLs and figures in the examples below are invented for illustration. They
are not facts about any real company.

## Where each record lives

| Record | Written by | Working file | Durable copy |
|--------|-----------|--------------|--------------|
| `claim` | producer | `_agents_workspace/scout/01_scout_<lane>_claims.jsonl`, `05_scout_<idea>_claims.jsonl`, or the path in the spawn prompt | `venture-scout/claims/claims.jsonl` |
| `retraction` | producer, repair mode | `_agents_workspace/scout/01_scout_<lane>_claims_r2.jsonl` | same |
| `verdict` | reviewer | `_agents_workspace/scout/03_fact-checker_<batch>_verdicts.jsonl`, `05_fact-checker_deepen_verdicts.jsonl` | same |

Only the orchestrator appends to the durable file.

## Claim record

| Field | Type | Required | Notes |
|-------|------|----------|-------|
| `record` | string | yes | always `"claim"` |
| `id` | string | yes | `<lane>-C001` onward (scout), `<idea>-D001` onward (deepen), or the scope named in the spawn prompt; never reused |
| `idea` | string or null | one of `idea`, `doc` | idea slug |
| `doc` | string or null | one of `idea`, `doc` | document path, for claims that serve a document |
| `text` | string | yes | one atomic statement that stands alone |
| `type` | string | yes | `market`, `funding`, `competitor`, `customer`, `pricing`, `regulatory`, `technical`, `program`, `literature`, `repo-artifact` |
| `value` | number or null | for numbers | the figure, as a plain number |
| `unit` | string or null | for numbers | for example `USD`, `companies`, `percent`, `USD per seat per month` |
| `as_of` | string or null | for numbers and dated facts | the date or period the fact describes |
| `is_projection` | boolean | yes | `true` for a forecast; `as_of` is then the target period |
| `source_url` | string or null | yes, except `repo-artifact` | the page you opened |
| `publisher` | string or null | yes, except `repo-artifact` | who published it |
| `published_date` | string or null | when the page shows one | |
| `retrieved_date` | string | yes | the day you opened the page or ran the command |
| `quote` | string or null | yes, except `repo-artifact` | verbatim, containing the number and what it refers to |
| `source_tier` | integer | yes | 1, 2 or 3 |
| `load_bearing` | boolean | yes | |
| `derived_from` | object or null | for computed numbers | `inputs`: list of claim ids; `arithmetic`: the calculation written out |
| `replaces` | string or null | repair mode | the id this record replaces |
| `artifact` | object or null | `repo-artifact` only | `command`, `output_path`, `observed_value`, `repo_path` |
| `producer` | string | yes | agent and mode, for example `opportunity-scout/scout` |

## Verdict record

| Field | Type | Required | Notes |
|-------|------|----------|-------|
| `record` | string | yes | always `"verdict"` |
| `id` | string | yes | the claim id being judged |
| `verdict` | string | yes | `VERIFIED`, `PARTIAL`, `UNVERIFIED`, `CONTRADICTED`, `STALE` |
| `checked_url` | string or null | yes | the URL actually opened; `null` when nothing could be opened |
| `found_quote` | string or null | yes | the verbatim text found; `null` when none |
| `tier_found` | integer or null | yes | tier of the source that decided the verdict |
| `checked_date` | string | yes | the day of this check |
| `corrected_value` | number or null | when the claim is off | |
| `corrected_unit` | string or null | when the claim is off | |
| `corrected_as_of` | string or null | when the claim is off | |
| `corrected_text` | string or null | for PARTIAL | the wording a consumer may use |
| `second_source_url` | string or null | VERIFIED via two tier-2 sources, or CONTRADICTED | |
| `second_quote` | string or null | same | |
| `unverified_reason` | string or null | for UNVERIFIED | `blocked_host`, `paywalled`, `login_required`, `fetch_error`, `source_does_not_support`, `weak_source_only`, `not_checkable` |
| `note` | string | yes | one or two sentences for the producer: what is wrong and what would fix it |
| `checker` | string | yes | agent, mode and batch, for example `fact-checker/verify/b1` |

## Retraction record

| Field | Type | Required | Notes |
|-------|------|----------|-------|
| `record` | string | yes | always `"retraction"` |
| `id` | string | yes | the claim id withdrawn |
| `reason` | string | yes | why it is withdrawn |
| `replaced_by` | string or null | yes | the new claim id, or `null` when nothing replaces it |
| `date` | string | yes | |
| `producer` | string | yes | |

## Worked example 1: a funding claim, VERIFIED from a primary source

Claim (written by the scout):

```json
{"record": "claim", "id": "smb-tools-C004", "idea": "bike-shop-reorder", "doc": null, "text": "Examplar Labs announced a 5.2 million USD seed round on 2026-03-02.", "type": "funding", "value": 5200000, "unit": "USD", "as_of": "2026-03-02", "is_projection": false, "source_url": "https://examplar-labs.example.com/blog/seed-round", "publisher": "Examplar Labs", "published_date": "2026-03-02", "retrieved_date": "2026-12-12", "quote": "Today we are announcing our $5.2 million seed round.", "source_tier": 1, "load_bearing": true, "derived_from": null, "replaces": null, "artifact": null, "producer": "opportunity-scout/scout"}
```

Verdict (written by the fact-checker after opening the same page):

```json
{"record": "verdict", "id": "smb-tools-C004", "verdict": "VERIFIED", "checked_url": "https://examplar-labs.example.com/blog/seed-round", "found_quote": "Today we are announcing our $5.2 million seed round.", "tier_found": 1, "checked_date": "2026-12-12", "corrected_value": null, "corrected_unit": null, "corrected_as_of": null, "corrected_text": null, "second_source_url": null, "second_quote": null, "unverified_reason": null, "note": "Company's own announcement of its own round; amount and date match.", "checker": "fact-checker/verify/b1"}
```

The company's own post is primary for its own round. It would not be primary for a statement
such as "the largest seed round in the category".

## Worked example 2: a market number, PARTIAL with corrected wording

Claim:

```json
{"record": "claim", "id": "smb-tools-C011", "idea": "bike-shop-reorder", "doc": null, "text": "There are 40,000 independent bike shops in the United States.", "type": "market", "value": 40000, "unit": "shops", "as_of": "2026", "is_projection": false, "source_url": "https://industry-news.example.com/shop-count", "publisher": "Industry News Example", "published_date": "2026-05-10", "retrieved_date": "2026-12-12", "quote": "roughly 40,000 independent shops operate nationwide", "source_tier": 2, "load_bearing": true, "derived_from": null, "replaces": null, "artifact": null, "producer": "opportunity-scout/scout"}
```

Verdict. The checker opened the article, then found the study the article was summarizing. The
study gives a different figure for an earlier year, and no second independent source exists:

```json
{"record": "verdict", "id": "smb-tools-C011", "verdict": "PARTIAL", "checked_url": "https://trade-body.example.org/2024-shop-study", "found_quote": "We estimate 36,500 independent shops as of year-end 2024.", "tier_found": 2, "checked_date": "2026-12-12", "corrected_value": 36500, "corrected_unit": "shops", "corrected_as_of": "2024", "corrected_text": "According to the Trade Body Example study, there were an estimated 36,500 independent bike shops in the United States at the end of 2024.", "second_source_url": "https://industry-news.example.com/shop-count", "second_quote": "roughly 40,000 independent shops operate nationwide", "unverified_reason": null, "note": "The article rounds up the study it summarizes, so the two are one source. Use the study's figure and year.", "checker": "fact-checker/verify/b1"}
```

A consumer may now use only `corrected_text`. If the scout then repairs the claim, it writes a
new claim `smb-tools-C027` with `"replaces": "smb-tools-C011"` and a retraction record for
C011 with `"replaced_by": "smb-tools-C027"`.

## Worked example 3: a program deadline that could not be opened

Claim (the application-writer could open the page in its run):

```json
{"record": "claim", "id": "app-example-accelerator-C002", "idea": null, "doc": "_agents_workspace/scout/08_application-writer_example-accelerator_questions.md", "text": "The Example Accelerator spring batch application deadline is 2027-02-15.", "type": "program", "value": null, "unit": null, "as_of": "2027-02-15", "is_projection": false, "source_url": "https://accelerator.example.com/apply", "publisher": "Example Accelerator", "published_date": null, "retrieved_date": "2026-12-12", "quote": "Applications for the spring batch close on February 15, 2027.", "source_tier": 1, "load_bearing": true, "derived_from": null, "replaces": null, "artifact": null, "producer": "application-writer/draft"}
```

Verdict from a checker whose session could not reach the host:

```json
{"record": "verdict", "id": "app-example-accelerator-C002", "verdict": "UNVERIFIED", "checked_url": null, "found_quote": null, "tier_found": null, "checked_date": "2026-12-19", "corrected_value": null, "corrected_unit": null, "corrected_as_of": null, "corrected_text": null, "second_source_url": null, "second_quote": null, "unverified_reason": "blocked_host", "note": "accelerator.example.com refused twice from this session. Recheck once the host is allowed; a program claim is also past its 7-day window after 2026-12-19.", "checker": "fact-checker/trace/app"}
```

The deadline stays out of the draft's factual sentences until a recheck succeeds, and the host
goes on the blocked-hosts list for the owner.

## A repo-artifact claim

```json
{"record": "claim", "id": "mvp-bike-shop-reorder-C001", "idea": "bike-shop-reorder", "doc": "mvp/bike-shop-reorder/README.md", "text": "The test suite of the bike-shop-reorder MVP has 42 tests and all pass.", "type": "repo-artifact", "value": 42, "unit": "tests passed", "as_of": "2026-12-12", "is_projection": false, "source_url": null, "publisher": null, "published_date": null, "retrieved_date": "2026-12-12", "quote": null, "source_tier": 1, "load_bearing": false, "derived_from": null, "replaces": null, "artifact": {"command": "python -m pytest -q", "output_path": "mvp/bike-shop-reorder/VERIFICATION.md", "observed_value": "42 passed", "repo_path": "mvp/bike-shop-reorder"}, "producer": "venture-lab-orchestrator/B6"}
```
