---
name: backtest-integrity
description: "Integrity rules and audit procedure for all quant research in agentic-quant-research: look-ahead and leakage tests (truncation invariance, delay and shift checks, shuffled-label and planted-leak canaries), the append-only trial ledger in which every proposal, variant, sweep point and failed run counts, deflated Sharpe with the cumulative trial count, PBO via CSCV, train / validation / test discipline with a logged one-time test touch, cost realism, and the survivorship and data caveats that must appear in every report. Use whenever anyone proposes, runs, reports or audits a factor, signal, strategy or backtest: test this factor, what is the Sharpe, is this alpha real, run the research loop, audit this backtest, check for look-ahead, how many trials, deflated Sharpe, PBO. Follow-ups: re-audit, re-run with costs, add variants, update the report. Not for verifying web-sourced facts (claim-verification) or general code QA (mvp-slice)."
---

# Backtest integrity

A backtest can be wrong in ways that make it look better, and a search over many backtests
will find a good-looking one whether or not anything real is there. This skill is the set of
rules the `quant-researcher` works under and the procedure the `backtest-auditor` runs, so that
a number reported from this repo means what it says.

The detailed references:

- `references/lookahead-battery.md`: the leakage checks, with runnable sketches.
- `references/ledger-and-stats.md`: how trials are ledgered and reconciled, the formulas
  behind every statistic, and the tolerances for calling two numbers equal.
- `scripts/recompute.py`: those formulas and the ledger counts in the Python standard
  library only, for the auditor's independent recomputation.

## 1. Three questions before a result is believed

1. **Could the signal at time t know anything from after t?** This covers the code (a shifted
   index, a full-sample statistic), the data (a universe chosen with hindsight), and the
   researcher (a parameter picked after seeing later results).
2. **How many things were tried?** The best of many trials looks good by luck alone. A Sharpe
   ratio means nothing without the number of trials behind it and how much they varied.
3. **Does it survive costs and a fresh sample?** A result that exists only before costs, only
   at an untradable delay, or only on the data it was found on is not a result.

A report that cannot answer all three does not call anything a finding.

## 2. The code is the source of truth

The rules below are enforced by the `aqr` package where possible. Re-read
`agentic-quant-research/aqr/` at run time: the package was still changing when this was
written, and when the code and this section disagree, the code wins and the disagreement goes in
your receipt. Observed on 2026-12-12:

| Module | What it guarantees or provides |
|--------|--------------------------------|
| `aqr/dsl.py` | The factor language. Its causality contract: the output row for date t depends only on input rows up to t; time-series operators look back over a trailing window; no global statistics, no centred windows, no negative shifts. Tested for every operator in `tests/test_dsl.py` |
| `aqr/backtest.py` | `evaluate_factor(signal, panel, horizon=1, n_quantiles=5, cost_bps=5.0, delay=1, ...)`. The signal of day t is known at the close of t, traded at the close of t + `delay`, and earns the close-to-close return from t + `delay` to t + `delay` + `horizon`. `cost_bps` is charged on every dollar traded. `ls_sharpe` is net of costs, `ls_sharpe_gross` is before costs, both annualized with 252 periods |
| `aqr/data.py` | `load_panel(source)`: `"real"` loads the S&P file and raises if it is unavailable; `"auto"` falls back to a synthetic panel, loudly, and sets `panel.meta["fallback"]`. `split_panel(panel, train_end, valid_end)` returns train, validation and test pieces that each contain only their own closes. `make_synthetic_panel` builds a panel with one planted signal |
| `aqr/agents/ledger.py` | `TrialLedger(path, mode="append")`: append-only JSON Lines, flushed per record. Counts `n_records`, `n_trials`, `n_evaluated`, `n_valid_looks`; `sharpe_variance(split, key)`; `log_event`; `test_touched`; `summary()`. `TrialLedger.load(path)` is a read-only view. `mode="fresh"` rotates the existing file aside |
| `aqr/agents/critic.py` | Fixed gates applied in order (parse, complexity, coverage, train t-statistic, correlation with the library, validation t-statistic). Thresholds are set before the loop and never adapt |
| `aqr/agents/orchestrator.py` | `ResearchLoop` receives only the train and validation panels and records every proposal. `final_evaluation` is the only function that takes the test panel; it logs a `test_touched` event and refuses a second call unless forced |
| `aqr/stats.py` | `sharpe`, `probabilistic_sharpe`, `expected_max_sharpe`, `deflated_sharpe`, `deflated_sharpe_report`, `effective_n_trials`, `pbo_cscv`, `newey_west_tstat`, `tstat_to_pvalue`, `benjamini_hochberg`, `bonferroni`, `stationary_block_bootstrap_ci`. numpy and the standard library only |

