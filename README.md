<!--
  Profile README. Each project: name and what it is; then each measured result in bold,
  followed by the window it was measured in (dataset, date, hardware, sample size); then the
  owner's one-line reading in italics. The full statement of every measurement is in the
  <details> under it. The three cards in assets/ repeat figures from the text: when a figure
  changes, change it in the text, the card (light and dark) and the card's alt text.
-->

<p>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/wordmark-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="assets/wordmark-light.svg">
    <img src="assets/wordmark-light.svg" width="275" alt="Ronak Mahajan">
  </picture>
</p>

**CS + Math at Vanderbilt, class of 2029. I build quant and ML systems.**<br>
[LinkedIn](https://linkedin.com/in/ronak-mahajan)&nbsp;· [neural-options-lab live&nbsp;demo](https://neural-options-lab.onrender.com)

<p align="center">
  <a href="https://github.com/Ronak-Mahajan/hft-lob"><picture><source media="(prefers-color-scheme: dark)" srcset="assets/card-hft-lob-dark.svg"><img src="assets/card-hft-lob-light.svg" width="264" alt="hft-lob, NASDAQ 2019-01-30: 363M order messages, zero mismatches against a naive reference model, and every book compared in full at all 76 checkpoints of NASDAQ's full historical sample day."></picture></a>
  <a href="https://github.com/Ronak-Mahajan/raft-exchange"><picture><source media="(prefers-color-scheme: dark)" srcset="assets/card-raft-exchange-dark.svg"><img src="assets/card-raft-exchange-light.svg" width="264" alt="raft-exchange: 24 of 24 hand-written defects killed by a named assertion in the mutation gate. The cluster runs in simulation; the networked build is not there yet."></picture></a>
  <a href="https://github.com/Ronak-Mahajan/neural-options-lab"><picture><source media="(prefers-color-scheme: dark)" srcset="assets/card-neural-options-lab-dark.svg"><img src="assets/card-neural-options-lab-light.svg" width="264" alt="neural-options-lab: 1.3 bp ensemble price RMSE for arithmetic Asian options, against 200,000-path Monte Carlo references on 600 held-out points."></picture></a>
</p>

###### SYSTEMS

**[hft-lob](https://github.com/Ronak-Mahajan/hft-lob)**&nbsp;· C++20 limit order book for NASDAQ ITCH 5.0<br>
**368M messages into 8,695 books** on NASDAQ's full historical sample day for 2019-01-30, with no order dropped and no price rounded.<br>
**Zero mismatches against a naive reference model,** both in what each of the 363M order messages touched and in every book compared in full at all 76 checkpoints of the day.<br>
**10.4M messages/second** on one P-core of a Core Ultra 7 265H laptop, median of five runs.<br>
*Two recorded days on one laptop, with the console output for every figure in the repository.*

<details>
<summary>Within 4% of a look-ahead bound; p50 178&nbsp;ns and p99 1.02&nbsp;µs per message; a second NASDAQ day</summary>

- **Input.** Run on NASDAQ's full historical sample day for 2019-01-30: 368M messages into 8,695 books, with no order dropped and no price rounded.
- **Reference check.** A naive reference model run alongside it found zero mismatches, both in what each of the 363M order messages touched and in every book compared in full at all 76 checkpoints of the day, and the file's closing crosses equal Nasdaq's official closes for all 10 symbols checked.
- **Causal ladders.** Each book places and re-centers its own price ladder using only the messages it has already applied, as a live feed handler would.
- **Throughput.** On one P-core of a Core Ultra 7 265H laptop it applies the day at 10.4M messages/second (median of five runs), within 4% of ladders placed from a pre-scan of the same file (10.7M in the same batch, a look-ahead upper bound).
- **Latency.** Timing every message individually gives p50 178&nbsp;ns and p99 1.02&nbsp;µs.
- **Second day.** A second NASDAQ day (2019-12-30), with the policy unchanged, also shows zero mismatches and runs at 9.5M against 10.2M.
- **Evidence.** Two recorded days on one laptop, with the console output for every figure in the repository.

</details>

**[raft-exchange](https://github.com/Ronak-Mahajan/raft-exchange)**&nbsp;· Raft consensus core replicating a price-time-priority matching engine<br>
**All 24 hand-written defects killed by a named assertion** in the mutation gate. Written from the paper, the core is verified by deterministic simulation before any networking exists; C++20, CI on three toolchains.<br>
*The cluster runs in simulation; the networked build is not there yet.*

###### QUANT RESEARCH

**[neural-options-lab](https://github.com/Ronak-Mahajan/neural-options-lab)**&nbsp;· Deep-learning pricer for arithmetic Asian options&nbsp;· [live&nbsp;demo](https://neural-options-lab.onrender.com)<br>
**1.3&nbsp;bp ensemble price RMSE** against 200,000-path Monte Carlo references on 600 held-out points.<br>
**A regionally validated neural pricing map calibrates a live 618-quote SPY capture in about 3&nbsp;s on a CPU,** within 0.046 vol points of the 68&nbsp;s GPU Monte Carlo fit.

<details>
<summary>Rough-volatility 0DTE model with a live SPY calibration; Deribit BTC surface with static-arbitrage checks</summary>

- **Pricer.** Deep-learning pricer for arithmetic Asian options: 1.3&nbsp;bp ensemble price RMSE against 200,000-path Monte Carlo references on 600 held-out points.
- **Rough volatility.** It also carries a rough-volatility 0DTE model whose served checkpoint holds a live SPY calibration adopted 2026-08-20.
- **BTC surface.** Deribit BTC surface ingestion with static-arbitrage checks.
- **Calibration.** A regionally validated neural pricing map that calibrates a live 618-quote SPY capture in about 3&nbsp;s on a CPU, within 0.046 vol points of the 68&nbsp;s GPU Monte Carlo fit.

</details>

**[crypto-microstructure](https://github.com/Ronak-Mahajan/crypto-microstructure)**&nbsp;· L2 book and trade recorder plus an order-flow-imbalance (OFI) harness<br>
**Multi-level OFI predicts the next second at OOS R² 0.0081** (block-bootstrap CI [0.0046, 0.0117]): one free Tardis day (Coinbase BTC-USD, 2026-09-01), four purged walk-forward folds, 69,090 out-of-sample bars.<br>
**It does not pay through the spread:** the top decile of |prediction| earns at most 0.26&nbsp;bps against a cheapest taking cost near 7&nbsp;bps.<br>
*One day, one venue, one pair, and a measured negative.*

<details>
<summary>43.7M messages, 86,379 one-second bars; indistinguishable from zero by 30&nbsp;s</summary>

- **Recorder.** A self-recorded L2 book and trade recorder for Coinbase and Hyperliquid, plus an order-flow-imbalance harness.
- **Data.** Measured on one free Tardis day (Coinbase BTC-USD, 2026-09-01, 43.7M messages, 86,379 one-second bars).
- **Signal.** Across four purged walk-forward folds and 69,090 out-of-sample bars, multi-level OFI predicts the next second at OOS R² 0.0081 (block-bootstrap CI [0.0046, 0.0117]) and is indistinguishable from zero by 30&nbsp;s.
- **Cost test.** The top decile of |prediction| earns at most 0.26&nbsp;bps against a cheapest taking cost near 7&nbsp;bps, so it does not pay through the spread.

</details>

**[hft-market-maker](https://github.com/Ronak-Mahajan/hft-market-maker)**&nbsp;· 500-seed paired study of Avellaneda-Stoikov market making on a synthetic mid<br>
**Inventory risk falls 17% and max drawdown 14%, at the cost of 36% fewer fills,** against the fixed-spread benchmark; the P&L difference is not significant.<br>
*The model buys risk reduction with volume, not edge.*

<details>
<summary>Four-arm decomposition: 12.1 of the 17 points from quoting wider, 4.9 from the inventory skew</summary>

- **Design.** A 500-seed paired study of Avellaneda-Stoikov market making on a synthetic mid.
- **Result.** Against the fixed-spread benchmark, inventory risk falls 17% and max drawdown 14% at the cost of 36% fewer fills.
- **Decomposition.** A four-arm decomposition attributes 12.1 of those 17 points to quoting wider and 4.9 to the inventory skew, and the P&L difference is not significant.

</details>

**[prediction-markets-lab](https://github.com/Ronak-Mahajan/prediction-markets-lab)**&nbsp;· Self-recording archive of four prediction-market venues<br>
**462 readings break monotonicity; 11 survive the venue fee model.** First 163 snapshots (26.68 days, through 2026-09-18), 1.8M adjacent Kalshi ladder pairs.<br>
*Gross incoherence is common, net incoherence is rare.*

<details>
<summary>Two-hourly cron since 2026-08-23; the 462 readings are 135 strike pairs, the 11 are 6 pairs in 3 events</summary>

- **Archive.** A self-recording archive of four prediction-market venues (Kalshi, Polymarket, PredictIt, Manifold), snapshotted by a two-hourly cron since 2026-08-23 at a realised median cadence of 3.5&nbsp;h. The repo replays the archive on every run.
- **Window.** The first 163 snapshots (26.68 days, through 2026-09-18) and 1.8M adjacent Kalshi ladder pairs.
- **Gross.** 462 readings break monotonicity, and those readings are 135 distinct strike pairs.
- **Net of fees.** 11 readings across 6 strike pairs in 3 events survive the venue fee model.

</details>

###### BEYOND MARKETS

**[ssda-folio-pipeline](https://github.com/slavesocieties/ssda-folio-pipeline)** and **[ssda-nlp-tools](https://github.com/slavesocieties/ssda-nlp-tools)**&nbsp;· The vision and record-linkage stages that turn a ~750,000-image colonial archive into a queryable database of people, events, and family ties. Sole developer, for Vanderbilt's Slave Societies Digital Archive.

Also built **[climateharbor.org](https://climateharbor.org)**, a climate-data platform with users in 35 countries.

###### CONTACT

Ronak Mahajan&nbsp;· [LinkedIn](https://linkedin.com/in/ronak-mahajan)
