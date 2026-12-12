# How much "alpha" from an automated factor search survives an honest test?

An agentic alpha research harness: proposer agents write formulaic cross-sectional equity
factors, a critic gates them, a library keeps the survivors, and an append-only ledger
counts every trial so that selection bias can be measured and deflated.

All numbers below are copied from `results/real_seed0_results.json`,
`results/synthetic_seed0_results.json` and the matching `*_summary.txt` files. They come from
the code as it stands after the review fixes in section 7. Seed 0, 300 counted trials per
arm, 5 bps one-way cost, 20 extra permutation-null draws per panel.

---

## 1. Question

When a search, whether random, evolutionary or LLM-driven, reports an in-sample factor with
Sharpe 2 or a rank-IC t-stat of 4, how much of that survives on data the search never saw?
How much of it would a no-signal world have produced from the same number of trials? Do the
standard corrections (deflated Sharpe, probability of backtest overfitting,
Benjamini-Hochberg, Bonferroni) give the right answer when the search is adaptive?

## 2. Short answer

1. **On a synthetic panel with one planted signal**, every arm finds the signal and it
   survives the test window. Library test net Sharpe is 1.82 to 3.01, every 95% CI excludes
   zero, and every result beats all 20 null draws.
2. **In no-signal worlds the same searches produce plenty of in-sample "alpha"**:
   - The best-of-300 train gross Sharpe is 2.5 to 2.7 on the real-panel nulls and 1.3 to 1.7
     on the synthetic nulls (medians over 20 draws).
   - Adaptive search makes Benjamini-Hochberg "discoveries" on train in 16 to 17 of 20 null
     draws.
   - The critic + validation gate accepts noise factors in 14 to 18 of 20 null draws.
   - None of it holds up on test on average: null-draw test Sharpes are centred on 0.
3. **On real S&P 500 data, random search finds nothing beyond what noise produces.** Every
   permutation p is at least 0.095. The library's test net Sharpe is -1.98, and the 12
   textbook factors are not significant on test either.
4. **One real-data result passes the test window, and the in-sample statistics did not see
   it coming.** The adaptive search's selected family scores test net Sharpe 1.84 (95% CI
   0.24 to 3.58), combined test rank-IC t 3.15, and beats all 20 null draws (perm p 0.048,
   the smallest value 20 draws can give). The same family:
   - looked like noise in-sample: its best-of-N train Sharpe sits at the null median (perm p
     0.48) and its deflated Sharpe is 0.24 / 0.70;
   - failed on validation: library validation gross Sharpe -0.30;
   - is one signal: 5 formulas, 1.4 effective factors;
   - has a comparable precedent in noise: 1 of the 42 adaptive null runs reached a library
     test IC t above 3.15.

   **Treat it as suggestive, not established** (section 6).
5. **Nothing survives in-sample deflation, but the deflation tools are not calibrated for
   adaptive search.**
   - The empirical-variance DSR is 0.000 for the true planted signal in the adaptive arm:
     63 trials carry the real signal and inflate the cross-trial variance.
   - The zero-skill-variance DSR is too lenient under adaptive search (null-draw median
     0.65 to 0.69 instead of about 0.5).
   - CSCV PBO is biased towards "not overfit" for adaptive search (null median 0.26 to 0.35).
   - The only check valid for an adaptive search is to re-run that search on null worlds,
     which the harness does.

## 3. Design

### 3.1 The loop and the firewall

```
                 +--------------------------- TRAIN panel (first 50% of dates) ----------------------------+
                 |  rows 0..251: warm-up only            rows 252..end: every trial scored on these days   |
                 +-----------------------------------------------------------------------------------------+
                                          | train metrics only (Trial.train_view)
                                          v
  +------------------+   expressions  +---------+  gates 1-2b: parse, complexity<=25, scale-free,
  |    PROPOSERS     |--------------->|  CRITIC |  lookback<=252   (no data touched)
  | random grammar   |                |         |  dedupe: rank-identical train signal -> duplicate_signal (free)
  | evolutionary     |<--- ledger ----|         |  gates 3-5 (TRAIN): coverage>=0.5, rank-IC NW t>=2, |corr| with library<=0.7
  | classic seeds    |   train view   |         |  gate 6 (VALID, one counted look): rank-IC NW t>=1
  | LLM (Claude)     |                +----+----+
  +------------------+                     | every proposal, accepted or not
                                           v
                     +---------------------------------------+      +-----------------------------+
                     | LEDGER (append-only JSONL)            |      | LIBRARY                     |
                     | N, stages, train/valid metrics,       |<---->| accepted factors,           |
                     | eligible pool, V of trial Sharpes     |      | signal correlations, combos |
                     +-------------------+-------------------+      +--------------+--------------+
                                         |  selection frozen and logged          |
                                         v                                       v
                     +------------------------------------------------------------------------+
                     | final_evaluation(library, TEST, ledger): reads TEST once per ledger,   |
                     | writes test_touched; a second call raises RuntimeError                 |
                     +------------------------------------------------------------------------+
   VALID panel (next 25%): seen only by the critic's gate 6, never by proposers
   TEST  panel (last 25%): never passed to ResearchLoop; there is no parameter for it
```

- **Proposers only see train metrics.** `ResearchLoop` hands proposers `Trial.train_view()`
  copies. In those copies, validation metrics are removed, and the three outcomes that
  follow the train significance gate (accepted, failed validation, redundant with a validated
  library factor) are merged into one opaque stage, `passed_train`. The LLM prompt is built
  from the same view (`LLMProposer.ledger_summary`).
- **One scoring window.** The first 252 train rows are warm-up. Every trial's IC and P&L are
  measured on the same remaining train days, and formulas needing more than 252 rows of
  history are rejected before any backtest. Validation and test signals get the earlier rows
  as causal warm-up. Labels never cross a split boundary.