## 3. Preregistration

Before the first backtest of a question, the researcher writes
`_agents_workspace/quant/02_quant-researcher_hypotheses.md` and logs a `preregistered` event in
the ledger that names the file and its SHA-256. The file states, for each hypothesis:

- the rationale, in a sentence that could turn out wrong;
- the expressions in the `aqr` DSL;
- the universe and the data source (`"real"` or a named synthetic control);
- train, validation and test dates, and how the boundary embargo is achieved (section 5);
- costs, delay, horizon and quantiles;
- the primary metric and the success line (for example: net annualized Sharpe on validation
  above a stated value, with a deflated Sharpe at or above the reporting line);
- the planned number of variants, and which diagnostics are report-only (section 4);
- what informed it: "nothing from this data", or the earlier ledger, results file or report
  the idea was taken from (section 4, "Other ledgers on the same data");
- the rule for touching the test set: which factors, under what condition, exactly once.

The reason for writing this first is that a success line chosen after seeing results always
fits them. An amendment is allowed, as a new `preregistration_amended` event with the reason;
the auditor reports every amendment and what was already known when it was made.

## 4. The trial ledger

**One ledger, append mode, through the package.** Open it as
`TrialLedger(<ledger_path>, mode="append")`, where `ledger_path` comes from the run's `RUN.md`.
Trials from earlier sessions on the same data keep counting, which is the point. Never edit the
file by hand, never keep runs outside it, and never open it with `mode="fresh"`: that rotates
the file to a `.bak` copy and restarts the count. A restart or rotation needs the owner's
explicit instruction, and the auditor reports any `.bak` file it finds beside the ledger.

**What counts as a trial.** Anything whose result could influence which factor or
configuration gets reported:

- every proposed expression, including duplicates, unparsable ones and ones that crash;
- a sign flip or any rewrite of an expression;
- each point of a sweep over windows, horizon, delay, quantiles or costs;
- a re-run after changing the data preparation or the universe.

When unsure, it is a trial. Under-counting is the error that makes luck look like skill;
over-counting only makes the bar higher.

**How to record.**

- *Expression search:* run it through `ResearchLoop` with `ledger=` passed explicitly. Without
  it the loop records into memory and the trials are lost.
- *Variants of an expression already in the ledger:* the loop marks a repeated expression as a
  duplicate and does not evaluate it, so a horizon, delay or cost variant must be recorded
  directly. Build a `Trial`, attach the metrics, and append it before reading the number. The
  form is in `references/ledger-and-stats.md` under "Recording a sweep variant".
- *Report-only diagnostics:* a comparison that was preregistered as never used for selection
  (delay 0 beside delay 1, a cost-sensitivity row for an already chosen factor) is logged with
  `log_event("diagnostic", ...)` and is not a trial. If its result changes what is reported, it
  was a trial after all: record it as one.

**Reconcile before and after.** Every run report states the ledger counts before and after the
batch (`n_records`, `n_trials`, `n_evaluated`, `n_valid_looks`) and the trial ids it added. The
auditor checks that the difference equals the runs reported and that no earlier line changed.

**Other ledgers on the same data.** The experiment runner
`agentic-quant-research/experiments/run_experiment.py` keeps ledgers of its own, one per search
arm, under its output folder (`results/ledgers/` by default). It starts each of them fresh on
every run and scores its frozen selections on its own test split. Those files are the record
of a designed experiment. They are not the research ledger, and research under this skill
never writes to them. They are, however, earlier exposure of the same panel:

- The preflight lists every ledger file under `agentic-quant-research/` other than the research
  ledger, with its trial count and whether it records a test session.
