"""Independent recomputation of reported backtest statistics.

Standard library only, on purpose: it shares no code with aqr.stats, so an
error there cannot hide here.
"""
import csv
import hashlib
import itertools
import json
import math
import statistics
from statistics import NormalDist

N01 = NormalDist()
EULER_GAMMA = 0.5772156649015329
PERIODS = 252


# ---- reading ---------------------------------------------------------------
def read_series(path):
    """Last column of a CSV with one header row; non-numeric and non-finite cells are skipped."""
    out = []
    with open(path, newline="") as fh:
        rows = csv.reader(fh)
        next(rows)
        for row in rows:
            try:
                v = float(row[-1])
            except (ValueError, IndexError):
                continue
            if math.isfinite(v):
                out.append(v)
    return out


def read_matrix(path):
    """Columns of a CSV with one header row and a date in the first column; blanks become 0.0."""
    cols = None
    with open(path, newline="") as fh:
        rows = csv.reader(fh)
        header = next(rows)
        cols = [[] for _ in header[1:]]
        for row in rows:
            for j, cell in enumerate(row[1:]):
                try:
                    v = float(cell)
                except ValueError:
                    v = 0.0
                cols[j].append(v if math.isfinite(v) else 0.0)
    return cols


def read_ledger(path):
    """Trials and events of a ledger file, in file order. Torn lines are skipped, as the package does."""
    trials, events, n_lines = [], [], 0
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            n_lines += 1
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if rec.get("type") == "event":
                events.append(rec)
            else:
                trials.append(rec)
    return trials, events, n_lines


def sha256_first_lines(path, n_lines):
    """SHA-256 of the first n_lines lines: unchanged between two audits if no earlier line was edited."""
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for i, line in enumerate(fh):
            if i >= n_lines:
                break
            h.update(line)
    return h.hexdigest()


# ---- ledger counts ---------------------------------------------------------
def ledger_counts(trials, events):
    n_records = len(trials)
    n_trials = sum(1 for t in trials if t.get("stage") != "duplicate")
    n_evaluated = sum(1 for t in trials if t.get("metrics_train") is not None)
    n_valid_looks = sum(1 for t in trials if t.get("metrics_valid") is not None)
    touches = [e for e in events if e.get("event") == "test_touched"]
    return n_records, n_trials, n_evaluated, n_valid_looks, len(touches)


def trial_sharpe_variance(trials, key="ls_sharpe_gross", split="metrics_train"):
    vals = []
    for t in trials:
        m = t.get(split) or dict()
        v = m.get(key)
        if isinstance(v, (int, float)) and math.isfinite(v):
            vals.append(float(v))
    return statistics.variance(vals) if len(vals) >= 2 else float("nan")


# ---- Sharpe, PSR, DSR ------------------------------------------------------
def moments(r):
    n = len(r)
    mu = sum(r) / n
    d = [x - mu for x in r]
    m2 = sum(x * x for x in d) / n
    sd = math.sqrt(m2 * n / (n - 1))
    skew = (sum(x ** 3 for x in d) / n) / m2 ** 1.5
    kurt = (sum(x ** 4 for x in d) / n) / m2 ** 2
    return n, mu, sd, skew, kurt


def sharpe_annual(r):
    n, mu, sd, _, _ = moments(r)
    return mu / sd * math.sqrt(PERIODS)


def sharpe_se_annual(r):
    n, mu, sd, skew, kurt = moments(r)
    sr = mu / sd
    return math.sqrt((1.0 - skew * sr + (kurt - 1.0) / 4.0 * sr * sr) / (n - 1)) * math.sqrt(PERIODS)


def psr(r, bench_annual=0.0):
    n, mu, sd, skew, kurt = moments(r)
    sr = mu / sd
    star = bench_annual / math.sqrt(PERIODS)
    return N01.cdf((sr - star) * math.sqrt(n - 1) / math.sqrt(1.0 - skew * sr + (kurt - 1.0) / 4.0 * sr * sr))


def expected_max_sharpe(n_trials, var_trial_sharpes):
    if n_trials <= 1 or not var_trial_sharpes > 0.0:
        return 0.0
    z = (1.0 - EULER_GAMMA) * N01.inv_cdf(1.0 - 1.0 / n_trials)
    z += EULER_GAMMA * N01.inv_cdf(1.0 - 1.0 / (n_trials * math.e))
    return math.sqrt(var_trial_sharpes) * z


def dsr(r, n_trials, var_trial_sharpes):
    return psr(r, expected_max_sharpe(n_trials, var_trial_sharpes))


