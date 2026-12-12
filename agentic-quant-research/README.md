# agentic-quant-research

An auditable research loop for formulaic equity factors. Proposer agents write
cross-sectional factor formulas, a critic gates them, a library keeps the
survivors, and a ledger counts **every** trial, so that the selection bias of the
search can be measured instead of assumed away.

The question it answers: **how much of the "alpha" an automated or agentic search
reports is still there on data the search never saw, once the number of trials is
taken into account?**

## Headline finding

300 trials per arm; every number is from `results/*_seed0_*`.

1. **The search finds real alpha when it exists.** On a synthetic panel with one planted
   signal, all three arms recover it. Library test net Sharpe is 1.8 to 3.0 with CIs above
   zero, beating all 20 null draws.
2. **Noise looks like alpha in-sample.** In return-shuffled null worlds:
   - the best of 300 trials has a train gross Sharpe of about 2.5 (naive PSR 0.99 or more);
   - adaptive search gets Benjamini-Hochberg "discoveries" in 17 of 20 null draws;
   - none of it holds up on test.
3. **On real S&P 500 data (2013-2018), random search and the 12 textbook factors find nothing
   noise would not.** Random-arm library test net Sharpe -1.98; 0 of 12 textbook factors
   significant on test.
4. **One adaptive-search family passes the test window** (net Sharpe 1.84, 95% CI 0.24 to
   3.58, beats all 20 null draws). It looked like noise in-sample and failed validation, and
   it is one signal from one seed, so it is suggestive, not established.
5. **Nothing survives in-sample deflation, and under adaptive search the textbook corrections
   are miscalibrated** (DSR, CSCV PBO, BH/Bonferroni). Only re-running the same search on
   permutation nulls gave calibrated answers.

Full write-up with every table, the plots, the review findings and the limits of
the evidence: **[REPORT.md](REPORT.md)**.

## Quickstart

```bash
pip install -r requirements.txt          # numpy, pandas, pytest
pip install matplotlib                   # optional: figures
pip install anthropic                    # optional: LLMProposer (needs ANTHROPIC_API_KEY)

make test                                # full test suite
make smoke                               # short end-to-end run on a small synthetic panel
make real                                # 3 arms + null control + 20 null draws on the S&P 500 file
make synthetic                           # same on a synthetic panel with one planted signal
make replot                              # redraw the figures from the saved results
```

`make real` is `python3 experiments/run_experiment.py --source real --budget 300 --seed 0 --null-draws 20 --out results`.
The real file (29 MB, see [data/PROVENANCE.md](data/PROVENANCE.md)) is downloaded on first
use; if it cannot be fetched, `--source auto` falls back to synthetic data and says so in
every output. Measured wall time on a shared 4-core VM at the default settings:
about 33 minutes for `make real` (2007 s) and 16 minutes for `make synthetic` (932 s), with 4
worker processes. Most of that time is the 40 null-draw searches per panel; `NULLS=0` skips
them. `make smoke` takes about 9 s.

Minimal use from Python:

```python
from aqr import data, dsl, backtest
from aqr.agents import (ResearchLoop, Critic, TrialLedger, RandomGrammarProposer,
                        EvolutionaryProposer, LLMProposer, final_evaluation)

panel = data.load_panel("auto")
train, valid, test = data.split_panel(panel, 0.5, 0.75)

ledger = TrialLedger("ledger.jsonl", mode="fresh")
loop = ResearchLoop(train, valid,
                    [LLMProposer(), EvolutionaryProposer(seed=2), RandomGrammarProposer(seed=1)],
                    critic=Critic(), budget=300, ledger=ledger)
result = loop.run()                       # never sees `test`

report = final_evaluation(result.library, test, ledger, panel_train=train,
                          panel_valid=valid, loop_result=result)   # second call raises
print(report["verdict"])
```

`LLMProposer()` is a no-op without `ANTHROPIC_API_KEY` or the `anthropic` package, so the
snippet runs either way.

## Layout

```
aqr/
  data.py            load_panel / make_synthetic_panel / split_panel; provenance and biases in .meta
  dsl.py             factor grammar: parse, evaluate, to_str, complexity, random_expr, mutate, crossover;
                     static checks: lookback(), is_scale_free(), admissible()
  backtest.py        evaluate_factor: rank IC, Newey-West t-stat, quantile long-short, costs, turnover
  stats.py           Sharpe, PSR, expected max Sharpe, deflated Sharpe, PBO (CSCV and hold-out),
                     Newey-West, Benjamini-Hochberg, Bonferroni, block bootstrap, effective N
  agents/
    base.py          Trial record (and the train-only view proposers get), Proposer protocol
    proposers.py     ClassicFactor / RandomGrammar / Evolutionary / LLM proposers
    critic.py        gates: parse, complexity, scale-free, lookback, coverage, train t-stat,
                     correlation with the library, validation t-stat
    library.py       accepted factors, signal correlation, combination
    ledger.py        append-only JSONL of every trial; trial count, eligible pool, Sharpe dispersion
    orchestrator.py  ResearchLoop (train + validation only) and final_evaluation (test, once)
experiments/
  run_experiment.py  3 arms x (data, null) + K null draws; writes results/*.json, *.txt, *.png
tests/               unit, contract and integration tests; test_review_fixes.py has one regression
                     test per review finding
results/             outputs of the committed runs (JSON, text summary, figures, ledgers)
research/papers/     literature review of agentic quant research
research/startups/   landscape of companies and products
data/                market data cache and PROVENANCE.md
```

## Rules the harness enforces

* **Three windows, one firewall.** Proposers see train metrics only. The critic also reads
  validation, but proposers are handed a train-only view of the ledger, so no validation
  outcome reaches them. `ResearchLoop` has no test argument; `final_evaluation` reads test
  once per ledger and raises on a second call.
* **Every proposal is a line in the ledger**, including unparsable, rejected and duplicate
  ones. The trial count N used for deflation is read from that file.
* **One scoring window.** The first 252 train rows are warm-up; every formula is scored on
  the same remaining train days, and formulas that need more history are rejected unscored.
* **No split look-ahead.** Only scale-free formulas are admitted (ratios, returns,
  time-series ranks, dollar volume), because price and volume levels in back-adjusted data
  embed future split factors.
* **Deflation on one basis.** Best trial, its returns and the dispersion of trial Sharpes are
  all gross and all over the same eligible trials; the result is cross-checked against the
  same search re-run on permutation-null copies of the panel.

## Related material in this repository

* [REPORT.md](REPORT.md): design, data and its biases, results, review findings and fixes,
  limitations, next steps.
* [research/papers/](research/papers/): [synthesis](research/papers/synthesis.md),
  [paper list](research/papers/papers.md) and deep reads, including
  [deflated Sharpe and PBO](research/papers/deep-reads/deflated-sharpe-and-pbo.md) and
  [look-ahead bias in language models](research/papers/deep-reads/llm-lookahead-bias.md).
* [research/startups/](research/startups/): [landscape](research/startups/landscape.md) and
  [thesis](research/startups/thesis.md).

Nothing here is investment advice. The real-data results are on a survivorship-biased,
five-year, large-cap sample with a flat cost model; see the limitations section of the
report before quoting any number.