- **Every proposal is a ledger line**: unparsable, too complex, duplicate and rejected ones
  included.
  - N, the deflation trial count, counts every distinct proposal.
  - Re-proposals and formulas whose train signal ranks stocks exactly like an earlier
    trial's are logged as `duplicate` / `duplicate_signal`. They do not count and cost no
    budget.
  - Exact negations of an earlier signal do count. They are tagged `mirror_of`.
- **Backtest.** A signal known at the close of t is traded with a 1-day delay and earns the
  close-to-close return from t+1 to t+2. The book is dollar-neutral, top minus bottom
  quintile, equal weight, 5 bps per unit of one-way turnover. Names tied at a quintile edge
  share the remaining slots equally, so the book never depends on ticker column order.
  Rank IC t-stats are Newey-West.

### 3.2 Arms, worlds, null draws

| Arm | Proposer | Gate | What goes to test |
|---|---|---|---|
| random | `RandomGrammarProposer` | none | naive: top-5 eligible trials by train rank-IC t |
| evolutionary | `EvolutionaryProposer` (mutate/crossover of the best-by-train trials) | none | naive: top-5 by train rank-IC t |
| agentic | `EvolutionaryProposer` (+ `LLMProposer` when `ANTHROPIC_API_KEY` is set) | full critic + library | the critic's library |

- **Same budget and RNG streams.** Every arm spends the same 300 counted trials. The
  evolutionary and agentic arms draw the same random numbers and proposers never see
  validation, so they produce the identical trial sequence (verified: `paired arms ... True`).
  The only difference between them is the gate.
- **Two worlds**:
  - "data" is the panel as loaded;
  - "null" is the same panel with each date's close-to-close returns permuted across
    tickers. Volumes, bar shapes, the calendar and every date's cross-sectional return
    distribution are kept. Any link between what is known at t and later returns is
    destroyed, so every signal has exactly zero expected IC.
- **20 further null draws** per panel re-run the random and the adaptive search from
  scratch. A permutation p-value is `(1 + #{draws >= observed}) / 21`. It needs no
  assumption about independence or adaptivity of trials; with 20 draws its floor is 0.048.

### 3.3 Statistics (all in `aqr/stats.py`)

- **Basis and pool.** Every deflation statistic uses the gross basis and the eligible trials
  only. A trial is eligible if it was backtested, is not a duplicate, has signal coverage of
  at least 0.5, has at least half the scored window, and has a finite Sharpe and t-stat. The
  best in-sample trial is the eligible trial with the largest train gross Sharpe. Its gross
  return series goes into PSR and DSR, and V is the variance of the eligible trials' gross
  Sharpes.
- **PSR / DSR**: Bailey and Lopez de Prado (2014). DSR = PSR against SR0 = the expected
  best-of-N Sharpe of skill-less trials. Two variants are reported:
  - emp-V uses the cross-trial variance;
  - null-V uses 252 / scored days, the sampling variance of a zero-skill Sharpe.

  Both assume independent, non-adaptive trials.
- **PBO**:
  - CSCV (Bailey et al.) inside the train window. Interpretable only for the random arm,
    because an adaptive search has seen every "out-of-sample" block.
  - Hold-out PBO: pick on train, rank on validation blocks, which no proposer sees.
- **Multiple testing.** BH and Bonferroni are applied to the one-sided train rank-IC
  p-values of all 300 counted trials, then to library members on test.
- **Bootstrap.** Stationary block bootstrap 95% CI of the test net Sharpe (1000 resamples).
- **Effective N.** Eigenvalue participation ratio of the trial-return correlation matrix
  (sign-flipped copies count once).

## 4. Data and its biases

| | Real | Synthetic |
|---|---|---|
| Source | `raw.githubusercontent.com/plotly/datasets/master/all_stocks_5yr.csv` (Kaggle "S&P 500 stock data", C. Nugent); cached in `data/`, provenance in [data/PROVENANCE.md](data/PROVENANCE.md) | `make_synthetic_panel(200, 2500, seed=0, planted_ic=0.03)` |
| Size | 504 tickers x 1259 days, 2013-02-08 to 2018-02-07 | 200 x 2500 |
| Train / valid / test | 630 / 314 / 315 days; test = 2016-11-07 to 2018-02-07 | 1250 / 625 / 625 |
| Scored train days | 378 (after 252 warm-up) | 998 |
| Signal | unknown | planted `cs_zscore(log(div(ts_mean(volume,5), ts_mean(volume,60))))`, IC t 16.0 / 13.1 / 12.6, net Sharpe 4.92 / 4.58 / 4.47 (train / valid / test) |

Biases of the real file. None is repaired; all are documented in `aqr/data.py` and
`panel.meta`.

- **Survivorship.** The universe is the S&P 500 as of early 2018, back-filled to 2013. No
  delisted, acquired or index-deleted stock is present.
  - Not uniform across splits. Survival conditioning is strongest in 2013 (train) and weak
    by 2017 (test), so part of any train-to-test change on real data can be a data artefact.
  - Index additions work the other way. Names added in 2016-2017 are present throughout and
    usually rose before inclusion, so the test window still contains pre-inclusion rallies of
    stocks chosen for having had them.
  - Neither effect is measured: the file has no constituent history.
- **Split back-adjustment.** Price and volume levels before a split are divided or
  multiplied by a ratio nobody knew on the day. The DSL therefore admits only scale-free
  formulas (section 7, F1).
- **No dividends.** Returns are price returns. Long-short books tilted on dividend yield
  carry a yield-spread bias in every split.