# ---- t-statistics and multiple testing -------------------------------------
def newey_west_tstat(x, lags=None, small_sample=True):
    n = len(x)
    if lags is None:
        lags = int(math.floor(4.0 * (n / 100.0) ** (2.0 / 9.0)))
    lags = max(0, min(int(lags), n - 1))
    mu = sum(x) / n
    e = [v - mu for v in x]
    lrv = sum(v * v for v in e) / n
    for j in range(1, lags + 1):
        w = 1.0 - j / (lags + 1.0)
        lrv += 2.0 * w * sum(e[i] * e[i - j] for i in range(j, n)) / n
    var_mean = lrv / n
    if small_sample:
        var_mean *= n / (n - 1.0)
    return mu / math.sqrt(var_mean)


def pvalue_two_sided(t):
    return 2.0 * (1.0 - N01.cdf(abs(t))) if t == t else 1.0


def bh_adjusted(pvals):
    p = [v if (v == v and math.isfinite(v)) else 1.0 for v in pvals]
    m = len(p)
    order = sorted(range(m), key=lambda i: p[i])
    out = [0.0] * m
    running = 1.0
    for rank in range(m, 0, -1):
        i = order[rank - 1]
        running = min(running, p[i] * m / rank)
        out[i] = min(running, 1.0)
    return out


# ---- PBO and effective N ---------------------------------------------------
def pbo_cscv(columns, n_splits=10):
    n = len(columns)
    t = len(columns[0])
    s = n_splits - (n_splits % 2)
    edges = [int(i * t / s) for i in range(s + 1)]
    cnt = [edges[i + 1] - edges[i] for i in range(s)]
    bsum = [[sum(col[edges[i]:edges[i + 1]]) for col in columns] for i in range(s)]
    bsq = [[sum(v * v for v in col[edges[i]:edges[i + 1]]) for col in columns] for i in range(s)]

    def sharpes(blocks):
        c = float(sum(cnt[i] for i in blocks))
        out = []
        for j in range(n):
            sm = sum(bsum[i][j] for i in blocks)
            sq = sum(bsq[i][j] for i in blocks)
            mean = sm / c
            var = (sq - c * mean * mean) / max(c - 1.0, 1.0)
            out.append(mean / math.sqrt(var) * math.sqrt(PERIODS) if var > 0 else 0.0)
        return out

    logits = []
    for comb in itertools.combinations(range(s), s // 2):
        rest = [i for i in range(s) if i not in comb]
        sr_is, sr_oos = sharpes(comb), sharpes(rest)
        best = max(range(n), key=lambda j: sr_is[j])
        below = sum(1 for v in sr_oos if v < sr_oos[best])
        ties = sum(1 for v in sr_oos if v == sr_oos[best])
        w = (below + (ties + 1.0) / 2.0) / (n + 1.0)
        logits.append(math.log(w / (1.0 - w)))
    return sum(1 for v in logits if v <= 0.0) / len(logits), len(logits)


def effective_n(columns, n_trials):
    def corr(a, b):
        k = len(a)
        ma, mb = sum(a) / k, sum(b) / k
        cov = sum((x - ma) * (y - mb) for x, y in zip(a, b))
        va = sum((x - ma) ** 2 for x in a)
        vb = sum((y - mb) ** 2 for y in b)
        return cov / math.sqrt(va * vb)

    live = [c for c in columns if max(c) > min(c)]
    if len(live) < 2:
        return float(n_trials)
    pairs = [corr(live[i], live[j]) for i in range(len(live)) for j in range(i + 1, len(live))]
    rho = min(max(sum(pairs) / len(pairs), 0.0), 1.0)
    return rho + (1.0 - rho) * n_trials


if __name__ == "__main__":
    import sys

    returns_csv, ledger_path = sys.argv[1], sys.argv[2]
    r = read_series(returns_csv)
    trials, events, n_lines = read_ledger(ledger_path)
    n_records, n_trials, n_evaluated, n_valid_looks, n_touches = ledger_counts(trials, events)
    var_gross = trial_sharpe_variance(trials, "ls_sharpe_gross")
    var_net = trial_sharpe_variance(trials, "ls_sharpe")
    print("ledger lines %d records %d trials %d evaluated %d valid looks %d test touches %d"
          % (n_lines, n_records, n_trials, n_evaluated, n_valid_looks, n_touches))
    print("days %d  net Sharpe %.4f  SE %.4f  PSR %.4f" % (len(r), sharpe_annual(r), sharpe_se_annual(r), psr(r)))
    print("V gross %.4f  expected max Sharpe %.4f  DSR %.4f"
          % (var_gross, expected_max_sharpe(n_trials, var_gross), dsr(r, n_trials, var_gross)))
    print("V net   %.4f  expected max Sharpe %.4f  DSR %.4f"
          % (var_net, expected_max_sharpe(n_trials, var_net), dsr(r, n_trials, var_net)))
