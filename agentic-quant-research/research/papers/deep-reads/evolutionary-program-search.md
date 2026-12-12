# Evolutionary program search with language models

Note dated 2026-12-12. **[recalled]**: from memory, not tool-checked this session. **[secondary]**: from another paper's description.

## Citations and links (verified)

- **FunSearch.** Romera-Paredes, Barekatain, Novikov, et al. "Mathematical discoveries from program search with large language models." *Nature* 625, 468–475 (2023). https://doi.org/10.1038/s41586-023-06924-6. Full text; I read the main text up to the cap set section, not the Methods.
- **AlphaEvolve.** Novikov, Vũ, Eisenberger, Dupont, Huang, et al. "AlphaEvolve: A coding agent for scientific and algorithmic discovery." arXiv:2506.13131 (June 2025). https://arxiv.org/abs/2506.13131. **Abstract only.**
- **The AI Scientist.** Lu, Lu, Lange, et al. "The AI Scientist: Towards Fully Automated Open-Ended Scientific Discovery." arXiv:2408.06292 (2024). https://arxiv.org/abs/2408.06292. **Abstract only.**
- Secondary, abstracts or search summaries only: arXiv:2605.15221, arXiv:2511.02864, GigaEvo (2025).

## How each system works

| | FunSearch | AlphaEvolve | The AI Scientist |
|---|---|---|---|
| What evolves | One function in a fixed human-written skeleton | Code, edited directly by language models | Idea, experiments and paper |
| Program database | Only correct, scored programs | Parent sampled, improved, scored, stored [secondary] | Not in abstract |
| Diversity | Islands; the worst half are periodically wiped and reseeded from the best survivors | Islands [secondary]; quality-diversity grid [recalled] | Not in abstract |
| Prompt | Two parents from one island, sorted worst to best | Parents plus evaluator feedback [recalled] | Not in abstract |
| Evaluation | Scores on a set of inputs, aggregated; failures discarded; no cascade | Cheap tests first, harder ones for survivors [recalled] | Experiments, then automated review |
| Evaluator | Exact, deterministic | Automated [secondary] | Automated reviewer, a language model [recalled] |

FunSearch used about 10^6 samples, 15 samplers and 150 CPU evaluators.

## What made them work, according to the authors

FunSearch's authors name four ingredients: best programs shown back to the model, evolution restricted to one critical function, islands, and asynchronous scale. They chose a fast model over a stronger slow one and report low sensitivity to the model. The evaluator is what "guards against confabulations".

Two caveats. FunSearch ran several experiments on some problems "to get the best reported results", harmless only because a verifier certifies the winner. The GigaEvo abstract says published AlphaEvolve descriptions leave many implementation details unspecified.

## Why finance is harder

A cap set check returns the same true answer every time. A backtest returns the same single draw from a noisy process every time. When the loop optimises it:

1. **Selection manufactures the score.** The standard error of an annualised Sharpe near zero is about 1/sqrt(years): 0.32 on ten years. The expected best of N independent skill-less trials is about 1.0 at N = 1,000 and 1.5 at N = 10^6, FunSearch's sample budget (my arithmetic).
2. **The error is inherited.** Children of a lucky parent load on the same historical episodes, and parents in the prompt aim the generator at them. The winner's curse compounds each generation.
3. **Every gate is a channel.** Promoting on held-out data leaks it into the population, one bit per decision.
4. **The search finds evaluator bugs**, such as look-ahead and free fills.
5. **The proposer has read the literature.** Its factor may be recalled, and the source papers already mined the test period. No ledger counts those trials.
6. **Deflation assumptions break.** Children resemble parents, so trials are not independent and the variance of trial Sharpes is understated.

## A design for the aqr language-model proposer

Today `LLMProposer.ledger_summary` shows train metrics only, and `EvolutionaryProposer._pool` is one top-20 pool.

- **Close the validation leak.** The prompt prints library membership, rejection stage and `reason`. Acceptance requires the validation gate, so each is a validation bit, plus whatever `Critic.check_valid` writes into `reason` (not read here). Show "passed train gates" instead.
- **Islands by behaviour.** One parent pool per signal-correlation cluster (`FactorLibrary.max_abs_correlation`). Prompt with two parents from one island. Reseed weak islands on train fitness only.
- **Cascade on train only.** Parse, cheap date subsample, full backtest with costs, fold stability. Parent fitness is the worst-fold score. Validation stays one counted look under a preset cap on `n_valid_looks`; test stays behind `final_evaluation`.
- **Count everything.** One ledger row per returned expression, before any proposer-side filtering, with island, parents and model id. Persist the ledger across reruns: best-of-several-runs is more trials.
- **Measure the loop's null.** Run the whole loop on date-shuffled returns, with random and evolutionary proposers as equal-budget controls.

## Open questions

- Does the language-model proposer beat the evolutionary one per counted trial on test? None of these papers tests a noisy evaluator.
- Which N should deflated Sharpe use when children correlate with parents?
- Do islands reduce overfitting, or only add independent trials?
- Is any period out of sample for a model trained on the literature, except dates after its training cutoff?
- Unread: FunSearch's Methods and both preprints' full texts. Check every [recalled] cell.
