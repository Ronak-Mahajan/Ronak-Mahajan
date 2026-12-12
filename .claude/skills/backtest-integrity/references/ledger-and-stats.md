# Ledger and statistics

How trials get into the ledger, how the auditor proves the ledger is complete and untouched,
and the formulas behind every reported statistic, written so they can be recomputed without
the package.

The snippets below were run against the `aqr` package on a synthetic panel on 2026-12-12 and
agreed with it. The package was still changing at that time: if a call here fails, read
`agentic-quant-research/aqr/` and follow the code, then say so in your receipt.

## Contents

1. The ledger file
2. Recording a sweep variant
3. Events
4. What each count means
5. Reconciliation (auditor)
6. Formulas
7. Recomputing without the package
8. Tolerances
9. Sources of the formulas

## 1. The ledger file

One JSON object per line, appended and flushed per record, never rewritten. Two kinds of line:

```json
{"type": "trial", "trial_id": 41, "round": 0, "proposer": "quant-researcher/variant", "expr": "cs_rank(neg(ts_delta(close, 5)))", "canonical": "cs_rank(neg(ts_delta(close, 5)))", "complexity": 4, "accepted": false, "stage": "variant", "reason": "H1 variant: horizon=5 delay=1 cost_bps=5", "max_corr": null, "metrics_train": {"ls_sharpe": 0.41, "ls_sharpe_gross": 0.88, "horizon": 5, "delay": 1, "cost_bps": 5.0, "n_quantiles": 5}, "metrics_valid": null, "elapsed": 0.0, "timestamp": 1797000000.0}
{"type": "event", "event": "preregistered", "timestamp": 1797000000.0, "hypotheses_file": "_agents_workspace/quant/02_quant-researcher_hypotheses.md", "hypotheses_sha256": "<64 hex characters>", "planned_variants": 12}
```

(The numbers above are invented to show the shape. Real metric blocks carry more keys.)

Facts that the reconciliation relies on:

- `trial_id` is the position of the record among trial lines, starting at 0, so ids are
  consecutive in file order and a gap or a repeat means the file was edited.
- Metric blocks hold scalars only. Return series are not in the ledger, which is why the
  researcher saves them under `_agents_workspace/quant/artifacts/`. A NaN metric is stored as
  `null`.
- The backtest configuration (`horizon`, `delay`, `n_quantiles`, `cost_bps`) is echoed inside
  each metric block, so two variants of one expression can be told apart from the ledger alone.
- A line that does not parse (a torn last line after a crash) is skipped by the package when
  loading. The auditor counts such lines and reports them.

Open the ledger for writing only as `TrialLedger(<ledger_path>, mode="append")`. Read it as
`TrialLedger.load(<ledger_path>)`, which never opens the file for writing. `mode="fresh"`
moves the existing file to `<ledger_path>.<unix-time>.bak` and restarts every count, so it is
never used without the owner's explicit instruction.

## 2. Recording a sweep variant

`ResearchLoop` marks a repeated expression as a duplicate and does not evaluate it. A variant
of an expression that is already in the ledger (another horizon, delay, cost level, quantile
count, or a re-run after a data-preparation change) therefore has to be recorded directly.

The order is the rule: **compute, append, then read.** A number that has been looked at before
its record exists is a trial that can be forgotten.

```python
from aqr import dsl
from aqr.agents import Trial, TrialLedger
from aqr.backtest import evaluate_factor

ledger = TrialLedger(ledger_path, mode="append")

canonical = dsl.to_str(dsl.parse(expr))
signal = dsl.evaluate(canonical, train)
m = evaluate_factor(signal, train, horizon=5, delay=1, cost_bps=5.0, return_series=True)

trial = Trial(expr=expr, proposer="quant-researcher/variant", round=0)
trial.canonical = canonical
trial.complexity = dsl.complexity(canonical)
trial.metrics_train = m
trial.stage = "variant"
trial.reason = "H1 variant: horizon=5 delay=1 cost_bps=5"
ledger.append(trial)          # before the number is read or compared

m["ls_returns"].to_csv(series_path)   # the series the auditor will recompute from
```

Points of the form:

- `stage = "variant"` keeps the record out of the duplicate count, so it adds one to
  `n_trials`. Do not use `"duplicate"` for a variant: duplicates are excluded from N.
- `reason` names the hypothesis and the full configuration in words.
- `return_series=True` puts the daily long-short return series in the metric block under
  `ls_returns` for saving; the ledger itself stores only the scalars.
- One record per configuration. A sweep over three horizons is three records, appended one at
  a time inside the loop, not after it.

**A validation look for a variant.** Only for a variant that met the preregistered train
condition, and the script applies that condition in code, so nobody reads the train number
and then decides. The validation signal may use train rows as history for its rolling
windows; it is scored only against validation returns. The validation block is attached to
the same trial before its single `append`, which is what makes the look count in
`n_valid_looks`. In the form above, this goes in place of the bare `ledger.append(trial)`:

```python
from aqr.agents import concat_panels

if m["ls_sharpe"] >= train_line:      # the preregistered train condition
    full = dsl.evaluate(canonical, concat_panels(train, valid))
    signal_valid = full.reindex(valid["close"].index)
    trial.metrics_valid = evaluate_factor(signal_valid, valid, horizon=5, delay=1, cost_bps=5.0)
ledger.append(trial)                  # once, with whatever was computed
```

Append each variant once. Two records for one configuration would make the trial ids in the
run report ambiguous.

**A variant that fails to evaluate is still a trial.** Record it without metrics, using the
stage name the loop uses:

```python
trial = Trial(expr=expr, proposer="quant-researcher/variant", round=0)
trial.stage = "eval_error"
trial.reason = "evaluation failed: " + repr(error)[:160]
ledger.append(trial)
```

**After the batch,** close the ledger (`ledger.close()`), then report the counts before and
after and the `trial_id` of every record added. Take the "before" counts from
`TrialLedger.load(<ledger_path>).summary()` at the start of the batch, not from memory.

## 3. Events

Events are ledger lines that are not trials. Write them with
`ledger.log_event(<name>, <keyword fields>)`.
The experiment runner writes events of its own into its own ledgers (`loop_start`,
`loop_end`, `selection_frozen`, `test_session_start`, `test_session_end`); read them as the
record of that experiment's test session.

| Event | Written by | Fields to include | Purpose |
|-------|-----------|-------------------|---------|
| `preregistered` | researcher, before the first backtest of a question | `hypotheses_file`, `hypotheses_sha256`, `planned_variants` | Fixes the plan in time: it must sit earlier in the file than the first trial of the batch |
| `preregistration_amended` | researcher | `hypotheses_file`, `hypotheses_sha256`, `reason` | A change of plan, visible and dated |
| `diagnostic` | researcher | `trial_id` of the factor it concerns, `what`, the configuration | A comparison preregistered as report-only (for example delay 0 beside delay 1). Not a trial, unless its result changes what is reported |
| `test_touched` | `final_evaluation` only | written by the package: `forced`, `n_factors`, `n_trials`, `test_days` | The single look at the test set |

Never write a `test_touched` event by hand and never call `mark_test_touched` directly: the
event must mean that `final_evaluation` ran.

## 4. What each count means

| Count | Definition in the package | Used for |
|-------|---------------------------|----------|
| `n_records` | every trial line, duplicates included | reconciliation against the runs reported |
| `n_trials` | trial lines whose stage is not `duplicate`; unparsable, rejected and failed ones all count | N in the deflated Sharpe |
| `n_evaluated` | trials that have a train metric block | how many backtests really ran |
| `n_valid_looks` | trials that have a validation metric block | how often validation was consulted |
| `sharpe_variance(split, key)` | sample variance (n - 1 in the denominator) of the finite values of `key` across trials on that split | V in the deflated Sharpe |
| `test_touched` | true when any `test_touched` event exists | the one-time test rule |

`summary()` returns all of these plus counts by stage and by proposer.

## 5. Reconciliation (auditor)

The aim is to show three things: every run is in the ledger, nothing earlier was changed, and
the plan came before the results. Work read-only, through `TrialLedger.load` and the standard
library.