- **Hindsight in the universe filter.** `min_obs=60` uses full-sample counts; it drops one
  ticker, APTV.
- **Unrepaired corporate actions.** Spin-offs and a few splits are unadjusted, for example
  EBAY 2015-07-20. All 13 moves above 35% are listed in `meta['suspect_returns']`.
- **Narrow sample.** Five years in one low-volatility bull regime; large caps only.
- **Simple costs.** A flat 5 bps. No borrow cost, no market impact, no capacity limit.

## 5. Results

Column guide:

- "gross SR" / "net SR" are annualised long-short Sharpe ratios before and after costs.
- "perm p" ranks the value against the same pipeline on 20 null draws.
- "emp-V" and "null-V" are the two DSR variants of section 3.3. "luck" is the best-of-N
  Sharpe each one predicts for skill-less trials.

### 5.1 Synthetic panel (one planted signal): the harness can find real alpha

**Best in-sample trial (eligible, by train gross Sharpe)**

| World | Arm | gross SR train -> valid -> test | net SR train -> test | PSR | DSR emp-V (luck) | DSR null-V (luck) | perm p train / test |
|---|---|---|---|---|---|---|---|
| data | random | 4.68 -> 3.93 -> 4.10 | 2.94 -> 2.28 | 1.000 | 1.000 (2.54) | 1.000 (1.46) | 0.048 / 0.048 |
| data | evolutionary = agentic | 4.73 -> 4.32 -> 3.98 | 3.15 -> 2.42 | 1.000 | **0.000** (6.74) | 1.000 (1.46) | 0.048 / 0.048 |
| null | random | 1.70 -> -0.62 -> -0.04 | -1.33 -> -2.83 | 1.000 | 0.494 (1.71) | 0.686 (1.46) | 0.095 / 0.619 |
| null | evolutionary = agentic | 1.50 -> 0.62 -> 1.30 | -1.20 -> -1.34 | 0.998 | 0.182 (1.96) | 0.534 (1.46) | 0.857 / 0.048 |

**Selected library on test (equal weight)**

| World | Arm | k (eff) | net SR train / valid / test | test net SR [95% CI] | test gross SR | test PSR | test IC t | BH-sig on test | perm p (gross) |
|---|---|---|---|---|---|---|---|---|---|
| data | random | 5 (3.0) | 3.03 / 2.64 / **1.82** | [0.69, 3.02] | 4.72 | 0.998 | 10.83 | 5 | 0.048 |
| data | evolutionary | 5 (1.4) | 2.73 / 2.90 / **1.97** | [0.84, 3.20] | 4.09 | 0.999 | 11.11 | 5 | 0.048 |
| data | agentic | 42 (12.6) | 3.64 / 3.31 / **3.01** | [1.95, 4.08] | 5.09 | 1.000 | 11.11 | 37 | 0.048 |
| null | random | 5 (4.3) | -1.98 / -5.10 / -4.07 | [-5.39, -2.86] | -0.12 | 0.000 | 1.23 | 0 | 0.571 |
| null | evolutionary | 5 (1.5) | -1.36 / -2.42 / -1.96 | [-2.96, -0.95] | 0.86 | 0.001 | 3.33 | **5** | 0.048 |
| null | agentic | 3 (1.7) | -2.10 / -2.30 / -2.10 | [-3.27, -1.10] | 0.77 | 0.000 | 2.47 | **2** | 0.048 |

**Planted-signal recovery**

| Arm | Recovered | First proxy (\|corr\| >= 0.5) at trial | Proxy trials | Library members: strong / partial / unrelated |
|---|---|---|---|---|
| random | yes | 61 | 8 | 4 / 1 / 0 |
| evolutionary | yes | 29 | 63 | 5 / 0 / 0 |
| agentic | yes | 29 | 63 | 8 / 30 / 4 |

The planted factor alone earns test net Sharpe 4.47. Every searched library earns less after
costs.

**Train diagnostics**

| World | Arm | PBO CSCV (P loss) | PBO hold-out (rank) | train-sig raw / BH / Bonf | dup / distinct / N_eff |
|---|---|---|---|---|---|
| data | random | 0.00 (0.00) | 0.00 (1.00) | 53 / 17 / 9 | 5 / 296 / 43.2 |
| data | evolutionary = agentic | 0.00* (0.00) | 0.00 (0.91) | 141 / 125 / 100 | 23 / 258 / 22.3 |
| null | random | 0.32 (0.32) | 0.60 (0.11) | 27 / 0 / 0 | 5 / 296 / 55.6 |
| null | evolutionary = agentic | 0.54* (0.19) | 0.30 (0.87) | 138 / 108 / 19 | 13 / 271 / 11.2 |

`*` marks CSCV on an adaptive search, which is not interpretable.

What the synthetic run shows:

- **The search works when there is something to find.** All three arms recover the planted
  signal. Every data-world library is profitable on test after costs, with CIs above zero.
- **The empirical-V deflated Sharpe rejects the true signal in the adaptive arm** (DSR 0.000).
  This happens on one consistent gross basis: 63 of the 300 trials carry the real signal, so
  the cross-trial variance of gross Sharpes is 5.41 instead of the zero-skill 0.25, and the
  predicted "luck" Sharpe (6.74) exceeds the planted signal's own train Sharpe (4.73).
  - The null-V variant gives 1.000.
  - The figure in the earlier draft (0.004) came from mixing a net return series with a
    gross-variance benchmark (finding F7). The like-for-like statistic tells the same story
    for the adaptive arm but not for the random arm (1.000).
