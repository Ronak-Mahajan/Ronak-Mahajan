# Boundary checklist

The checks `qa-verifier` works through for each module, and the things `mvp-builder` should
expect to be compared. A boundary is any place where one piece of code produces something
another piece consumes. Each side can pass its own tests while the two disagree, so every check
below is done with both sides open at once.

For each check: find the producer and the consumer, state what each expects, run the command
that shows the actual value, and record PASS, FAIL or UNVERIFIED with the output.

The examples come from `agentic-quant-research/aqr/` as observed on 2026-12-12. They show the
kind of thing to look for. Read the current code; do not rely on this list for names.

## Contents

1. Output keys against the caller's parsing
2. File schema written against file schema read
3. Date and ticker alignment
4. Units and annualization
5. CLI flags and config keys against the README
6. API response against client type
7. Environment variables against deploy config
8. README numbers against command output
9. Tests that cannot fail
10. Code-quality pass

## 1. Output keys against the caller's parsing

A function returns a dict, a tuple or a dataframe; the caller indexes it by name or position.

- List every key the producer returns and every key the consumer reads. Search for the key in
  both directions, for example `grep -rn "ls_sharpe" <target_dir>`.
- Check spelling, case, nesting and whether the value is a scalar or a series.
- Look for safe lookups that hide a mismatch. A reader that returns a default when the key is
  missing turns a renamed key into a silent wrong answer instead of a crash.

Example: `aqr.backtest.evaluate_factor` returns keys such as `ls_sharpe`, `ls_sharpe_gross`,
`ic_tstat_nw` and `n_days`. The critic reads `ic_tstat_nw` and the ledger's `trial_sharpes`
reads `ls_sharpe`, both through a helper that yields NaN for a missing key. If the backtest
renamed a key, nothing would raise: the t-statistic gate would see NaN and the Sharpe variance
would be computed on fewer trials. A check for this boundary runs one real evaluation and
asserts that every key the readers ask for is present and finite.

## 2. File schema written against file schema read

One function writes records to disk (JSON Lines, CSV, parquet); another loads them, possibly in
a later session.

- Compare the field names and types the writer emits with those the loader reads, including
  fields with defaults on the reading side.
- Write a record and read it back: the round trip must preserve every field that matters.
- Check what the writer drops or converts. Values removed for serialization (series, arrays,
  NaN turned into null) are not available to the reader, so anything needed later must be
  saved somewhere else.
- Check record kinds that share a file, and how the loader tells them apart.
- Check behaviour on a torn last line and on an empty file.

Example: `Trial.to_record` and `Trial.from_record` in `aqr/agents/base.py`. The writer keeps
scalar metrics only and turns NaN into null, so the daily return series is not in the ledger
file; code that needs the series must save it separately. Trial lines and event lines share the
file and are told apart by the `type` field.

## 3. Date and ticker alignment

A signal, a label and a price frame are joined by date and by ticker. This is the boundary
where an ordinary bug becomes look-ahead, so a FAIL here is also named for `backtest-auditor`.

- State, for each side, what date a row is stamped with and what information it contains. A
  signal row dated t may use data up to the close of t. The return it is scored against must
  start strictly after the time the trade could be placed.
- Check the join is by label, not by position, and that both frames share the same index and
  column order after the join.
- Check the offset by construction, not by eye: build a tiny panel where the correct pairing
  is known by hand, and assert it.
- Check split boundaries: which dates are in each piece, whether the boundary date belongs to
  the earlier or the later piece, and whether a label computed near the boundary reaches into
  the next piece.
- Check fills: a forward fill uses the past; a backward fill uses the future.

Example: in `aqr.backtest` a signal dated t is traded at the close of t + `delay` and earns the
close-to-close return from t + `delay` to t + `delay` + `horizon`; with the defaults the signal
of day t is paired with `close[t+2] / close[t+1] - 1`. `split_panel` puts dates up to and
including `train_end` in train, dates after it up to and including `valid_end` in validation,
and later dates in test, and each piece contains only its own closes.

## 4. Units and annualization

A number crosses a function boundary and the two sides assume different units.

- For every numeric parameter and return value on a contract row, write the unit on both
  sides: daily or annualized, basis points or fraction, percent or fraction, one-way or
  round-trip turnover, variance or standard deviation, net or gross of costs.