1. **State before and after.** From the preflight or the previous audit take the line count
   and the SHA-256 of the file as it was. Now compute the line count, and the SHA-256 of the
   first that-many lines of the current file. They must be equal: an append-only file keeps
   its old prefix byte for byte. A different hash means an earlier line was edited or removed:
   FAIL.
2. **Counts.** Recompute `n_records`, `n_trials`, `n_evaluated` and `n_valid_looks` from the
   raw lines and compare them with `TrialLedger.load(<ledger_path>).summary()` and with the
   before and after figures in the run report. The difference in `n_records` must equal the
   number of runs the report lists.
3. **Trial ids.** Ids run 0, 1, 2 and so on in file order with no gap or repeat. Every id the
   run report claims is present, and no trial line added since the last audit is missing from
   the report.
4. **Runs against the script.** Read `artifacts/<batch>_run.py`. Every call that evaluates a
   signal against returns must lead to a ledger record or a `diagnostic` event. An evaluation
   with neither is a run outside the ledger: FAIL. If the report names no script, this cannot
   be shown: INCONCLUSIVE.
5. **Saved series against the ledger.** For each reported trial, recompute the net annualized
   Sharpe from `artifacts/<batch>_trial-<id>_<split>_returns.csv` and compare it with
   `ls_sharpe` in that trial's metric block. A mismatch means the file and the record are not
   the same run.
6. **Preregistration.** A `preregistered` event exists, lies earlier in the file than the
   first trial of the batch, and its `hypotheses_sha256` equals the SHA-256 of the hypotheses
   file as it is now. If the file changed, there must be a `preregistration_amended` event
   with the new hash; list every amendment and which results already existed when it was
   written.
7. **Rotation.** List the ledger's folder. Any `<ledger name>.<number>.bak` file means the
   ledger was restarted at some point: report it, with its line count, and treat the current
   N as understated unless the owner ordered the restart.
8. **Test touches.** Count `test_touched` events. Zero before the test phase. Exactly one
   after it, with `forced` false, written after the owner gate recorded in `RUN.md`. More than
   one, or one with `forced` true, is a FAIL.
9. **Torn lines.** Report the number of lines that did not parse. One at the very end after a
   crash is explainable; one in the middle is an edit.
10. **Other ledgers.** For each ledger file the preflight listed besides the research ledger,
    report `n_trials` and the events it holds (`read_ledger` in the script reads any of them).
    If a hypothesis declares it was informed by one, check that the deflated Sharpe is also
    shown with that ledger's trials added to N.

Write the figures into the audit report as a small table (before, after, difference,
expected), not as a sentence saying they matched.

## 6. Formulas

Notation: `r` is the series of daily net long-short returns with `n` finite observations,
`mean` and `sd` its mean and its standard deviation with n - 1 in the denominator. Periods per
year are 252. Every Sharpe that is reported, compared or passed between functions is
annualized.

**Sharpe ratio.**

    SR_daily  = mean / sd
    SR_annual = SR_daily * sqrt(252)

**Skewness and kurtosis** use population moments: with `d = r - mean`, `m2 = mean(d^2)`,
`skew = mean(d^3) / m2^1.5`, `kurt = mean(d^4) / m2^2`. Kurtosis is not excess: a normal
series gives 3.

**Standard error of the Sharpe ratio** (returns need not be normal):

    SE(SR_daily) = sqrt( (1 - skew * SR_daily + (kurt - 1) / 4 * SR_daily^2) / (n - 1) )

Multiply by sqrt(252) for the annualized figure.

**Probabilistic Sharpe ratio**, the probability that the true Sharpe exceeds a benchmark
`SR*` (given annualized, converted to daily by dividing by sqrt(252)):

    PSR(SR*) = Phi( (SR_daily - SR*_daily) * sqrt(n - 1)
                    / sqrt(1 - skew * SR_daily + (kurt - 1) / 4 * SR_daily^2) )

`Phi` is the standard normal distribution function.

**Expected maximum Sharpe under no skill.** If N independent trials have no skill and their
annualized Sharpe estimates vary with variance V, the best of them is expected to reach

    SR_0 = sqrt(V) * ( (1 - g) * Phi^-1(1 - 1/N) + g * Phi^-1(1 - 1/(N * e)) )