- **The fully evaluated synthetic null world is a tail draw.** Its evolutionary top-5 (one
  clone family) shows test IC t 3.33 with all 5 members BH-significant on test, and the
  agentic critic let 3 noise factors through, 2 of them test-significant. Over the 20 other
  null draws:
  - the naive adaptive library's test IC t has mean -0.61, sd 1.08 and maximum 1.77;
  - its test gross Sharpe has median -0.40 and range [-1.45, 0.71].

  So this is a 1-in-21 event, not the norm. Net of costs the null libraries all lose money.

### 5.2 Real S&P 500 panel

**Best in-sample trial (eligible, by train gross Sharpe)**

| World | Arm | gross SR train -> valid -> test | net SR train -> test | PSR | DSR emp-V (luck) | DSR null-V (luck) | perm p train / test |
|---|---|---|---|---|---|---|---|
| data | random | 2.14 -> -1.59 -> 1.50 | 1.38 -> 0.73 | 0.996 | 0.498 (2.14) | 0.386 (2.37) | 0.857 / 0.095 |
| data | evolutionary = agentic | 2.79 -> 0.45 -> 0.87 | 2.12 -> 0.31 | 1.000 | 0.242 (3.35) | 0.702 (2.37) | 0.476 / 0.095 |
| null | random | 2.39 -> -0.53 -> -0.81 | -5.76 -> -8.94 | 0.997 | 0.493 (2.40) | 0.509 (2.37) | 0.571 / 0.905 |
| null | evolutionary = agentic | 2.68 -> -1.09 -> -0.12 | -2.01 -> -4.46 | 0.999 | 0.244 (3.25) | 0.647 (2.37) | 0.524 / 0.476 |

The naive PSR is 0.996 to 1.000 for the best trial in every row, including the null rows.
Neither DSR variant exceeds 0.95 anywhere. The test gross Sharpe CIs of the best trials are
[-0.29, 3.20] (random) and [-0.68, 2.51] (adaptive).

**Search objective (rank-IC t): best trial train -> valid -> test**

| World | Arm | best t | perm p (train) | top-decile mean IC train -> test | rank corr(train, test) of gross SR |
|---|---|---|---|---|---|
| data | random | 2.94 -> -0.16 -> -0.45 | 0.429 | 0.0092 -> 0.0055 | 0.10 |
| data | evolutionary = agentic | 4.64 -> 1.18 -> **4.27** | 0.095 | 0.0181 -> 0.0147 | 0.43 |
| null | random | 3.26 -> -1.54 -> -0.10 | 0.190 | 0.0051 -> -0.0006 | -0.04 |
| null | evolutionary = agentic | 4.15 -> -1.49 -> 0.65 | 0.381 | 0.0074 -> 0.0001 | -0.07 |

**Selected library on test (equal weight)**

| World | Arm | k (eff) | net SR train / valid / test | gross SR train / valid / test | test net SR [95% CI] | test PSR | test DSR null-V / emp-V | test IC t | BH-sig on test | perm p gross / net |
|---|---|---|---|---|---|---|---|---|---|---|
| data | random | 5 (5.0) | -1.04 / -2.88 / -1.98 | 2.81 / -0.22 / 1.88 | [-3.72, -0.16] | 0.013 | 0.216 / 0.305 | 2.50 | 0 | 0.095 / 0.095 |
| data | evolutionary | 5 (1.4) | 2.70 / -0.70 / **1.84** | 3.41 / -0.30 / 2.44 | **[0.24, 3.58]** | 0.978 | 0.430 / 0.088 | 3.15 | 5 | **0.048 / 0.048** |
| data | agentic | 2 (1.5) | 1.26 / -0.61 / **1.83** | 2.19 / -0.03 / 2.62 | **[0.47, 3.40]** | 0.978 | 0.507 / 0.125 | 3.87 | 2 | **0.048 / 0.048** |
| null | random | 5 (5.0) | -5.41 / -7.44 / -8.21 | 2.27 / -0.47 / -0.89 | [-10.17, -6.30] | 0.000 | 0.000 / 0.000 | -1.49 | 0 | 0.762 / 0.619 |
| null | evolutionary | 5 (1.7) | -2.92 / -5.30 / -4.55 | 1.98 / -1.19 / -0.09 | [-6.45, -2.89] | 0.000 | 0.001 / 0.000 | 0.20 | 0 | 0.333 / 0.476 |
| null | agentic | 0 | -- | -- | -- | -- | -- | -- | -- | -- |

Agentic critic on real data:

- **Data world.** 69 trials passed the train t-gate and 29 of those were rejected as
  redundant with the library. That left 40 validation looks: 38 failed and 2 were accepted.
- **Null world.** 64 validation looks, 0 accepted.

**Train diagnostics**

| World | Arm | PBO CSCV (P loss) | PBO hold-out (rank) | train-sig raw (eff) / BH / Bonf | perm p (raw count) | dup / distinct / N_eff |
|---|---|---|---|---|---|---|
| data | random | 0.45 (0.47) | 0.70 (0.09) | 11 (8.1) / 0 / 0 | 0.667 | 4 / 297 / 14.8 |
| data | evolutionary = agentic | 0.32* (0.17) | 0.40 (0.75) | 92 (5.5) / 52 / 10 | 0.381 | 18 / 276 / 13.2 |
| null | random | 0.31 (0.32) | 0.50 (0.29) | 15 (12.2) / 0 / 0 | 0.333 | 4 / 297 / 49.5 |
| null | evolutionary = agentic | 0.17* (0.15) | 0.80 (0.13) | 83 (8.2) / 44 / 9 | 0.429 | 34 / 249 / 21.1 |

**No search: the 12 textbook factors on real data.**

- 0 of 12 are significant on test, raw or after BH.
- The equal-weight composite has test net Sharpe -2.00 [-3.70, -0.28] and gross 0.28, with
  perm p 0.429 against the same composite on the 20 null draws.