- A hypothesis taken from such a run (a factor from its library, a parameter chosen from its
  results, a pattern seen in its plots) inherits that run's trials: add its `n_trials` to N,
  and show the deflated Sharpe both ways.
- A test period that an earlier run already scored is not untouched for a hypothesis informed
  by that run. Report its test figure as "previously exposed", not as out-of-sample.
- Re-running the experiment is a batch of trials too. Give the run a new `--tag` or `--out` so
  the existing ledgers are not rotated, and have the orchestrator record it in `RUN.md`.

## 5. Splits and the test set

- **Split by time,** with `split_panel`. Train is for search. Validation is consulted only for
  candidates that already passed the train gates, and every look is counted
  (`n_valid_looks`). Test is touched once.
- **Embargo.** A label must not reach across a split boundary. `split_panel` gives each piece
  only its own closes, so the last `delay + horizon` signal dates of a piece have no label
  inside it and go unscored: that is the embargo. Research code that builds splits any other
  way (slicing a full-sample signal or label frame) must drop at least `horizon + delay`
  trading days at each boundary and say so in the hypotheses file.
- **Warm-up is allowed, labels are not.** Computing a validation signal with train rows as
  history for its rolling windows is causal and leaks nothing. Scoring it against returns from
  another split is a leak.
- **The test touch.** Only for factors with an auditor PASS, only when the preregistered rule
  is met, and only after the owner gate. Use `final_evaluation`, which logs the touch; never
  pass `force=True`. A test touch is any evaluation against test-period returns whose result
  is seen by someone who can still change the factor set, the configuration or the reporting
  rule. After it, none of those may change. The auditor never re-evaluates on the test panel;
  it reproduces the number from the saved test return series.
- **Choosing by validation is search on validation.** Picking among variants by their
  validation metrics is legitimate only if those looks are counted and the report says the
  validation number is selected, not out-of-sample.

## 6. The look-ahead battery

Run by the auditor on every reported factor, and available to the researcher as a self-check.
Procedures and code sketches are in `references/lookahead-battery.md`.

| Check | What it shows | Failure means |
|-------|---------------|---------------|
| Suite | The package's causality, timing, split and test-touch tests exist, are not skipped, and pass | Preflight FAIL: no research runs |
| Truncation invariance | The signal up to a cut date is bit-identical whether or not later data exists, at several cut dates | The signal uses the future |
| Delay 0, 1, 2 side by side | Where the edge lives in time | An edge present only at delay 0 cannot be traded |
| Shuffled-label canary | With the signal's cross-section shuffled within each date, performance vanishes | The pipeline manufactures performance |
| Planted-leak canary | A signal built from the forward returns scores near-perfectly, and a deliberately leaky transform is caught by the truncation check | The detectors cannot see a leak, so their silence proves nothing |
| Synthetic controls | On `make_synthetic_panel` the planted signal is recovered, and a pure-noise search is deflated away | The pipeline cannot tell signal from noise |
| Data-preparation leaks | Normalization, winsorization, universe filters and fills use only the past | A full-sample statistic or a backward fill entered the signal |
| Leak through the researcher | Parameters, the factor set and the success line were fixed before the results they depend on | Selection happened on validation or test without being counted |

A canary that misbehaves fails every factor in the batch, because it means the instrument is
broken, not the factor.

## 7. Costs and tradability

- **Headline numbers are net and delayed.** Net of `cost_bps`, with `delay` of at least 1. A
  delay-0 figure may appear only beside the delayed one, labelled "not tradable". A delay-0
  headline is a FAIL.
- **Show cost sensitivity:** the same factor at several cost levels, including zero, with the
  break-even cost where net Sharpe crosses zero, and the turnover.
- **Say what the cost model leaves out.** `cost_bps` is one flat charge per dollar traded. It
  has no bid-ask spread by name, no market impact, no borrow cost and no short-availability
  limit, and execution is assumed at the closing price. A high-turnover factor that depends on
  small names is flattered by this.

## 8. Statistics to report

Compute with `aqr.stats`; the auditor recomputes from the saved series with the formulas in
`references/ledger-and-stats.md`.