- Check the conversion happens exactly once. Annualizing twice and not at all both give
  plausible-looking numbers.
- Check that a variance passed between functions is the variance of the same quantity in the
  same units the receiver assumes.

Example: `cost_bps` is given in basis points and scaled by 1e-4 inside the backtest. Sharpe
ratios are annualized with 252 periods, and `aqr/stats.py` states the convention that every
Sharpe ratio crossing a function boundary is annualized, including the benchmark passed to the
probabilistic Sharpe ratio and the cross-trial variance passed to the deflated Sharpe ratio. A
caller that passes a daily Sharpe, or the variance of daily Sharpes, gets a wrong deflated
Sharpe without any error.

## 5. CLI flags and config keys against the README

- Run every command the README shows, exactly as written, from the directory it says.
- Compare each flag and config key in the README with the argument parser or config loader:
  name, default, required or optional.
- Check that a default stated in the README is the default in the code.
- Check the README's stated install step produces an environment in which the commands run.

## 6. API response against client type

Applies only when the MVP has a web or service layer.

- Compare the response body the handler builds with the type or fields the client reads: field
  names, casing (snake_case against camelCase), nullability, wrapping (a bare list against an
  object holding a list), pagination.
- Compare status codes and error bodies with what the client handles.
- Call the running endpoint and feed the actual response to the client's parser.
- Compare each route path and method in the server with the path and method the client calls.

## 7. Environment variables against deploy config

- List every environment variable the code reads and every one the deploy configuration or the
  README sets. Each side should have no extras and no gaps.
- Check the behaviour when a variable is missing: a clear error, or a documented default. A
  silent fallback that changes what the program computes must be loud.
- Confirm no secret has a value in any tracked file.

Example of a fallback done loudly: `aqr.data.load_panel("auto")` falls back to a synthetic
panel when the real file is unavailable, prints a banner, raises a warning and sets
`panel.meta["fallback"]`. A consumer that reports numbers must check `panel.meta["source"]`.

## 8. README numbers against command output

- For every number in the README, find the command that produces it and run it.
- Compare value, unit, the input it was measured on, and the date.
- A number with no command, or a command whose output differs, is not a PASS. It goes into the
  claims-to-commands table as UNVERIFIED or FAIL.
- Check counts stated in prose ("42 tests", "5 modules") the same way.

## 9. Tests that cannot fail

A green test proves something only if it would be red when the code is wrong.

- Read each test's assertions. A test with no assertion, or one that only checks that no
  exception was raised, verifies almost nothing.
- For the tests that guard a contract or the riskiest assumption, break the code on a scratch
  copy under `_agents_workspace/build/qa_scripts/` (flip a sign, shift an index by one, rename a
  key) and run the test there. It must fail. Never break code in the target directory.
- Check that a test of "this input has no effect" also shows the input can have an effect
  somewhere, so the test is not passing vacuously.
- Check tests do not depend on the network, the clock or an unseeded random generator.

Example of the pattern done well: the causality tests in `tests/test_dsl.py` perturb the future
and assert the past of the signal is unchanged, and then also assert that the perturbation does
change the output after the cut date, so the test cannot pass by doing nothing.

## 10. Code-quality pass

Work through this only when the `code-review` role ran on its fallback. Report findings in a
separate section of the QA report, each with file and line.

- **Secrets and personal data.** No keys, tokens, passwords or personal details in any file.
  Search for likely patterns (`api_key`, `token`, `secret`, `password`, long random strings).
- **Swallowed errors.** No bare `except` that passes silently; an error that changes the result
  must surface.
- **Silent fallbacks.** A fallback that changes what is computed is announced and recorded in
  the output.
- **Stated units and timing.** Public functions that take or return numbers say their units,
  and anything dated says what the date means.
- **Determinism.** Random generators are seeded and the seed is recorded.
- **Writes stay inside the target directory.** No absolute paths, no writes to the home
  directory or the repo root.
- **Dependencies.** Every new dependency is declared in the project's own files and was
  approved by the owner.
- **Third-party data.** Downloaded data is not committed; the ignore rules cover it.
- **Leftovers.** No debug prints, commented-out blocks or dead code on the demo path.
- **Tests exist** for each module's public behaviour, and they run without the network.