- Only 12-1 momentum clears t = 2 on train (2.05). It is 0.12 on validation and 1.57 on test.

### 5.3 Null calibration: 20 more null draws per panel (median [min, max])

| Statistic | Real panel: random | Real panel: adaptive | Synthetic: random | Synthetic: adaptive |
|---|---|---|---|---|
| best-of-300 train gross SR | 2.49 [1.99, 2.92] | 2.68 [1.84, 3.80] | 1.33 [1.07, 1.75] | 1.71 [1.45, 2.12] |
| ... same trial on test | -0.09 [-1.36, 1.76] | -0.31 [-1.24, 1.68] | 0.09 [-0.51, 1.03] | -0.06 [-1.54, 0.67] |
| best train IC t-stat | 2.86 [2.00, 4.11] | 3.97 [2.93, 4.68] | 2.63 [2.19, 3.38] | 3.68 [2.78, 4.12] |
| train-significant raw | 12 [4, 29] | 78 [53, 144] | 10 [3, 17] | 66 [37, 104] |
| BH discoveries (draws with any) | 0 [0, 1] (2 of 20) | 40 [0, 125] (17 of 20) | 0 [0, 0] (0 of 20) | 27 [0, 88] (16 of 20) |
| Bonferroni discoveries (draws with any) | 0 [0, 1] (2 of 20) | 4 [0, 46] (13 of 20) | 0 [0, 0] (0 of 20) | 1 [0, 21] (12 of 20) |
| variance of gross trial Sharpes | 0.727 [0.491, 1.042] | 1.317 [0.452, 2.665] | 0.238 [0.194, 0.308] | 0.489 [0.292, 1.112] |
| effective N | 53 [47, 57] | 15 [6, 45] | 56 [54, 59] | 27 [13, 67] |
| PBO CSCV | 0.41 [0.21, 0.73] | 0.35 [0.11, 0.75] | 0.51 [0.18, 0.86] | 0.26 [0.07, 0.62] |
| P(OOS loss), CSCV | 0.39 [0.23, 0.71] | 0.28 [0.03, 0.72] | 0.51 [0.21, 0.77] | 0.20 [0.07, 0.55] |
| DSR emp-V of best trial (> 0.95) | 0.510 [0.248, 0.750] (0 of 20) | 0.200 [0.040, 0.774] (0 of 20) | 0.511 [0.249, 0.739] (0 of 20) | 0.270 [0.022, 0.524] (0 of 20) |
| DSR null-V of best trial (> 0.95) | 0.556 [0.324, 0.753] (0 of 20) | 0.648 [0.256, 0.959] (1 of 20) | 0.400 [0.221, 0.718] (0 of 20) | 0.690 [0.493, 0.906] (0 of 20) |
| naive top-5 on test, gross SR | 0.19 [-1.61, 1.92] | -0.21 [-1.04, 2.13] | -0.02 [-1.19, 1.23] | -0.40 [-1.45, 0.71] |
| naive top-5 on test, net SR | -6.84 [-14.48, -1.44] | -5.75 [-15.00, -0.87] | -2.95 [-4.20, -1.08] | -3.45 [-6.69, 0.49] |
| agentic library: factors accepted (non-empty) | -- | 2 [0, 8] (14 of 20) | -- | 2 [0, 7] (18 of 20) |
| agentic library on test, gross SR | -- | -0.02 [-1.52, 1.50] | -- | -0.14 [-1.36, 0.58] |
| textbook composite on test, gross SR | -0.09 [-1.21, 1.60] | -- | 0.16 [-0.65, 1.09] | -- |

Test-window IC t of the naive top-5 library:

| | Mean | sd | Max |
|---|---|---|---|
| Real-panel draws, random search | 0.11 | 0.97 | 2.70 |
| Real-panel draws, adaptive search | -0.06 | 0.84 | 1.40 |
| Synthetic draws, random search | -0.11 | 1.11 | 1.87 |
| Synthetic draws, adaptive search | -0.61 | 1.08 | 1.77 |

The test t-stat is calibrated (sd about 1). The selected library's test performance is an
honest single-look statistic.

### 5.4 Figures

Real panel:

![train vs test, real](results/real_seed0_train_vs_test.png)
![null vs real, real](results/real_seed0_null_vs_real.png)
![test P&L, real](results/real_seed0_test_pnl.png)

Synthetic panel:

![train vs test, synthetic](results/synthetic_seed0_train_vs_test.png)
![null vs real, synthetic](results/synthetic_seed0_null_vs_real.png)
![test P&L, synthetic](results/synthetic_seed0_test_pnl.png)

- **Train vs test scatter.** One dot per eligible trial: train gross Sharpe against test gross
  Sharpe; ringed dots are library members.
- **Null vs real histograms.** Train gross Sharpe of every trial in the data and null worlds,
  the zero-skill theory curve, the best-of-N lines, and a rug of the best-of-N from each of
  the 20 further null draws.
- **Test P&L.** Cumulative net test P&L of each arm's library and of the 12 textbook
  factors.

## 6. What the evidence does and does not support

**Supported**

- **Searching produces in-sample alpha from nothing.** With 300 trials, the best trial in a
  no-signal world has a train gross Sharpe of 2.5 to 2.7 on this real panel (378 scored days)
  and a naive PSR of 0.99 or more. On real data the best trials (2.14 random, 2.79 adaptive)
  sit inside that null distribution (perm p 0.86 and 0.48).
- **Adaptive search defeats in-sample multiple-testing corrections.** Evolutionary search
  breeds clones of a train-lucky parent, so:
  - BH makes train discoveries in 16 to 17 of 20 null draws and Bonferroni in 12 to 13 of 20;
  - the 92 raw-significant real-data trials amount to 5.5 independent bets;
  - BH on real data (52) is below the adaptive null median (40) plus its spread (perm p 0.38).

  Random search with the same budget stays calibrated: BH is non-zero in 0 to 2 of 20 draws.
