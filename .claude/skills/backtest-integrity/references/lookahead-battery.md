# The look-ahead battery

The leakage checks the `backtest-auditor` runs on every reported factor. Each check has a
purpose, a procedure, the observation that counts as a pass, and what a failure means. The
auditor's scripts live under `_agents_workspace/quant/audit_scripts/`; every row of its checks
table carries the command and an excerpt of the output.

The code sketches use the `aqr` API as observed on 2026-12-12 and were run against the package
on a synthetic panel that day. Confirm names against the current code before relying on them.

Ground rules for the auditor:

- Use the train panel for canaries and re-runs. Use validation only for trials whose
  validation look is already in the ledger. Never evaluate anything on the test panel.
- Never write to the ledger. Read it with `TrialLedger.load(<ledger_path>)`.
- Load real data with `load_panel("real")`, and record `panel.meta["source"]`.

## Contents

1. The suite
2. Truncation invariance
3. Future perturbation
4. Delay 0, 1 and 2 side by side
5. Shuffled-label canary
6. Planted-leak canary
7. Synthetic controls
8. Data-preparation leaks
9. Leak through the researcher
10. What to record

## 1. The suite

**Purpose.** The package enforces causality and timing by test. If those tests are missing,
skipped or failing, nothing built on the package can be trusted.

**Procedure.** From `agentic-quant-research/`:

```text
python -m pytest --collect-only -q      # which tests exist now
python -m pytest -q                     # passed, failed, skipped
```

Confirm by name that tests of these four kinds exist and passed (names as observed; list what
exists now):

| Kind | Observed tests |
|------|----------------|
| Operator causality | `test_causality_every_op`, `test_truncation_invariance_every_op`, `test_causality_fuzz_random_mutated_and_crossed` in `tests/test_dsl.py` |
| Backtest timing | `test_delay_is_honoured`, `test_same_day_return_is_not_tradable_with_default_delay`, `test_pnl_before_t_ignores_prices_and_signals_after_t`, `test_shifting_signal_by_a_day_destroys_the_result` in `tests/test_backtest.py` |
| Split independence | `test_split_pieces_are_independent_of_later_data` in `tests/test_data.py` |
| Test-set guard and counting | `test_loop_never_receives_test_data_by_construction`, `test_final_evaluation_touches_test_once_and_reports_raw_vs_deflated`, `test_loop_records_every_trial_and_respects_budget` in `tests/test_agents.py` |

**Pass.** All present, none skipped, all passing. **Failure** is a preflight FAIL.

## 2. Truncation invariance

**Purpose.** A causal signal's value on date t cannot depend on whether data after t exists. If
cutting the data at t changes the signal at or before t, the signal used the future.

**Procedure.** For each reported expression, on the real panel, at three or more cut dates
spread over the sample (not only near the start):

```python
import numpy as np
from aqr import dsl
from aqr.data import slice_panel

def truncation_check(make_signal, panel, cut):
    full = make_signal(panel)
    part = make_signal(slice_panel(panel, end=cut))
    return np.array_equal(full.loc[:cut].to_numpy(), part.to_numpy(), equal_nan=True)

def from_expr(expr):
    return lambda p: dsl.evaluate(expr, p)

for cut in cut_dates:
    print(cut, truncation_check(from_expr(expr), panel, cut))
```

`truncation_check` takes any function from a panel to a signal frame, so it also covers
signals built outside the DSL.

**Pass.** `True` at every cut date: bit-identical, with NaN in the same places.
**Failure** is look-ahead in the signal: FAIL.

## 3. Future perturbation

**Purpose.** The same question asked another way, which also catches code that reads the future
without changing its output length.

**Procedure.** Copy the panel, multiply every price after a cut date by random factors, and
recompute the signal. Rows up to the cut must be unchanged; rows after it must change, or the
check is vacuous.