| Statistic | How | Report with |
|-----------|-----|-------------|
| Net annualized Sharpe | `sharpe` on daily net long-short returns | split, costs, delay, number of days |
| Rank IC and its t-statistic | mean daily rank IC; Newey-West t-statistic (`ic_tstat_nw`) | lags used when the horizon exceeds 1 |
| Probabilistic Sharpe (PSR) | `probabilistic_sharpe(returns, 0.0)` | honest only on a sample that was not searched |
| Deflated Sharpe (DSR) | `deflated_sharpe(returns, n_trials, var_trial_sharpes)` | N = the ledger's cumulative `n_trials`; V = the cross-trial variance of annualized Sharpes, saying whether it is of net or gross Sharpes; the expected maximum Sharpe under no skill |
| Effective N | `effective_n_trials(returns_matrix, n_trials)` | as a second figure beside the raw N, never instead of it |
| PBO | `pbo_cscv(returns_matrix, n_splits=10)` on the return matrix of all configurations | number of configurations and of splits |
| Multiple testing | `benjamini_hochberg` and `bonferroni` over the p-values of all trials or all hypotheses | number of tests |
| Bootstrap interval | `stationary_block_bootstrap_ci` on the net return series | level, block length, number of resamples |

Three points that are easy to get wrong:

- **N is cumulative.** The deflated Sharpe uses every trial in the ledger on this data, across
  sessions, not the trials of today's batch.
- **Which variance.** `final_evaluation` uses the variance of gross train Sharpes by default
  and explains why in its docstring: costs drag the net Sharpes of random formulas far below
  zero, which inflates their variance with something that is not luck. Report the variance used
  and give the net one beside it. The deflated Sharpe itself is computed on net returns.
- **PBO needs the whole matrix.** It is computed from the return series of all configurations
  tried, not the survivors. With fewer than about ten configurations the estimate is too coarse
  to carry weight: report it as "not informative (M configurations)".

**Reporting lines.** By this repo's convention a factor is described as distinguishable from
luck only with a deflated Sharpe at or above 0.95 and, where a configuration matrix exists, a
PBO below 0.5. These are conventions, not guarantees: passing them does not make a factor
profitable, and they may be tuned by the owner. Below the line the report says "not
distinguishable from luck after N trials" and makes no alpha claim.

## 9. Data caveats required in every report

Every report on the S&P panel carries these, in its own section, taken from the auditor's
preflight for that run. The first block was measured from
`agentic-quant-research/data/all_stocks_5yr.csv` on 2026-12-12 (SHA-256 beginning `6aea253c`,
ending `e716cf`); if the preflight measures something different, the file changed and the
preflight's numbers are the ones to use.

Measured from the file:

- 619,040 rows, 505 tickers, 1,259 trading dates, 2013-02-08 to 2018-02-07.
- All 505 tickers are present on the final date and 476 on the first. The universe is the set
  of survivors as of the end of the sample: no stock that was delisted, acquired or dropped
  from the index is in it, and the universe on any earlier date was not knowable on that date.
- Empty cells: 11 in open, 8 in high, 8 in low; none in close or volume.
- AAPL's close moves from 92.22 on 2014-06-06 to 93.70 on 2014-06-09, across its 7-for-1 split,
  so that split is adjusted in the file.

Stated by `aqr/data.py` and `data/PROVENANCE.md`, to be confirmed by the preflight and not
repeated as independently verified:

- prices are split-adjusted but not dividend-adjusted, so returns are price returns;
- spin-offs and a few splits are unadjusted and appear as large one-day moves, listed in
  `panel.meta["suspect_returns"]`;
- the panel drops tickers with too few observations, so report both `n_tickers_raw` and
  `n_tickers` from `panel.meta`.

Limits that follow from the data and the cost model:

- no delisting returns, so the short leg never suffers a failure and buy-the-loser factors are
  flattered;
- no borrow costs and no short-availability data;
- daily bars only: nothing intraday, execution assumed at the close;
- one five-year window in one market regime, too short for slow factors;
- results are an optimistic bound, not an estimate of tradable performance.