- **The test window does its job on average.** In 80 null searches (2 panels x 2 sequences x
  20 draws), the best trial's and the naive library's test Sharpes are centred on zero.
  Library test IC t-stats have sd of about 1.
- **When a real signal exists (synthetic), the pipeline finds it and it survives test** with
  CIs above zero in every arm.
- **Costs dominate naive selection.** Selecting by train IC t ignores turnover:
  - the real random-arm library is +2.81 gross / -1.04 net on train and +1.88 / -1.98 on test;
  - null-world libraries lose 2 to 8 Sharpe points to costs.

**Not supported, or only weakly**

- **That the real-data adaptive family is alpha.** The evidence for it is the test window
  only: net 1.84 [0.24, 3.58], IC t 3.15, beating all 20 null draws. Against it:
  1. In-sample statistics did not single it out (best-of-N perm p 0.48; best IC t perm p
     0.095; DSR 0.24 / 0.70; raw and BH counts at the null median).
  2. It failed validation: library validation gross Sharpe -0.30, best formula validation
     IC t 1.18. It passed the agentic gate only because that gate is t >= 1.
  3. It is one clone family. The 5 naive picks are 1.4 effective factors, and the agentic
     library is one member of the same family plus its parent.
  4. One seed, one search path. The family descends from a formula the seed-2 evolutionary
     proposer generates early on any panel; the same parent appears in the synthetic run's
     agentic library.
  5. Pure noise matched it once. In 1 of 42 adaptive null runs (the fully evaluated
     synthetic null world), a naive library reached test IC t 3.33. That puts the real
     family's 3.15 at about the 98th percentile of the null runs (empirical p about 0.05).
  6. The project has read this test window more than once. The integrator's pipeline ran
     on it before the review fixes, and this pipeline is the second. With 2 pipeline looks
     (Bonferroni x 2) the perm p of 0.048 becomes about 0.1.
  7. Survivorship. The test window is where index-addition look-ahead is concentrated, and
     the effect is unmeasured.

  Post-hoc diagnostics, which did not feed back into anything:
  - The family's test P&L is spread out (the 10 best tickers give 24% of it) and is stable
    across the two halves of test (gross 2.57 and 2.96).
  - It is only weakly related to the textbook factors (|rank corr| at most 0.23, with low
    volatility and the MAX effect).
  - Its core is an 80-day second difference of (price z-score rank x worst daily return in
    120 days).
- **That the real-data "train-test rank correlation 0.43" in the adaptive arm is evidence.**
  The fully evaluated synthetic null world produced 0.53 with 28.5% of trials above t = 1.645
  on test, entirely from one clone family. With clones, the cloud has about 13 effective
  points, not 284.
- **That any single deflation statistic can certify an adaptive search.**
  - The emp-V DSR deflates a true signal to 0.000.
  - The null-V DSR has a null median of 0.65 to 0.69 for adaptive search (it should be about
    0.5) and crossed 0.95 in 1 of 40 null draws.
  - CSCV PBO reads 0.26 to 0.35 on pure noise for adaptive search.
  - Only re-running the search on permutation nulls, which is expensive, gave calibrated
    p-values here.

## 7. Review findings and fixes

Twelve reviewer findings, listed in the order received. Each fix has a regression test in
`tests/test_review_fixes.py` (one section per finding) or in the named test file.