```python
def perturb_after(panel, cut, seed):
    rng = np.random.default_rng(seed)
    out = dict()
    for key, frame in panel.items():
        if key == "returns":
            continue
        frame = frame.copy()
        mask = frame.index > cut
        noise = np.exp(rng.normal(0.0, 0.05, size=(int(mask.sum()), frame.shape[1])))
        frame.loc[mask] = frame.loc[mask].to_numpy() * noise
        out[key] = frame
    out["returns"] = out["close"].pct_change(fill_method=None)
    return out

base = dsl.evaluate(expr, panel)
pert = dsl.evaluate(expr, perturb_after(panel, cut, seed=1))
same_past = np.array_equal(base.loc[:cut].to_numpy(), pert.loc[:cut].to_numpy(), equal_nan=True)
changed_future = not np.array_equal(base.loc[cut:].to_numpy(), pert.loc[cut:].to_numpy(), equal_nan=True)
```

**Pass.** `same_past` and `changed_future` both true. `changed_future` false means the
perturbation never reached the signal and the check proved nothing: INCONCLUSIVE for that check.

## 4. Delay 0, 1 and 2 side by side

**Purpose.** To see where in time the edge lives. With `delay=0` the position is taken at the
same close that produced the signal, which cannot be done in practice.

**Procedure.** Evaluate the factor on train at delays 0, 1 and 2, same horizon and costs:

```python
from aqr.backtest import evaluate_factor

signal = dsl.evaluate(expr, train)
for d in (0, 1, 2):
    m = evaluate_factor(signal, train, horizon=h, delay=d, cost_bps=c)
    print(d, m["rank_ic_mean"], m["ic_tstat_nw"], m["ls_sharpe"], m["ls_sharpe_gross"])
```

**Read it like this.**

| Pattern | Meaning |
|---------|---------|
| Strong at delay 0, gone at delay 1 | The edge is in the untradable same-close return. Not a tradable result |
| Similar at delays 0, 1, 2, fading slowly | Consistent with a real, slow signal |
| Implausibly strong at delay 1 (daily rank IC far above what published factors show) | Suspect a leak; run checks 2, 3 and 8 before anything else |

**Pass.** The report's headline is the delay-1 (or longer) figure and the table is shown.
A delay-0 headline is a FAIL whatever the other checks say.

## 5. Shuffled-label canary

**Purpose.** If the link between the signal and the future returns is destroyed, performance
must vanish. If it does not, the pipeline is producing performance by itself.

**Procedure.** Shuffle the signal's values across tickers within each date, which keeps each
day's distribution but removes all information about which stock has which value. Do it for at
least 20 seeds and compare the real factor with the distribution.

```python
import pandas as pd

def shuffle_within_dates(signal, seed):
    rng = np.random.default_rng(seed)
    vals = signal.to_numpy(dtype=float).copy()
    for i in range(vals.shape[0]):
        ok = np.isfinite(vals[i])
        vals[i, ok] = rng.permutation(vals[i, ok])
    return pd.DataFrame(vals, index=signal.index, columns=signal.columns)

real = evaluate_factor(signal, train, horizon=h, delay=1, cost_bps=c)
canary = [evaluate_factor(shuffle_within_dates(signal, s), train, horizon=h, delay=1, cost_bps=c)
          for s in range(20)]
```

Shuffle within dates, not across dates: a slow signal keeps much of its ranking from day to
day, so moving whole days around does not destroy the information.

**Pass.** The canary rank-IC t-statistics are scattered around zero (most within plus or minus
2), the canary gross Sharpes are scattered around zero, the canary net Sharpes are negative
because a random book turns over completely, and the real factor's t-statistic lies outside the
canary range.
**Failure.** Canaries that perform mean the pipeline is suspect: FAIL for every factor in the
batch. A real factor that sits inside the canary range has shown nothing, which is a result to
report, not an integrity failure.

## 6. Planted-leak canary

**Purpose.** To prove the instruments can see a leak. A detector that has never been shown a
leak gives no assurance by staying quiet.

**Procedure, part one: the backtest sees a leak.** Build a signal from the labels themselves,
outside the DSL (the DSL cannot express it), and score it:

```python
from aqr.backtest import forward_returns

leak = forward_returns(train, horizon=h, delay=1)
m = evaluate_factor(leak, train, horizon=h, delay=1, cost_bps=c)
print(m["rank_ic_mean"], m["ls_sharpe"])
```

**Pass.** Mean rank IC at or very near 1 and an absurd Sharpe. If a perfect-foresight signal
does not score near-perfectly, signal and label are misaligned somewhere.

**Procedure, part two: the detector catches a leak.** Feed deliberately leaky transforms to the
truncation check of section 2:

```python
tomorrow = lambda p: p["close"].shift(-1) / p["close"] - 1.0
full_sample_norm = lambda p: (p["close"] - p["close"].mean()) / p["close"].std()

for cut in cut_dates:
    print(truncation_check(tomorrow, panel, cut), truncation_check(full_sample_norm, panel, cut))
```

**Pass.** `False` for both at every cut date: the check flags them.
**Failure.** A leak that is not flagged means the detector is broken. Every factor in the batch
is INCONCLUSIVE at best until the detector is fixed, and FAIL if results were already reported
on its strength.

## 7. Synthetic controls

**Purpose.** A positive control (a known signal is found) and a null control (a search over
noise is not mistaken for skill).

**Procedure.**

- Positive: on `make_synthetic_panel`, evaluate the planted expression (it is in the returned
  info under `expr`, with the planted IC). Its rank IC should be close to the planted value and
  clearly different from zero.
- Null: the package's own test `test_pure_noise_search_looks_good_in_sample_but_is_deflated_away`
  runs a search on noise and checks that the best in-sample trial is deflated away. Confirm it
  exists and passes.

Synthetic runs are controls. They are logged as such, kept out of the ledger for the real data,
and never reported as market results.

## 8. Data-preparation leaks

**Purpose.** Leaks often enter before the signal is computed. Inspect the data path and any
preprocessing in the run script.

| Look for | Why it leaks | What is acceptable |
|----------|--------------|--------------------|
| Normalization or winsorization with full-sample statistics | The mean, standard deviation or quantile includes the future | Trailing-window or cross-sectional statistics on the current date only |
| Backward fill of missing values | Copies a later value into an earlier date | Forward fill, or leave missing |
| Universe filter using the whole sample (for example "tickers with enough observations overall") | Membership on a date depends on later data | State it as a limitation and check the result without the filter where possible |
| The survivor universe of the S&P file | Every ticker survived to the end | Cannot be removed with this file; must be stated in every report |
| Labels or return series crossing a split boundary | Train rows scored with validation-period returns | Each split scored only with its own closes |
| Parameters fitted on the full sample (a regression, a threshold) | The fit includes the future | Fit on train only, apply forward |

Run the truncation check of section 2 on the run script's own signal-building function when it
does any preprocessing outside the DSL.

## 9. Leak through the researcher

**Purpose.** Code can be perfectly causal while the person or agent running it selects with
hindsight. This check compares what was fixed in advance with what happened.

- The `preregistered` event is earlier than the first trial of the batch, and the SHA-256 it
  records matches the hypotheses file as it is now.
- Expressions, variants, splits, costs and delay that ran are the ones preregistered. Anything
  else is either a ledgered additional trial or a FAIL.
- Every evaluation in the run script appears in the ledger. Search the script for calls that
  evaluate a factor and match each to a trial id or a logged diagnostic.
- The number of validation looks in the report equals the ledger's.
- The ledger has no `test_touched` event before the owner gate, at most one after it, and none
  marked as forced.
- The run script never loads or slices the test panel outside `final_evaluation`.
- The success line in the report is the one in the hypotheses file.
- The "informed by" line of each hypothesis is true. Compare the hypothesis expressions with
  the libraries and top trials of the other ledgers listed in the preflight: an expression
  that appears there, declared as informed by "nothing from this data", is selection that was
  not counted.

## 10. What to record

For each check, one row in the audit report's checks table:

```text
| Check | Command | Output excerpt | Result |
```

and, for each factor, the verdict sentence. When a check could not be run, say which and what
would make it runnable; the factor is then INCONCLUSIVE, not PASS.