with g = 0.5772156649015329 (the Euler-Mascheroni constant) and e the base of the natural
logarithm. For N of 1 or less, or V not above zero, SR_0 is 0.

**Deflated Sharpe ratio.**

    DSR = PSR(SR_0)

It answers: how likely is it that the true Sharpe is above what luck alone would have
produced from N tries. N is the ledger's cumulative `n_trials`. V is the cross-trial variance
of annualized train Sharpes; say whether it was taken over gross Sharpes (`ls_sharpe_gross`,
the default of `final_evaluation`) or net ones (`ls_sharpe`), and report both. A rough feel
for the size: with V = 0.4, SR_0 is about 1.4 at N = 50 and about 1.6 at N = 100, so a net
Sharpe of 1.5 found after a hundred tries is what luck looks like.

**Effective number of trials.** Trials that are near-copies of each other are not independent.
With `rho` the average pairwise correlation of the trial return series, clipped to the range 0
to 1:

    N_eff = rho + (1 - rho) * N

Report the deflated Sharpe at N first and at N_eff second. N_eff is the gentler figure; it
never replaces N.

**Probability of backtest overfitting (PBO)** by combinatorially symmetric cross-validation,
on the matrix of daily returns with one column per configuration tried (all of them, not the
survivors):

1. Cut the rows into S contiguous blocks of equal length, S even (10 by default).
2. For each of the C(S, S/2) ways to pick half of the blocks as in-sample (252 ways when S is
   10), the other half is out-of-sample.
3. Find the configuration with the best in-sample Sharpe. Take its rank among all
   configurations by out-of-sample Sharpe (1 is worst, M is best, ties share the average rank)
   and set `w = rank / (M + 1)`.
4. `logit = ln(w / (1 - w))`.
5. PBO is the share of combinations with `logit <= 0`, which is the share in which the
   in-sample winner lands at or below the out-of-sample median.

Around 0.5 is what pure noise gives. Missing returns are treated as 0. The function returns
NaN when there are fewer than two configurations or fewer than 2 * S rows.

**Newey-West t-statistic** of the mean of a series `x` (daily rank IC, or daily returns), with
`e = x - mean(x)` and L lags:

    lrv      = (1/n) * sum(e_t^2) + 2 * sum over j = 1..L of (1 - j / (L + 1)) * (1/n) * sum(e_t * e_(t-j))
    t        = mean(x) / sqrt(lrv / n)

The default L is floor(4 * (n / 100)^(2/9)). Two details of this package matter when
recomputing:

- `evaluate_factor` uses at least `horizon - 1` lags for the IC t-statistics, because labels
  that overlap over a horizon are autocorrelated by construction.
- `aqr.stats.newey_west_tstat` multiplies the variance of the mean by n / (n - 1); the helper
  inside `evaluate_factor` that produces `ic_tstat_nw` does not. The two differ by the factor
  sqrt(n / (n - 1)), which is 0.1 percent at 500 observations. Match the one you are checking.

**p-values** are two-sided from the normal distribution: `p = 2 * (1 - Phi(|t|))`. A missing
t-statistic counts as a test with p = 1.

**Benjamini-Hochberg** over m p-values: sort ascending, find the largest k with
`p_(k) <= k * alpha / m`, reject the k smallest. As adjusted values:
`q_(i) = min over j >= i of ( p_(j) * m / j )`, capped at 1; reject where `q <= alpha`.

**Bonferroni:** reject where `p <= alpha / m`.

m is the number of tests actually made, failed and uninteresting ones included.

**Stationary block bootstrap interval.** Resample the return series in blocks whose lengths
are random with a mean of about n^(1/3), wrapping around the end, recompute the statistic on
each resample, and take percentiles. It keeps the serial dependence that an ordinary bootstrap
destroys. Its result depends on the seed, so reproduce it with the same seed and the package,
and report the level, the mean block length and the number of resamples.

## 7. Recomputing without the package

`scripts/recompute.py` in this skill folder implements section 6 and the ledger counts with
the Python standard library only. It shares no code with `aqr.stats`, so an error there cannot
hide in the check. It was compared with the package on 2026-12-12 and agreed to at least
twelve significant digits on Sharpe, standard error, PSR, expected maximum Sharpe, DSR, both
Newey-West variants, adjusted p-values and PBO.