| # | Severity | Finding | Resolution |
|---|---|---|---|
| F1 | major | **Split look-ahead.** The file is back-adjusted for splits, so price and volume levels on day t embed future split ratios, and 8 of 11 leaf draws were raw levels compared across stocks. | **Fixed.** `dsl.is_scale_free` types every expression: homogeneous of degree k in the per-ticker scale, additive in log scale, or neither. Only formulas that are invariant when one ticker's prices are multiplied by c and its volume divided by c are admitted. The critic has a `scale` gate before any backtest; `random_expr`, `mutate` and `crossover` only generate admissible formulas; the grammar text given to the LLM states the rule. `_rolling_std` removes floating-point residue so constant windows are exactly 0, independent of units. All 12 textbook factors and the planted signal are scale-free. Verified on disk: 0 of 3,600 backtested ledger trials are scale-dependent. Tests rescale one ticker's history, globally and with a mid-sample "split", and assert identical signals (`test_f1_*`). Real-data arms re-run. |
| F2 | major | **Cold-start train scoring.** Long-lookback formulas were scored on a handful of P&L days, and their Sharpes entered V and "best trial". | **Fixed.** The first 252 train rows are burn-in; every trial is scored on the same remaining rows; formulas with `dsl.lookback` > burn-in are rejected unscored (`lookback` gate). Verified: every eligible real-data trial has 376 P&L days (one has 371), every synthetic one 996. Tests: `test_f2_*`. |
| F3 | minor | **Tie-breaking by column order** turned mass-tie signals into a static "last tickers minus first" book. | **Fixed.** `_weights_arr` splits the remaining leg weight equally across a tie group straddling the quantile edge (rank `min`/`max`), so a tie group lying in both legs nets out. `gross_exposure` is reported. Tests: tie arithmetic and invariance of `evaluate_factor` to a column permutation (`test_f3_*`). |
| F4 | minor | **Latent validation leak to the LLM** through "rejected: valid" stages and reason texts carrying validation t-stats. | **Fixed.** `Trial.train_view()` drops validation metrics and merges accepted / valid / corr into `passed_train` with a generic reason. `ResearchLoop` gives every proposer only train views (`redact_validation=True`). `LLMProposer.ledger_summary` re-applies the view and strips validation thresholds from the quoted critic config. Tests assert the prompt has no validation number, no "valid" stage and no accepted marker (`test_f4_*`). |
| F5 | minor | **Survivorship and dividend biases act unevenly across splits.** | **Documented** in `aqr/data.py`, `data/PROVENANCE.md`, `panel.meta` and every summary header. I added that index-addition look-ahead does not fade towards the end of the file, which matters for the real-data test result (section 6). It cannot be measured or removed without point-in-time constituents and total returns. |
| F6 | info | No defect in DSL causality, alignment, costs, null shuffle, test isolation or annualisation. | No change. The invariants are still covered by the existing tests. |
| F7 | major | **Mixed-basis DSR.** A net return series was compared with a benchmark built from gross variance with mean 0, giving about 0 in every world. Headline 5 ("standard DSR rejects the planted signal, 0.004") was not supported as worded. | **Fixed.** One basis everywhere: pick by gross Sharpe, gross returns into PSR/DSR, V = variance of the eligible trials' gross Sharpes (`final_evaluation(basis="gross")`, `deflated_sharpe(..., mean_trial_sharpes=)` for a net basis). The null-draw distribution of the same DSR is printed beside it. **Headline reworded**: on a like-for-like basis the emp-V DSR of the planted signal is 1.000 in the random arm and 0.000 in the adaptive arm, because 63 true-signal trials inflate V to 5.41. The mixed-basis 0.004 was an artefact. "Standard" and "literal" are dropped. Tests: `test_f7_*`. |
| F8 | major | **V and "best in-sample trial" taken over ineligible trials.** One 7-day trial (Sharpe 8.99) set V and the verdict string for a whole arm. | **Fixed.** `TrialLedger.is_eligible` is the single rule (coverage >= critic's, at least half the scored window, finite metrics). `sharpe_variance`, `sharpe_mean`, `best_trial`, `final_evaluation` and the naive selection all use it; the rule is written into the ledger's `loop_start` event. With F2 the degenerate trial cannot occur. The real-null random arm now has V = 0.689 (theory 0.670) and DSR 0.493. Tests: `test_f2_f8_*`. |
| F9 | major | **CSCV PBO biased towards "not overfit" for adaptive arms.** | **Fixed.** CSCV is marked `*` / `interpretable: false` for adaptive arms. New `stats.pbo_holdout` picks on train and ranks on validation blocks the search never saw. The null-draw distribution of CSCV PBO is reported (adaptive median 0.26 to 0.35 on noise, random 0.41 to 0.51). Tests: hold-out PBO is centred on noise under adaptive search and low for a real edge (`test_f9_*`). |
| F10 | minor | **Every null number came from one permutation draw**, and that draw was atypical. | **Fixed.** `--null-draws 20` (Makefile default) re-runs the random and adaptive searches on 20 further null worlds, reports median [min, max] and permutation p-values, and quotes counts as "non-zero in X of 20". The fully evaluated null worlds are again tail draws on several statistics (section 5.1); the report uses the distributions. Tests: `test_null_calibration_*`, `test_summarise_null_draws_*`, `test_null_draws_are_reproducible_*` in `tests/test_experiment.py`. |
| F11 | minor | **Rank-equivalent rewrites consumed about a quarter of the adaptive budget**, and the average-correlation effective N (299.5) hid it. | **Fixed.** Before a backtest, the train signal's cross-sectional rank fingerprint on 32 dates is compared with all earlier trials. Rank-identical signals are logged as `duplicate_signal`, are free and are not counted; exact negations are counted and tagged `mirror_of`. Effective N is now the eigenvalue participation ratio (mirrors count once). Real evolutionary arm: 18 duplicates logged, 276 distinct up to sign, N_eff 13.2. Tests: `test_f11_*`. |
| F12 | minor | **Zero-skill-V DSR offered as "the variant that works"**, but it is valid only for non-adaptive trials. | **Fixed.** The code comment is corrected, every DSR column states its basis, and the docstrings of `deflated_sharpe` and `final_evaluation` carry the adaptive-search caveat. The permutation p-value is now the primary calibration. The data confirms the caveat: null-V DSR null median 0.65 to 0.69 for adaptive search, above 0.95 in 1 of 40 draws. |

What changed in the numbers (real panel, integrator run before the fixes, then this run):

- **Best-trial statistics.** The search space changed with F1/F2/F11, so the trial
  sequences are new:
  - random arm: best train net Sharpe 1.51 before, gross 2.14 / net 1.38 now;
  - evolutionary arm: 1.04 before, 2.79 / 2.12 now.
- **Real-null random DSR (empirical V)**: 0.020 before (driven by one 7-day trial), 0.493 now.
- **Agentic arm on real data**: accepted 0 of 300 before; now 2, both from the family above.
- **Verdict strings and summary table**: they used two different "best trials" before; now
  there is one.

The headline "nothing survives on real data" no longer holds unconditionally. It holds for
random search and the textbook factors. It does not hold for the adaptive family, which
passes the test window at about the 5% level (section 6).

Reproducibility check (this pass): with the final code I replayed the real-data random and
agentic search loops (train and validation only). Their ledgers are identical to the ones in
`results/ledgers/`: 304 and 318 rows, the same trial sequence and stages, and a maximum
train-metric difference of 0.0. `make smoke` also runs end to end in 9 s. The only code
change after the experiment ran is the `aqr/data.py` docstring (F5).

## 8. Limitations

- **Survivorship and universe.** Survivorship is look-ahead in the universe itself: early
  2018 S&P 500 members, back-filled. It inflates real-data results, unevenly across splits.
  Large caps only; one country; one asset class.
- **Short history, one regime.** About 5 years, one bull regime, 315 test days. A 315-day
  test cannot separate Sharpe 0 from Sharpe 1: best-trial CIs are about 3 Sharpe points
  wide.
- **Costs.** A flat 5 bps per unit of one-way turnover. No borrow costs or short
  constraints, no impact or capacity limit, no financing. Net results are optimistic for
  high-turnover books and rough for everything else.
- **Daily close-to-close data only.** No intraday execution, no corporate-action-aware
  total returns (no dividends), and spin-offs are unrepaired.
- **Missing fundamentals.** No market cap, sector or fundamental data, so no neutralisation
  and no check that a "new" factor is not a size, sector or value bet in disguise.
- **One seed.** One search path per arm. The null calibration uses 20 draws, so the smallest
  attainable perm p is 0.048, and the agentic library's perm p rests on 14 to 18 non-empty
  null libraries.
- **No LLM run.** There is no `ANTHROPIC_API_KEY` in this environment, so the "agentic" arm
  is the evolutionary proposer + critic + library. With an LLM the agentic arm would no
  longer share the evolutionary trial sequence, and the null draws would also need the LLM
  to calibrate it.
- **Effective-N and deduplication are approximate.**
  - Rank fingerprints use 32 dates with a tolerance of 1e-4, so near-duplicates
    (correlation 0.99) still count as distinct trials.
  - The participation ratio is one of several reasonable effective-N definitions.
- **The proposer ignores critic feedback.** The evolutionary proposer breeds on train
  fitness only. That is deliberate (it keeps validation out of the search), but it spends
  budget on families that fail validation.

## 9. Next steps

### 9.1 Plugging in the LLMProposer

```bash
pip install anthropic
export ANTHROPIC_API_KEY=...            # the agentic arm picks it up automatically (--llm auto)
python3 experiments/run_experiment.py --source real --budget 300 --seed 0 --null-draws 20 --out results_llm
```

Or from Python:

```python
from aqr.agents import LLMProposer, EvolutionaryProposer, Critic, ResearchLoop, TrialLedger
llm = LLMProposer(model="claude-opus-5-5", effort="medium", critic_config=Critic().config())
loop = ResearchLoop(train, valid, [llm, EvolutionaryProposer(seed=2)], critic=Critic(),
                    budget=300, ledger=TrialLedger("ledger_llm.jsonl", mode="fresh"))
```

- **What the LLM sees.** The prompt (`LLMProposer.user_prompt`) contains:
  - the DSL grammar with the scale-free and lookback rules;
  - train-only ledger statistics: counts, rejections by train gate, the top and bottom
    trials by train t, recent train-gate rejections.

  It never sees tickers, dates, validation numbers or test data.
- **No key, no failure.** Without a key or the SDK, `propose` returns `[]` and the loop
  carries on.
- **Every LLM proposal is a ledger trial** and counts towards N.
- **Calibrate the agentic arm's perm p.** Run the null draws with the LLM switched on as
  well. `run_null_draw` currently forces `use_llm=False`, so this needs a flag and roughly
  21 x 15 API calls per panel.

### 9.2 Testing LLM look-ahead and memorisation

The real file ends in February 2018, years before any current model's training cutoff. A
model may "know" which factor styles worked in 2016-2018, or even which stocks did well.
Tests, cheapest first:

1. **Null-world parity.** Run the LLM arm on the permutation null worlds. The LLM cannot
   know anything about a shuffled world, so if its real-data test performance is in line
   with its null-world performance, there is no memorisation advantage. A gap that random
   and evolutionary search do not show points to prior knowledge.
2. **Disguised panels.** Re-run on the real panel with dates shifted and tickers relabelled.
   The prompt has neither today, but the grammar names fields like `close` and `volume`.
   Also try a version with fields renamed to neutral tokens.
3. **Post-cutoff data.** Evaluate the frozen LLM-proposed library on data after the model's
   training cutoff. This is the only clean test of whether the knowledge generalises.
4. **Prior-only proposals.** Ask the model for factors with no ledger at all (prior only),
   freeze them, and score them on the same windows. If these do as well as ledger-informed
   proposals, the loop adds little beyond recall.
5. **Literature match.** Measure how often LLM proposals rank-match textbook factors
   (`CLASSIC_FACTORS`) or published alpha libraries. See
   [research/papers/deep-reads/llm-lookahead-bias.md](research/papers/deep-reads/llm-lookahead-bias.md).

### 9.3 Other improvements

- Point-in-time constituents and total-return data (CRSP-like), or a non-US dataset with
  delistings. Sector and size neutralisation.
- More seeds per arm, and more null draws (100 or more) so permutation p-values can go below
  0.01.
- A second held-out window for anything that passes test, such as the adaptive real-data
  family. The project's real test window has now been read by two pipelines.
- Calibrate the critic's validation threshold (t >= 1) on null draws: it currently lets noise
  through in 14 to 18 of 20 null worlds.
- Let the evolutionary proposer see a train-only redundancy signal, to stop it re-breeding one
  family.

## 10. Reproduce

```bash
make test            # 280 tests
make smoke           # 9 s end-to-end check on a small synthetic panel
make real            # about 33 min on a shared 4-vCPU VM (2007 s measured; mostly the 40 null-draw searches)
make synthetic       # about 16 min (932 s measured)
make replot          # redraw the figures from results/*.json
```

Runs are deterministic given the seed and do not depend on `--jobs`. Each re-run rotates the
old ledgers to `results/ledgers/*.bak`; nothing is deleted.

Related material: [research/papers/](research/papers/) (literature synthesis and deep reads,
including [deflated Sharpe and PBO](research/papers/deep-reads/deflated-sharpe-and-pbo.md))
and [research/startups/](research/startups/) (landscape and thesis).