Also state `panel.meta["source"]`. A number computed on the synthetic fallback says nothing
about markets. When an LLM proposed a factor, say so: a 2013-2018 sample lies before the model's
training cutoff, so the model may have seen that period and what was published about it.
Out-of-sample to the search is then not out-of-sample to the model.

## 10. The report

`_agents_workspace/quant/06_quant-researcher_report.md`, published by the orchestrator to
`agentic-quant-research/research/<YYYY-MM-DD>_<topic>.md`:

```markdown
# <topic>: <one-line answer, including "no" or "not distinguishable from luck">

## Question
## What was preregistered
<hypotheses, success line, splits, costs, test-touch rule; path of the hypotheses file>
## Trials
<ledger path; n_records, n_trials, n_evaluated, n_valid_looks before and after; trial ids;
anything preregistered that was not run; amendments; other ledgers on the same data and
whether any of them informed the hypotheses>
## Results
<table: factor | split | net Sharpe | gross Sharpe | rank IC t-stat | turnover | days>
<delay 0 beside delay 1, labelled; cost sensitivity>
## Selection-bias corrections
<DSR with N, V and the expected maximum Sharpe under no skill; effective N; PBO with the number
of configurations; multiple-testing counts; bootstrap interval>
## Auditor verdict
<quoted verbatim, per factor, with the audit report path>
## Test set
<"untouched", or the single logged touch: date, rule met, result>
## Data and limitations
<the caveats of section 9>
## What this does and does not show
## Next step
```

Wording rules:

- No factor without an auditor PASS is called a finding, an edge, alpha or a signal. It is "a
  candidate" before the audit and "invalidated" after a FAIL that two fix rounds did not clear.
- PASS is reported as "no integrity violation found", never as "validated" or "profitable".
- Every number carries its split and whether it is net or gross.
- Validation numbers of a selected factor are labelled "selected on validation".
- A negative result is written as plainly as a positive one would be. "Nothing survived N
  trials" is a complete report.
- Papers are cited under `claim-verification`: the identifier resolves and the paper says what
  it is cited for.

## 11. Auditor verdicts

One verdict per factor, each in a sentence the researcher can quote verbatim.

| Verdict | When |
|---------|------|
| FAIL | Any look-ahead check fails; the ledger does not reconcile (records added differ from runs reported, a trial id is missing, an earlier line changed, the file was rotated); a run happened outside the ledger; the test set was touched without a log entry, more than once, or with `force`; a reported number does not reproduce within tolerance; the headline is a delay-0 or gross figure; a canary misbehaves (this fails the whole batch) |
| INCONCLUSIVE | A check could not be run (missing series, missing script, data absent); the sample or the number of configurations is too small to say anything; the run report names no script, so it cannot be shown that every evaluation was ledgered |
| PASS | Every check ran and none found a violation. It means "no integrity violation found". It does not mean the factor is profitable, and a factor with a PASS and a deflated Sharpe below the reporting line is still not distinguishable from luck |

The auditor has a veto: on FAIL nothing about that factor is reported as a result. The fix is
new work recorded as new trials. Old records are never edited to make an audit pass.

## 12. Preflight

Before any research runs, the auditor confirms the ground is sound and writes
`_agents_workspace/quant/01_backtest-auditor_preflight.md`:

1. Run the test suite inside `agentic-quant-research/` (`python -m pytest`) and record passed,
   failed and skipped. A skipped look-ahead test is not a passing one.
2. List the look-ahead, timing, split and test-touch tests that exist now
   (`python -m pytest --collect-only -q`) and confirm each passed.
3. Record the ledger's state: whether the file exists, its line count and SHA-256, the counts
   from `TrialLedger.load(<ledger_path>).summary()`, whether the test set is already marked as
   touched, and any `.bak` file beside it.
   Then list the other ledger files under `agentic-quant-research/` (section 4), each with its
   trial count and any test-session events, as the record of earlier exposure of this data.
4. Measure the data facts of section 9 from the file and compare them with the numbers there.
5. Check the adjustment statements against prices instead of repeating them.
6. Verdict: PASS, or FAIL with the reason. On FAIL the orchestrator sends the repair through
   the build loop and re-runs the preflight; no research runs until it passes.

The preflight is re-run whenever `aqr` code that touches signal timing, the ledger or the
statistics has changed.