Use it in one of two ways:

- **As a command,** for the usual check of one reported series:

      python .claude/skills/backtest-integrity/scripts/recompute.py <returns.csv> <ledger_path>

  It prints the ledger counts and, for the series, the number of days, net annualized Sharpe,
  its standard error, PSR, and the deflated Sharpe under both the gross and the net trial
  variance with the expected maximum Sharpe for each.
- **As a module,** copied to `_agents_workspace/quant/audit_scripts/` and imported by the
  audit script of the batch, when you need the pieces:

| Function | Returns |
|----------|---------|
| `read_series(path)` | the last column of a CSV as a list of finite numbers |
| `read_matrix(path)` | the columns of a CSV whose first column is the date; blank cells become 0.0 |
| `read_ledger(path)` | trial records, event records, and the number of lines |
| `sha256_first_lines(path, n_lines)` | the hash used in reconciliation step 1 |
| `ledger_counts(trials, events)` | `n_records`, `n_trials`, `n_evaluated`, `n_valid_looks`, number of test touches |
| `trial_sharpe_variance(trials, key, split)` | V, from the raw records |
| `sharpe_annual`, `sharpe_se_annual`, `psr`, `expected_max_sharpe`, `dsr` | the statistics of section 6 |
| `newey_west_tstat(x, lags, small_sample)` | `small_sample=True` matches `aqr.stats`; `False` matches `ic_tstat_nw` |
| `pvalue_two_sided`, `bh_adjusted` | multiple-testing pieces |
| `pbo_cscv(columns, n_splits)` | PBO and the number of combinations |
| `effective_n(columns, n_trials)` | N_eff |

If the script is missing or fails, write the functions yourself from section 6 and say so; do
not fall back to calling `aqr.stats` and reporting that as an independent check. Calling the
package as well is useful as a third figure beside the reported one and the recomputed one.

Two cautions:

- **Read the right column.** `read_series` takes the last column. If a saved file has several
  columns, check the header first.
- **Never recompute on the test panel.** The test figure is reproduced from the saved test
  return series only.

## 8. Tolerances

These are this repo's conventions, set so that floating-point noise passes and a different
run does not. State the tolerance you applied next to every comparison.

| Quantity | Agreement means |
|----------|-----------------|
| Sharpe, recomputed from the same saved series | absolute difference at most 0.01 |
| Sharpe in the ledger against the saved series of that trial | absolute difference at most 0.01 |
| PSR and DSR | absolute difference at most 0.005 |
| Expected maximum Sharpe | absolute difference at most 0.01 |
| Rank IC t-statistic | relative difference at most 1 percent |
| PBO on the same matrix | absolute difference at most 0.01 |
| N_eff | relative difference at most 5 percent |
| Ledger counts, trial ids, hashes | exact |

N_eff is looser because the package correlates each pair of series over the dates both have,
while `read_matrix` fills blank cells with 0.0; on a seven-column synthetic matrix with
warm-up blanks the two gave 4.60 and 4.64.

A difference beyond tolerance is not rounded away or explained in passing. It is a FAIL on
"a reported number does not reproduce" until the cause is found, and the cause goes in the
audit report.

## 9. Sources of the formulas

The docstring of `aqr/stats.py` names these, by author and year:

- Bailey and Lopez de Prado (2012), "The Sharpe Ratio Efficient Frontier": the probabilistic
  Sharpe ratio.
- Bailey and Lopez de Prado (2014), "The Deflated Sharpe Ratio": the deflated Sharpe ratio and
  the expected maximum Sharpe.
- Bailey, Borwein, Lopez de Prado and Zhu (2017), "The Probability of Backtest Overfitting":
  CSCV and PBO.
- Newey and West (1987): the autocorrelation-consistent t-statistic.
- Benjamini and Hochberg (1995): false discovery rate control.
- Politis and Romano (1994): the stationary bootstrap.

That list is what the code's author wrote, not a checked bibliography. Before any of these
goes into a published report, it becomes a claim record under `claim-verification`: the
identifier resolves, and the paper states the formula it is cited for.
