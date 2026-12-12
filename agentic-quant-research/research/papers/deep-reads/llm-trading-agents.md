# LLM trading agents: TradingAgents, FinMem, FinCon

**Abstract only.** arxiv.org and proceedings.neurips.cc were unreachable from this machine, so no PDF was read end to end. Sources: abstracts (SciSpace, Scite), intro excerpts of FinMem's AAAI Symposium version, and web-search snippets. Items marked *(snippet)* need checking against the PDF.

## Citations and links (verified)

All three found in SciSpace and Scite.

- **TradingAgents: Multi-Agents LLM Financial Trading Framework.** Xiao, Sun, Luo, Wang. arXiv 2412.20138, 28 Dec 2024. https://arxiv.org/abs/2412.20138 (First author's given name is indexed inconsistently.)
- **FinMem: A Performance-Enhanced LLM Trading Agent with Layered Memory and Character Design.** Yu, Li, Chen, Jiang, Suchow, et al. arXiv 2311.13743 (2023); AAAI Symposium Series 2024, https://doi.org/10.1609/aaaiss.v3i1.31290.
- **FinCon: A Synthesized LLM Multi-Agent System with Conceptual Verbal Reinforcement for Enhanced Financial Decision Making.** Yu, Yao, Li, Deng, et al. NeurIPS 2024, https://doi.org/10.52202/079017-4354; arXiv 2407.06567.
- Context (abstract only): Koviazin, Mudarisov, Polyachenko (2026), [Reproducibility in the TradingAgents Framework](https://scispace.com/papers/reproducibility-in-the-tradingagents-framework-do9ogzwliucr?utm_source=claude&utm_medium=tool).

## What each did

| | TradingAgents | FinMem | FinCon |
|---|---|---|---|
| Agents | Fundamental, sentiment and technical analysts; bull and bear researchers; traders with different risk profiles; a risk team | One agent: profiling (character, risk preference), layered memory, decision | Manager-analyst hierarchy plus risk control |
| Memory | Debate output and historical data | Shallow-to-deep layers (daily news shallow, annual reports deep), ranked by recency, relevancy, importance | Beliefs rewritten in text from reasoning trajectories and PnL trends *(snippet)* |
| Tickers | AAPL, GOOGL, AMZN *(snippet)* | TSLA, NFLX, AMZN, MSFT, COIN *(snippet)* | Single-stock list not verified; portfolios TSLA/MSFT/PFE and AMZN/GM/LLY *(snippet)* |
| Test period | 1 Jan to 29 Mar 2024 *(snippet)*; ~61 trading days (my count) | Oct 2022 to Apr 2023, trained on Aug 2021 to Oct 2022 *(snippet)*; ~125 days (my count) | Not verified; a secondary survey lists "8m, 8" |

## Reported results

Reported by the authors; no table was checked against a PDF.

- **TradingAgents** *(snippet)*: cumulative/annual return 26.62%/30.5% (AAPL), 24.36%/27.58% (GOOGL), 23.21%/24.90% (AMZN). Two more columns read 8.21/0.91, 6.39/1.69 and 5.60/2.11: Sharpe ratio and maximum drawdown, order unconfirmed. Costs: not found; a third-party blog says slippage is not modeled.
- **FinMem**: the AAAI text claims "impressive trading performance" from a short training period. A secondary summary gives Sharpe above 2.0 and cumulative return above 35% for TSLA and NFLX. Test-day count and costs: not found.
- **FinCon**: claims better performance at lower communication cost. No numbers, dates, test days or costs verified.
- **Koviazin et al.** (abstract): TradingAgents on Google stock, May to July 2025, returned 18.1% ± 2.8% (Qwen3:30B) and 15.8% ± 4.2% (GPT-4o) against 19.1% for buy-and-hold.

## What the evidence does and does not support

Supported: the architectures run end to end and beat the chosen baselines on the chosen tickers and windows. Not supported: skill.

- **Training-data overlap.** FinMem's test window ends April 2023; any model trained past that date may have seen those prices and news. No leakage control found in what I could read.
- **Sample size.** Three to eight author-chosen large-cap names. The standard error of an annualized Sharpe ratio is about sqrt(252/T): 2.0 at 61 days, 1.4 at 126 (my arithmetic). A Sharpe of 2 over one quarter is one standard error from zero.
- **Costs.** Unverified for all three.
- **Multiple testing.** No trial count for prompts, characters, memory settings, tickers or windows, and no deflated Sharpe or PBO.
- **Baselines.** Only FinCon's Markowitz mean-variance and FinRL are verified *(snippet)*. Missing controls: the same model with one plain prompt, and the same agent on anonymized data.
- **Replication.** Seed-to-seed spread of 3 to 4 points in three months (Koviazin et al.) rivals many claimed edges.

## What to test

A pre-registered 2x2: {before cutoff, after cutoff} x {named, anonymized}.

- Freeze one model snapshot (documented cutoff C), prompts and memory code; log the config in the ledger first. Every prompt variant and seed is a trial.
- Universe: 30 liquid US stocks picked by rule. Daily decisions, 10 bps per side.
- Windows: 250 trading days ending before C, and 250 starting 30 days after C.
- Anonymized arm: random IDs for tickers, company names scrubbed, dates shifted, prices rescaled.
- Five seeds per cell.

Skill predicts a post-cutoff deflated Sharpe probability above 0.95, net of costs, against equal-weight buy-and-hold, in both arms. Memorization predicts that only the named, before-cutoff cell looks good. Reject skill if post-cutoff DSR is below 0.95, or if the named-minus-anonymized gap is significantly larger before the cutoff than after.

## Open questions

- Which model and cutoff did each paper use, and what are FinCon's exact dates and tickers?
- Which TradingAgents column is the Sharpe ratio? A quarterly Sharpe of 5.6 to 8.2 would need explaining.
- Does FinMem's memory or FinCon's belief updating ever touch test-period outcomes?
- Does debate beat a single prompt with the same inputs at equal token cost?
