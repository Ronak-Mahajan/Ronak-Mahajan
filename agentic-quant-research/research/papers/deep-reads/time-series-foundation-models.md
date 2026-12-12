# Do time-series foundation models (TSFMs) forecast asset returns?

Deep-read note, 2026-12-12. **Access caveat:** arxiv.org was unreachable, so every paper below is **abstract only** (existence confirmed via SciSpace, Scite or web search). Numbers are as reported by the authors; anything not in an abstract is marked unverified. Sample periods are absent from the abstracts unless stated.

## Citations and links (verified)

1. Shi, Fu, Chen, Zhao, Li and two co-authors (five of seven names confirmed). *Kronos: A Foundation Model for the Language of Financial Markets.* [arXiv:2508.02739](https://arxiv.org/abs/2508.02739), Aug 2025; also listed in [Proc. AAAI 40(30), 2026](https://ojs.aaai.org/index.php/AAAI/article/view/39730). Abstract only.
2. Rahimikia, Ni, Wang. *Re(Visiting) Time Series Foundation Models in Finance.* [arXiv:2511.18578](https://arxiv.org/abs/2511.18578), Nov 2025. Abstract only.
3. Noguer i Alonso, Pereira Franklin. *Pretrained Time-Series Foundation Models for Financial Return Forecasting.* [arXiv:2606.27100](https://arxiv.org/abs/2606.27100), Jun 2026. Abstract only.
4. Konat, Sarwas. *Time Series Foundation Models for Financial Forecasting: A Multi-Paradigm Benchmark on Fixed Income and FX Instruments.* [doi:10.1109/paee71887.2026.11660673](https://doi.org/10.1109/paee71887.2026.11660673), 2026. Abstract only.
5. Brini. *Forecasting Realized Volatility with Time Series Foundation Models: A Comparison with Econometric Benchmarks.* [arXiv:2607.05291](https://arxiv.org/abs/2607.05291), Jul 2026. Abstract only.
6. Goel, Pasricha, Magris, Kanniainen. *Foundation Time-Series AI Model for Realized Volatility Forecasting.* [arXiv:2505.11163](https://arxiv.org/abs/2505.11163), May 2025. Abstract only.

## What each did

- **Kronos:** tokenises candlestick (OHLCV) bars and pre-trains autoregressively on 12+ billion bars from 45 exchanges; evaluated zero-shot.
- **Rahimikia et al.:** daily excess returns across global markets; off-the-shelf TSFMs (zero-shot, fine-tuned) versus TSFMs pre-trained from scratch on financial data, against linear, tree-ensemble and neural benchmarks.
- **Noguer i Alonso & Pereira Franklin:** TimeGPT, TimesFM-2.5, Moirai-2.0, Chronos, Chronos-2 versus train-from-scratch neural nets and a random walk on five US stocks.
- **Konat & Sarwas:** Chronos, TimesFM, Lag-Llama, Time-LLM on 19 fixed-income and FX instruments.
- **Brini:** nine zero-shot TSFMs versus eight econometric models (HAR family) on 50 assets, three horizons.
- **Goel et al.:** TimesFM, zero-shot and incrementally fine-tuned, versus econometric volatility models.

## Reported results

**Returns, statistical accuracy**
- Kronos: RankIC +93% versus the leading TSFM, +87% versus the best non-pre-trained baseline. Test markets and RankIC level: unverified.
- Rahimikia: off-the-shelf TSFMs perform poorly and trail CatBoost/LightGBM; finance-pre-trained models improve. A search snippet gives 2001-2023 (unconfirmed).
- Noguer i Alonso: TSFMs win 8 of 10 tasks, but a Diebold-Mariano test against the random walk rejects in only two cases.
- Konat & Sarwas: zero-shot TSFMs do not beat a random walk.

**Returns, profit after costs:** nothing verified. Kronos's abstract gives no after-cost figure; its repository describes a top-K A-share backtest labelled a demonstration. A later Rahimikia abstract reportedly says "gross" portfolio performance (unconfirmed). The other two abstracts mention no trading.

**Volatility, statistical accuracy**
- Kronos: 9% lower MAE; baselines unverified.
- Brini (equities, FX, futures): pooled losses favour TSFMs, driven by outlier assets. Per asset against Log-HAR, only Tiny Time Mixers wins at every horizon, narrowly. After Mincer-Zarnowitz recalibration the short-horizon edge is mostly scaling; real gain only at the monthly horizon.
- Goel: zero-shot is "a reasonable baseline"; fine-tuned variants statistically beat econometric models.

**Volatility, profit after costs:** none reported.

## What the evidence does and does not support

- **Supports:** generic zero-shot TSFMs are not return forecasters (three abstracts agree); on volatility they match HAR without dominating.
- **Does not support:** any after-cost alpha claim, Kronos included.
- **Pre-training overlap:** no abstract says how pre-training data was kept apart from test windows; Kronos pre-trains on market data itself, so check leakage first.
- **Baselines:** evaluations that include a random walk find little. Whether Kronos faces a last-value forecast, an autoregression or short-term reversal is unverified; its RankIC may be repackaged reversal.
- **Sample length:** five stocks; 19 instruments; percentage gains on an unstated base; no count of checkpoints, context lengths and horizons tried.

## One falsifiable experiment for the aqr harness

**Hypothesis:** a frozen Kronos checkpoint's zero-shot 5-day return forecast, ranked cross-sectionally, has after-cost test performance beyond known price factors.

- Generate forecasts walk-forward (context ends at t), cache with the checkpoint hash, expose as a precomputed `aqr/dsl.py` field.
- Firewall: `split_panel` with test strictly after the checkpoint's public release date; if the panel ends earlier, record "not runnable".
- Every configuration (model size, context length, horizon, sampling settings) enters `TrialLedger` before evaluation; select on validation; touch test once.
- Baselines logged as trials: last-value, per-asset AR(1), 5-day reversal, zero-shot Chronos.
- **Falsified if any holds:** `deflated_sharpe` below 0.95 over all ledger trials; `pbo_cscv` above 0.5; after-cost Sharpe (standard and doubled cost) not above reversal; rank-IC t-statistic below 2 after orthogonalising to reversal, momentum and volatility.

## Open questions

- What is Kronos's pre-training cutoff, and does its test universe overlap the corpus?
- Does finance-native pre-training (Rahimikia) survive costs?
- How should the ledger count trials the model's authors already spent?
- Is volatility forecasting for position sizing the more defensible use?
- Unread: arXiv:2611.12141, a preregistered index-futures evaluation (search listing only).
