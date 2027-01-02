"""v2 Kalshi cohort: size and power of series-level tests under within-series dependence.

One arm of a cohort filled in a single sweep. Events come in series; series
are independent, and every event in a series shares one latent normal shock
(a probit random effect, i.e. a Gaussian copula). Event i in series g wins
(the adverse outcome: YES for a fade, NO for a back) iff

    sqrt(r) * Z_g + sqrt(1 - r) * e_i < Phi^-1(pi_i),

so its marginal win probability is exactly pi_i: the fair price under the
null; under the alternatives, 0.8 x fair (relative) or max(0, fair - .03)
(absolute, v1's planning shift). r is set so the outcome
ICC, E[cov(y_i, y_j)] / E[var(y_i)] for two events of one series with prices
drawn independently, equals the target; with that definition a series of m
events has design effect 1 + (m - 1) ICC.

Series enter the cohort in random order, each contributing min(size, k)
events, until N events are admitted (the last series is truncated), so N
counts admitted events after the cap. Two statistics run on the same cohorts,
one-sided at alpha = .025 for "wins below fair":

  pb   exact Poisson-binomial lower tail assuming independent events. Uncapped
       this is the v1 test (candidate a); at cap k it is
       afgauntlet.binary.series_capped_win_test(..., cap=k) (candidate c)
  crz  cluster-robust z = sum_g (W_g - E_g) / sqrt(sum_g (W_g - E_g)^2)
       against the normal quantile (candidate b)

Draws are shared across scenarios, caps and ICC within a (price mix, N) run.
Synthetic outcomes only; no market data is read. Writes
power/out/v2_dependence_power_<tag>.{json,md}.

Run from alphaforge-gauntlet/:  python3 power/run_v2_dependence_power.py
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from afgauntlet.deflated import _norm_cdf, _norm_inv  # noqa: E402

ALPHA = 0.025
Z_CRIT = _norm_inv(1.0 - ALPHA)
RATIO = 0.8                     # relative: true win rate = 0.8 x fair (memo: .15 vs .12)
ABS_SHIFT = 0.03                # absolute: true = max(0, fair - .03) (v1: .15/.12, .10/.07)
ALTERNATIVES = ("relative", "absolute")
POWER_TARGETS = (0.80, 0.90)
ICCS = (0.0, 0.02, 0.05, 0.10, 0.20)
CAPS = (1, 2, 3, 5, 10, None)   # None = uncapped
NS = (800, 1100, 1500)
TESTS = ("pb", "crz")
SIZE_TOL = 0.030                # "size holds": empirical size <= 1.2 alpha
POWER_TARGET = 0.80
BLOCK = 1000                    # replications per RNG block
SEED_PREFIX = "v2_dependence_power_2027-01-02"

# Fair adverse-outcome probabilities on the half-cent grid a Kalshi midpoint
# can take, (0, .15]. Cohort price mixes were not measured on 2026-12-04.
HALF_CENTS = np.round(np.arange(1, 31) * 0.005, 3)
PRICE_MIXES = {
    "uniform": (HALF_CENTS, np.full(30, 1 / 30)),                 # baseline
    "low": (HALF_CENTS, (1 / HALF_CENTS) / (1 / HALF_CENTS).sum()),  # mass ~ 1/p
    "high": (HALF_CENTS[19:], np.full(11, 1 / 11)),               # .10-.15 only
    "v1_point": (np.array([0.15]), np.array([1.0])),              # v1 design check
}
PRICE_NOTES = {
    "uniform": "uniform on the 30 half-cent midpoints .005-.150 (baseline)",
    "low": "weight proportional to 1/p on the same grid (many 1-3 cent longshots)",
    "high": "uniform on .100-.150 (prices near the bucket edge)",
    "v1_point": "every event at .15 (the v1 design; reproduces its exact numbers)",
}
MILD_MEAN = 2                   # geometric series sizes, P(m) = 2^-m
ZIPF_EXPONENT, ZIPF_MAX = 2.0, 1000
SCENARIOS = ("mild", "heavy")
SCENARIO_NOTES = {
    "mild": f"geometric series sizes, mean {MILD_MEAN} (many small series)",
    "heavy": f"Zipf sizes P(m) ~ m^-{ZIPF_EXPONENT:g} on 1..{ZIPF_MAX} (a few series hold a large share)",
}
_ZIPF_CDF = np.cumsum(np.arange(1, ZIPF_MAX + 1) ** -ZIPF_EXPONENT)
_ZIPF_CDF /= _ZIPF_CDF[-1]
_GH_X, _GH_W = np.polynomial.hermite_e.hermegauss(96)
_GH_W = _GH_W / _GH_W.sum()
_PHI = np.vectorize(_norm_cdf)


def stream_seed(label: str) -> int:
    """First 64 bits of SHA-256 over the label (the SEEDS.md convention)."""
    return int(hashlib.sha256(label.encode()).hexdigest()[:16], 16)


# ─── Dependence calibration ──────────────────────────────────────────────────

def thresholds(probabilities) -> np.ndarray:
    """Latent cut-offs Phi^-1(q); -inf for q = 0, an event that cannot win."""
    return np.array([-math.inf if q == 0 else _norm_inv(float(q)) for q in probabilities])


def true_rates(levels, alternative: str) -> np.ndarray:
    """True win probabilities under the named alternative."""
    levels = np.asarray(levels, dtype=float)
    if alternative == "relative":
        return RATIO * levels
    if alternative == "absolute":
        return np.clip(levels - ABS_SHIFT, 0.0, None)
    raise ValueError(f"unknown alternative {alternative!r}")


def outcome_icc(levels, weights, r: float, ratio: float = 1.0) -> float:
    """E[cov]/E[var] of two same-series outcomes at latent correlation r."""
    q = ratio * np.asarray(levels)
    if r == 0.0:
        return 0.0
    z = (thresholds(q)[None, :] - math.sqrt(r) * _GH_X[:, None]) / math.sqrt(1.0 - r)
    h = _PHI(z) @ weights                     # P(win | shock), averaged over prices
    return float(_GH_W @ (h - _GH_W @ h) ** 2 / (weights @ (q * (1.0 - q))))


def latent_correlation(levels, weights, icc: float) -> float:
    """Latent r giving outcome ICC `icc` under the null, by bisection."""
    if icc == 0.0:
        return 0.0
    lo, hi = 0.0, 0.99
    if outcome_icc(levels, weights, hi) < icc:
        raise ValueError(f"ICC {icc} unreachable for this price mix")
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        lo, hi = (mid, hi) if outcome_icc(levels, weights, mid) < icc else (lo, mid)
    return 0.5 * (lo + hi)


# ─── Exact Poisson-binomial CDF, vectorized over cohorts ─────────────────────

def pb_cdf(counts, levels) -> np.ndarray:
    """Rows of P(K <= x), x = 0..n, for events counted per probability level.

    counts has shape (cohorts, levels) and every row sums to the same n. Uses
    the DFT of the characteristic function: pmf = irfft(prod_l phi_l^n_l).
    """
    counts = np.atleast_2d(counts)
    size = int(counts[0].sum()) + 1
    q = np.asarray(levels, dtype=float)[:, None]
    phi = 1.0 - q + q * np.exp(-2j * np.pi * np.arange(size // 2 + 1) / size)
    pmf = np.fft.irfft(np.exp(counts @ np.log(phi)), size, axis=1)
    return np.clip(np.cumsum(pmf, axis=1), 0.0, 1.0)


# ─── Cohort structure ────────────────────────────────────────────────────────

def draw_sizes(scenario: str, rng, shape) -> np.ndarray:
    if scenario == "mild":
        return rng.geometric(1 / MILD_MEAN, size=shape)
    if scenario == "heavy":
        return 1 + np.searchsorted(_ZIPF_CDF, rng.random(shape), side="right")
    raise ValueError(f"unknown scenario {scenario!r}")


def assign_series(sizes, cap, n: int):
    """Series index of each of the first n events, and events taken per series.

    Series contribute min(size, cap) events in column order; each row of
    `sizes` needs at least n columns so the cohort always fills.
    """
    take = sizes if cap is None else np.minimum(sizes, cap)
    ends = np.cumsum(take, axis=1)
    if np.any(ends[:, -1] < n):
        raise ValueError("not enough series to fill the cohort")
    marks = np.zeros((sizes.shape[0], n), dtype=np.int64)
    rows, cols = np.nonzero(ends < n)
    marks[rows, ends[rows, cols]] = 1
    taken = np.clip(np.minimum(ends, n) - (ends - take), 0, None)
    return np.cumsum(marks, axis=1), taken


# ─── Simulation ──────────────────────────────────────────────────────────────

def _test_hits(latent, thresh, p, cdf, flat, n):
    """Rejection counts (pb, crz) for one hypothesis over a block of cohorts."""
    y = latent < thresh
    rows = np.arange(y.shape[0])
    pb = int((cdf[rows, y.sum(axis=1)] <= ALPHA).sum())
    resid = y - p
    by_series = np.bincount(flat, weights=resid.ravel(), minlength=resid.size)
    z = resid.sum(axis=1) / np.sqrt((by_series.reshape(-1, n) ** 2).sum(axis=1))
    return pb, int((z <= -Z_CRIT).sum())


def _structure(taken, n):
    """Per-cohort distinct series, largest series share and sum(m^2)/n."""
    return np.stack([(taken > 0).sum(axis=1), taken.max(axis=1) / n,
                     (taken.astype(float) ** 2).sum(axis=1) / n], axis=1)


def _block(levels, weights, n, b, rng, latent_r, hits, struct):
    lev = rng.choice(len(levels), size=(b, n), p=weights)
    eps, shock = rng.standard_normal((b, n)), rng.standard_normal((b, n))
    counts = np.bincount((lev + len(levels) * np.arange(b)[:, None]).ravel(),
                         minlength=b * len(levels)).reshape(b, -1)
    cdf = pb_cdf(counts, levels)
    p = levels[lev]
    thresh = [thresholds(levels)[lev]] + [thresholds(true_rates(levels, a))[lev] for a in ALTERNATIVES]
    offsets = n * np.arange(b)[:, None]
    for si, scenario in enumerate(SCENARIOS):
        sizes = draw_sizes(scenario, rng, (b, n))
        for ci, cap in enumerate(CAPS):
            ser, taken = assign_series(sizes, cap, n)
            struct[si, ci] += _structure(taken, n).sum(axis=0)
            z, flat = np.take_along_axis(shock, ser, axis=1), (ser + offsets).ravel()
            for ii, r in enumerate(latent_r):
                latent = math.sqrt(r) * z + math.sqrt(1.0 - r) * eps
                for hi, t in enumerate(thresh):
                    hits[:, hi, si, ci, ii] += _test_hits(latent, t, p, cdf, flat, n)


def simulate(levels, weights, n: int, n_mc: int, label: str, latent_r):
    """Rejection counts, shape (test, hypothesis [null, *ALTERNATIVES], scenario,
    cap, ICC), and summed structure stats, shape (scenario, cap, 3)."""
    levels, weights = np.asarray(levels, dtype=float), np.asarray(weights, dtype=float)
    hits = np.zeros((len(TESTS), 1 + len(ALTERNATIVES), len(SCENARIOS), len(CAPS), len(latent_r)),
                    dtype=np.int64)
    struct = np.zeros((len(SCENARIOS), len(CAPS), 3))
    for start in range(0, n_mc, BLOCK):
        rng = np.random.default_rng(stream_seed(f"{label}/block{start // BLOCK}"))
        _block(levels, weights, n, min(BLOCK, n_mc - start), rng, latent_r, hits, struct)
    return hits, struct


# ─── Required N at cap 1 (independent events, expected price mix) ────────────

def expected_counts(weights, n: int) -> np.ndarray:
    """Largest-remainder rounding of n * weights to integers summing to n."""
    raw = np.asarray(weights, dtype=float) * n
    counts = np.floor(raw).astype(np.int64)
    counts[np.argsort(raw - counts)[::-1][: n - counts.sum()]] += 1
    return counts


_LOG_FACT = np.concatenate([[0.0], np.cumsum(np.log(np.arange(1, 20_001)))])


def lower_cdf(counts, probabilities, upto: int) -> np.ndarray:
    """P(K <= x) for x = 0..upto, K a sum of independent Binomial(counts_l, probabilities_l).

    Convolves the binomial pmfs truncated at `upto`, which is exact for those
    x and far cheaper than the full DFT when only the lower tail is needed.
    """
    pmf = np.zeros(upto + 1)
    pmf[0] = 1.0
    for c, q in zip(np.asarray(counts, dtype=np.int64), probabilities):
        if c == 0 or q == 0.0:
            continue
        x = np.arange(min(c, upto) + 1)
        log_pmf = (_LOG_FACT[c] - _LOG_FACT[x] - _LOG_FACT[c - x]
                   + x * math.log(q) + (c - x) * math.log1p(-q))
        pmf = np.convolve(pmf, np.exp(log_pmf))[: upto + 1]
    return np.minimum(np.cumsum(pmf), 1.0)


def exact_power(levels, weights, n: int, alternative: str = "relative"):
    """(critical count, size, power) of the exact test at the expected price mix.

    Exact for that composition: the fair-null critical count, then the
    Poisson-binomial tail at the alternative's true rates.
    """
    levels = np.asarray(levels, dtype=float)
    counts = expected_counts(weights, n)
    # The critical count lies below the null mean, so the tail up to it suffices.
    null = lower_cdf(counts, levels, int(math.ceil(counts @ levels)))
    crit = int(np.searchsorted(null, ALPHA, side="right")) - 1
    if crit < 0:
        return crit, 0.0, 0.0
    alt = lower_cdf(counts, true_rates(levels, alternative), crit)
    return crit, float(null[crit]), float(alt[crit])


def required_n(levels, weights, alternative: str = "relative", n_max: int = 20_000,
               coarse: int = 50) -> dict:
    """Per power target: first N reaching it, and the N from which power never falls below it.

    Scans every N between the last coarse-grid N with power 20 points below the
    lowest target and the first with power halfway from the highest target to 1.
    """
    # Assumes power never moves 5 points between neighbouring N once it is above
    # .95 (the step there is about P_alt(K = crit) < .03 for these designs).
    def power(n):
        return exact_power(levels, weights, int(n), alternative)[2]

    top = max(POWER_TARGETS) + min(0.1, (1.0 - max(POWER_TARGETS)) / 2)
    grid = np.arange(coarse, n_max + 1, coarse)
    rough = np.array([power(n) for n in grid])
    low = rough < min(POWER_TARGETS) - 0.2
    above = np.flatnonzero(rough >= top)
    if above.size == 0:
        return {f"{t * 100:.0f}": {"first": None, "stable": None} for t in POWER_TARGETS}
    fine = np.arange(int(grid[low][-1]) if low.any() else 1, int(grid[above[0]]) + 1)
    fine_power = np.array([power(n) for n in fine])
    out = {}
    for target in POWER_TARGETS:
        ok = fine_power >= target
        below = np.flatnonzero(~ok)
        out[f"{target * 100:.0f}"] = {
            "first": int(fine[np.argmax(ok)]),
            "stable": int(fine[below[-1] + 1]) if below.size else int(fine[0])}
    return out


# ─── Summary ─────────────────────────────────────────────────────────────────

def _cap_name(cap) -> str:
    return "uncapped" if cap is None else str(cap)


def summarize_run(mix: str, n: int, n_mc: int, latent_r, hits, struct) -> dict:
    levels, weights = PRICE_MIXES[mix]
    mean_struct = struct / n_mc
    structure, cells = {}, []
    for si, scenario in enumerate(SCENARIOS):
        for ci, cap in enumerate(CAPS):
            series, share, m2 = (float(x) for x in mean_struct[si, ci])
            structure.setdefault(scenario, {})[_cap_name(cap)] = {
                "mean_series": series, "mean_max_share": share, "mean_sum_m2_over_n": m2}
            for ii, icc in enumerate(ICCS):
                design_effect = 1.0 + icc * (m2 - 1.0)
                for ti, test in enumerate(TESTS):
                    size, power, power_abs = (float(hits[ti, h, si, ci, ii]) / n_mc for h in (0, 1, 2))
                    cells.append({
                        "scenario": scenario, "cap": _cap_name(cap), "icc": icc, "test": test,
                        "size": size, "size_se": math.sqrt(size * (1 - size) / n_mc),
                        "power": power, "power_se": math.sqrt(power * (1 - power) / n_mc),
                        "power_absolute": power_abs,
                        "power_absolute_se": math.sqrt(power_abs * (1 - power_abs) / n_mc),
                        "mean_series": series, "design_effect": design_effect,
                        "effective_n": n / design_effect})
    return {"price_mix": mix, "n": n, "n_mc": n_mc, "latent_r": list(latent_r),
            "alt_icc": [outcome_icc(levels, weights, r, RATIO) for r in latent_r],
            "structure": structure, "cells": cells}


def cell(runs, mix, n, scenario, cap, icc, test) -> dict:
    for run in runs:
        if run["price_mix"] == mix and run["n"] == n:
            for c in run["cells"]:
                if (c["scenario"], c["cap"], c["icc"], c["test"]) == (scenario, _cap_name(cap), icc, test):
                    return c
    raise KeyError((mix, n, scenario, cap, icc, test))


def tolerated_icc(runs, test, cap, scenario):
    """Largest grid ICC up to which size <= SIZE_TOL in every run; None if not even ICC 0."""
    best = None
    for icc in ICCS:
        if any(cell(runs, r["price_mix"], r["n"], scenario, cap, icc, test)["size"] > SIZE_TOL
               for r in runs):
            break
        best = icc
    return best


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--n-mc", type=int, default=20000)
    parser.add_argument("--tag", default="2027-01-02")
    args = parser.parse_args(argv)
    started = time.time()
    runs, required, exact = [], {}, {}
    for mix, (levels, weights) in PRICE_MIXES.items():
        latent_r = [latent_correlation(levels, weights, icc) for icc in ICCS]
        for n in NS:
            hits, struct = simulate(levels, weights, n, args.n_mc, f"{SEED_PREFIX}/{mix}/{n}", latent_r)
            runs.append(summarize_run(mix, n, args.n_mc, latent_r, hits, struct))
            print(f"{mix} N={n} done after {time.time() - started:.0f}s", flush=True)
        required[mix] = {a: required_n(levels, weights, a) for a in ALTERNATIVES}
        exact[mix] = {a: {str(n): dict(zip(("critical_count", "size", "power"),
                                           exact_power(levels, weights, n, a))) for n in NS}
                      for a in ALTERNATIVES}
    v1_10 = {"n1500": dict(zip(("critical_count", "size", "power"),
                               exact_power([0.10], [1.0], 1500, "absolute"))),
             "required": required_n([0.10], [1.0], "absolute")}
    result = {
        "tag": args.tag, "seed_prefix": SEED_PREFIX, "n_mc": args.n_mc, "block": BLOCK,
        "alpha": ALPHA, "ratio": RATIO, "abs_shift": ABS_SHIFT, "alternatives": list(ALTERNATIVES),
        "size_tol": SIZE_TOL, "power_target": POWER_TARGET, "power_targets": list(POWER_TARGETS),
        "iccs": list(ICCS), "caps": [_cap_name(c) for c in CAPS], "ns": list(NS),
        "scenarios": SCENARIO_NOTES,
        "price_mixes": {m: {"levels": lv.tolist(), "weights": w.tolist(), "mean": float(lv @ w),
                            "note": PRICE_NOTES[m]} for m, (lv, w) in PRICE_MIXES.items()},
        "required_n_cap1": required, "exact_power_cap1_expected_mix": exact,
        "check_v1_10_vs_07": v1_10,
        "runs": runs, "runtime_seconds": round(time.time() - started),
    }
    out = HERE / "out" / f"v2_dependence_power_{args.tag}"
    out.with_suffix(".json").write_text(json.dumps(result, indent=1) + "\n")
    out.with_suffix(".md").write_text(render(result))
    print(render(result))
    return 0


BASE = "uniform"
CAP_LABEL = {"1": "cap 1", "2": "cap 2", "3": "cap 3", "5": "cap 5", "10": "cap 10",
             "uncapped": "uncapped"}
TEST_LABEL = {"pb": "exact", "crz": "cluster z"}
MIX_SHORT = {"uniform": "uniform over (0, .15]", "low": "mostly 1-3 cents",
             "high": "in .10-.15", "v1_point": "all at .15"}


def _f(x, digits=3) -> str:
    return f"{x:.{digits}f}"


def _n(x) -> str:
    return "—" if x is None else f"{x:,}"


def _icc(x) -> str:
    if x is None:
        return "fails at 0"
    return f"all (to {ICCS[-1]:.2f})" if x == ICCS[-1] else f"{x:.2f}"


def _facts(r) -> dict:
    runs = r["runs"]
    pb1 = [c for run in runs for c in run["cells"] if c["test"] == "pb" and c["cap"] == "1"]
    crz1 = [c["size"] for run in runs for c in run["cells"]
            if c["test"] == "crz" and c["cap"] == "1" and c["icc"] == 0.0]
    power1 = {m: {n: cell(runs, m, n, "mild", 1, 0.0, "pb") for n in NS} for m in PRICE_MIXES}
    return {
        "pb1_max": max(c["size"] for c in pb1), "pb1_cells": len(pb1),
        "crz1": (min(crz1), max(crz1)),
        "crz_heavy_unc": cell(runs, BASE, 1100, "heavy", None, 0.20, "crz")["size"],
        "v1_heavy": {icc: cell(runs, BASE, 1100, "heavy", None, icc, "pb")["size"] for icc in (0.05, 0.20)},
        "tol": {(t, cap, s): tolerated_icc(runs, t, cap, s)
                for t in TESTS for cap in CAPS for s in SCENARIOS},
        "power1": power1,
        "exact": r["exact_power_cap1_expected_mix"],
        "base_reaches": {a: [n for n in NS if r["exact_power_cap1_expected_mix"][BASE][a][str(n)]["power"]
                             >= POWER_TARGET] for a in ALTERNATIVES},
        "req": {m: {a: {t: r["required_n_cap1"][m][a][t]["stable"] for t in ("80", "90")}
                    for a in ALTERNATIVES} for m in PRICE_MIXES},
    }


ALT_LABEL = {"relative": "relative (true = 0.8 × fair)",
             "absolute": "absolute (true = max(0, fair − .03))"}
DEC4_STOCK = (("fade", 2012), ("back", 703))


def _exact_power(x, mix, alt, n) -> float:
    return x["exact"][mix][alt][str(n)]["power"]


def _stock(n) -> str:
    """How an event requirement compares with the December 4 totals per arm."""
    fits = [arm for arm, total in DEC4_STOCK if n <= total]
    if len(fits) == len(DEC4_STOCK):
        return "within both arms' December 4 totals"
    if fits:
        return f"within the {fits[0]} arm's December 4 total only"
    return "above both arms' December 4 totals"


def _outcome_for(x, alt) -> str:
    req = x["req"][BASE][alt]["80"]
    hit = x["base_reaches"][alt]
    if hit:
        return (f"Under the {alt} alternative, cap 1 with N = {hit[0]:,} gives size ≤ {SIZE_TOL:.3f} for "
                f"ICC up to {ICCS[-1]:.2f} and power {_f(_exact_power(x, BASE, alt, hit[0]), 2)}; 80% "
                f"needs {_n(req)} events from as many distinct series, {_stock(req)}.")
    return (f"Under the {alt} alternative no (k, N) in this grid gives both size ≤ {SIZE_TOL:.3f} for ICC "
            f"up to {ICCS[-1]:.2f} and 80% power: cap 1 holds size but reaches "
            f"{_f(_exact_power(x, BASE, alt, NS[-1]), 2)} at N = {NS[-1]:,}, and larger caps lose size "
            f"control by ICC {ICCS[-1]:.2f} without gaining power. 80% needs {_n(req)} events from as many "
            f"distinct series per arm, {_stock(req)}.")


def _plain_outcome(x) -> str:
    return ("**Plain outcome at the baseline price mix.** "
            + " ".join(_outcome_for(x, a) for a in ALTERNATIVES)
            + " Which one applies is set by the alternative registered, not by the data. If an arm has "
            "fewer distinct series than N, the remaining choices are a lower power target stated in "
            "advance, a cap of 2 with a measured ICC bound, or waiting for new series; at cap 1, new "
            "events in series already used add nothing.")


def _recommendation(r, x) -> list:
    tol = x["tol"]
    req = x["req"]
    rel_conservative = all(req[m]["relative"][t] >= req[m]["absolute"][t]
                           for m in PRICE_MIXES for t in ("80", "90"))

    def grid_power(alt):
        return ", ".join(f"{_f(_exact_power(x, BASE, alt, n), 2)} at {n:,}" for n in NS)

    se = math.sqrt(ALPHA * (1 - ALPHA) / r["n_mc"])
    return [
        "## Recommendation", "",
        "1. **Test: the exact Poisson-binomial lower tail on a cohort capped at one event per "
        "series**, `afgauntlet.binary.series_capped_win_test(p, y, series, cap=1)` (afgauntlet 1.2.0). "
        f"In all {x['pb1_cells']} cap-1 cells (two series scenarios, five ICC values, three N, four "
        f"price mixes) its size was at most {_f(x['pb1_max'], 4)}, within Monte Carlo error of .025 "
        f"(SE about {_f(se, 4)} per cell). "
        "No two kept events share a series, so correlation inside a series cannot inflate it. "
        "It still assumes that different series are independent.",
        "2. **Not the cluster-robust z.** It rejects too often even when events are independent: at "
        f"cap 1 and ICC 0 its size was {_f(x['crz1'][0])}–{_f(x['crz1'][1])}. Wins are rare (fair "
        "rates up to .15), so its variance estimate is smallest when wins are few, which is the "
        f"rejection region. Uncapped, heavy concentration, ICC .20: {_f(x['crz_heavy_unc'])}.",
        "3. **Not the uncapped v1 test.** Under heavy concentration at N = 1,100 with baseline "
        f"prices its size was {_f(x['v1_heavy'][0.05])} at ICC .05 and {_f(x['v1_heavy'][0.20])} at ICC .20.",
        f"4. **Cap k = 1.** With the exact test, cap 2 keeps size ≤ {SIZE_TOL:.3f} up to ICC "
        f"{_icc(tol['pb', 2, 'mild'])} (mild) and {_icc(tol['pb', 2, 'heavy'])} (heavy); cap 3 up to "
        f"{_icc(tol['pb', 3, 'mild'])} and {_icc(tol['pb', 3, 'heavy'])}. ICC has not been measured, "
        "so a cap above 1 needs a measured upper bound on ICC first. A larger cap reduces the number "
        "of series needed; it does not raise power at a given N.",
        "5. **N per arm depends on which alternative is registered, and on the price mix.** At cap 1 "
        "power depends only on N, the price mix and the alternative; the table below gives exact "
        "values. At the baseline mix (uniform over (0, .15]) the relative alternative (true = 0.8 × "
        f"fair) needs {_n(req[BASE]['relative']['80'])} events for 80% and "
        f"{_n(req[BASE]['relative']['90'])} for 90% (power {grid_power('relative')}); the absolute "
        "alternative (true = max(0, fair − .03), v1's planning shift) needs "
        f"{_n(req[BASE]['absolute']['80'])} and {_n(req[BASE]['absolute']['90'])} (power "
        f"{grid_power('absolute')}). "
        + ("The relative alternative is the more conservative: below .15 it keeps the true rate closer "
           "to fair (0.8p > p − .03), so it needs at least as many events for every mix and target. "
           if rel_conservative else "Neither alternative is uniformly more conservative here. ")
        + f"The two coincide when every price is .15 ({_n(req['v1_point']['relative']['80'])} for 80%, "
        f"{_n(req['v1_point']['relative']['90'])} for 90%). The absolute alternative also makes every "
        "event priced at .03 or below a certain loser, a strong claim for 1–3 cent longshots; that is "
        "why the 1/p-weighted mix needs the fewest events under it "
        f"({_n(req['low']['absolute']['80'])}) and the most under the relative one "
        f"({_n(req['low']['relative']['80'])}). Register the N for the alternative actually registered, "
        "re-derived from the measured price mix; all_pages_supply.py reports only the median midpoint.",
        "6. **Distinct series: at least N per arm.** At cap 1 every event needs its own series. For 80% "
        f"at the baseline mix that is {_n(req[BASE]['relative']['80'])} (relative), "
        f"{_stock(req[BASE]['relative']['80'])}, or {_n(req[BASE]['absolute']['80'])} (absolute), "
        f"{_stock(req[BASE]['absolute']['80'])}. December 4 gave 2,012 fade and 703 back events "
        "before any series cap. Series were not counted on 2026-12-04. `all_pages_supply.py measure` "
        "reports `distinct_series` per arm; compare it with the required N before filing.",
        "",
        _plain_outcome(x), "",
    ]


def _setup(r) -> list:
    L = ["## Set-up", "",
         "- **Dependence.** Each series has one latent normal shock; an event wins (the adverse "
         "outcome: YES for a fade, NO for a back) iff √r·Z_series + √(1−r)·e_event < Φ⁻¹(π). "
         "Marginal win probability is exactly π: the fair price under the null; 0.8 × fair "
         "(relative) or max(0, fair − .03) (absolute) under the two alternatives. ICC = E[cov]/E[var] of two outcomes in one series with independently drawn "
         "prices, so a series of m events has design effect 1 + (m − 1)·ICC. The same r gives a "
         "slightly smaller ICC under the relative alternative (JSON `alt_icc`). Latent r by price mix "
         "(ICC .02 / .05 / .10 / .20): "
         + "; ".join(f"{m} " + " / ".join(_f(x, 3) for x in next(
             run["latent_r"] for run in r["runs"] if run["price_mix"] == m)[1:]) for m in PRICE_MIXES) + ".",
         "- **Series sizes.** " + "; ".join(f"{k}: {v}" for k, v in r["scenarios"].items())
         + ". Series enter in random order and each contributes min(size, k) events until N are "
         "admitted; N counts admitted events after the cap.",
         "- **Prices (fair adverse probability).** " + "; ".join(
             f"{m}: {p['note']}, mean {_f(p['mean'])}" for m, p in r["price_mixes"].items())
         + ". The back arm is the mirror image (fair NO probability 1 − p < .15) and uses these "
         "tables with its own, also unmeasured, mix.",
         "- **Tests**, one-sided at α = .025 for wins below fair. *Exact*: Poisson-binomial lower "
         "tail assuming independent events; uncapped it is the v1 test (a), at cap k it is "
         "`series_capped_win_test(cap=k)` (c). *Cluster z* (b): Σ_g(W_g − E_g) / √Σ_g(W_g − E_g)² "
         "against the normal quantile.",
         f"- **Replications.** {r['n_mc']:,} cohorts per (price mix, N), shared across scenarios, "
         "caps and ICC. Seeds are the first 64 bits of SHA-256 over "
         f"`{r['seed_prefix']}/<mix>/<N>/block<i>`, {r['block']:,} cohorts per block (the SEEDS.md "
         "convention). Monte Carlo SE: "
         + ", ".join(f"{_f(math.sqrt(p * (1 - p) / r['n_mc']), 4)} at {p:g}" for p in (ALPHA, 0.5, 0.8))
         + f". \"Size holds\" means empirical size ≤ {SIZE_TOL:.3f} (1.2 α).", ""]
    return L


def _structure_table(r) -> list:
    run_by_n = {run["n"]: run for run in r["runs"] if run["price_mix"] == BASE}
    head = "| Cap | " + " | ".join(f"{s} N={n:,}" for s in SCENARIOS for n in NS) + " |"
    L = ["## Distinct series after the cap", "",
         "Mean number of distinct series in the admitted cohort (mean share of the largest series).", "",
         head, "|---|" + "---:|" * (len(SCENARIOS) * len(NS))]
    for cap in r["caps"]:
        cells = [run_by_n[n]["structure"][s][cap] for s in SCENARIOS for n in NS]
        L.append(f"| {CAP_LABEL[cap]} | " + " | ".join(
            f"{c['mean_series']:,.0f} ({c['mean_max_share']:.1%})" for c in cells) + " |")
    L += ["", "Effective sample size N / (1 + ICC·(Σm²/N − 1)) at N = 1,100, Σ over series in the "
          "cohort:", "",
          "| Cap | " + " | ".join(f"{s} ICC {i:.2f}" for s in SCENARIOS for i in (0.05, 0.20)) + " |",
          "|---|" + "---:|" * (len(SCENARIOS) * 2)]
    for cap in CAPS:
        L.append(f"| {CAP_LABEL[_cap_name(cap)]} | " + " | ".join(
            f"{cell(r['runs'], BASE, 1100, s, cap, i, 'pb')['effective_n']:,.0f}"
            for s in SCENARIOS for i in (0.05, 0.20)) + " |")
    return L + [""]


def _size_tables(r) -> list:
    L = [f"## Size at α = .025 under the null (baseline prices, N = 1,100)", ""]
    for s in SCENARIOS:
        L += [f"**{s}**", "", "| Test | " + " | ".join(f"ICC {i:.2f}" for i in ICCS) + " |",
              "|---|" + "---:|" * len(ICCS)]
        for t in TESTS:
            for cap in CAPS:
                sizes = [cell(r["runs"], BASE, 1100, s, cap, i, t)["size"] for i in ICCS]
                L.append(f"| {TEST_LABEL[t]}, {CAP_LABEL[_cap_name(cap)]} | "
                         + " | ".join(f"**{_f(v)}**" if v > SIZE_TOL else _f(v) for v in sizes) + " |")
        L.append("")
    L += [f"Bold: above {SIZE_TOL:.3f}. Every N and price mix is in the JSON.", "",
          f"## Largest ICC with size ≤ {SIZE_TOL:.3f} in every N and price mix", "",
          "| Cap | " + " | ".join(f"{TEST_LABEL[t]}, {s}" for t in TESTS for s in SCENARIOS) + " |",
          "|---|" + "---:|" * (len(TESTS) * len(SCENARIOS))]
    for cap in CAPS:
        L.append(f"| {CAP_LABEL[_cap_name(cap)]} | " + " | ".join(
            _icc(tolerated_icc(r["runs"], t, cap, s)) for t in TESTS for s in SCENARIOS) + " |")
    return L + [""]


def _power_tables(r, x) -> list:
    L = ["## Power at cap 1 by alternative (exact)", "",
         "Cap 1 keeps one event per series, so with independent series power is the Poisson-binomial "
         "tail at the alternative's true rates, evaluated at the fair-null critical count. It does not "
         "depend on ICC or the series scenario. Computed exactly, without simulation, for the expected "
         "composition (N × mix weights, rounded). N for a target: the N from which power never falls "
         "below it (first N reaching it in parentheses).", "",
         "| Price mix (mean) | Alternative | " + " | ".join(f"N = {n:,}" for n in NS)
         + " | N for 80% | N for 90% |",
         "|---|---|" + "---:|" * (len(NS) + 2)]
    for m, p in r["price_mixes"].items():
        for a in ALTERNATIVES:
            req = r["required_n_cap1"][m][a]
            L.append(f"| {m} ({_f(p['mean'])}) | {a} | "
                     + " | ".join(_f(_exact_power(x, m, a, n)) for n in NS) + " | "
                     + " | ".join(f"{_n(req[t]['stable'])} ({_n(req[t]['first'])})" for t in ("80", "90"))
                     + " |")
    for a, key in zip(ALTERNATIVES, ("power", "power_absolute")):
        L += ["", f"## Simulated power at larger caps, {ALT_LABEL[a]}", "",
              "Baseline prices, N = 1,500, exact test.", "",
              "| Cap | " + " | ".join(f"{s} ICC {i:.2f}" for s in SCENARIOS for i in (0.0, 0.05, 0.20))
              + " |",
              "|---|" + "---:|" * (len(SCENARIOS) * 3)]
        for cap in CAPS:
            vals = [cell(r["runs"], BASE, 1500, s, cap, i, "pb")
                    for s in SCENARIOS for i in (0.0, 0.05, 0.20)]
            L.append(f"| {CAP_LABEL[_cap_name(cap)]} | " + " | ".join(
                _f(c[key]) + ("†" if c["size"] > SIZE_TOL else "") for c in vals) + " |")
    return L + ["", f"†: size above {SIZE_TOL:.3f} in that cell, so its rejection rate is not usable "
                "as power. Size does not depend on the alternative.", ""]


def _checks(r, x) -> list:
    e = r["exact_power_cap1_expected_mix"]["v1_point"]["relative"]["1500"]
    req = r["required_n_cap1"]["v1_point"]["relative"]
    v10 = r["check_v1_10_vs_07"]
    mc = cell(r["runs"], "v1_point", 1500, "mild", 1, 0.0, "pb")
    gaps = {a: max(abs(x["power1"][m][n][key] - _exact_power(x, m, a, n))
                   for m in PRICE_MIXES for n in NS)
            for a, key in zip(ALTERNATIVES, ("power", "power_absolute"))}
    return ["## Checks", "",
            f"- v1 design (all prices .15, N = 1,500): exact critical count ≤ {e['critical_count']}, "
            f"size {_f(e['size'], 5)}, power {_f(e['power'], 5)}; the addendum gives ≤ 197, .02194, "
            f".91646. Simulated at cap 1: size {_f(mc['size'], 4)} ± {_f(mc['size_se'], 4)}, power "
            f"{_f(mc['power'], 4)} ± {_f(mc['power_se'], 4)}.",
            f"- v1's .10 vs .07 at N = 1,500: ≤ {v10['n1500']['critical_count']}, size "
            f"{_f(v10['n1500']['size'], 5)}, power {_f(v10['n1500']['power'], 5)}; the addendum gives "
            f"≤ 127, .02438, .98685. Power stays above 80% from {_n(v10['required']['80']['stable'])} "
            f"and above 90% from {_n(v10['required']['90']['stable'])}; the Stage 3 memo gives 742 "
            "and 964.",
            f"- Exact N at .15 vs .12: 80% first {_n(req['80']['first'])}, stable from "
            f"{_n(req['80']['stable'])}; 90% first {_n(req['90']['first'])}, stable from "
            f"{_n(req['90']['stable'])}. The Stage 3 memo gives 1,031 / 1,089 and 1,374 / 1,424.",
            "- Simulated cap-1 power against exact power at the expected price mix: largest gap "
            + ", ".join(f"{_f(g, 4)} ({a})" for a, g in gaps.items()) + " across mixes and N. The "
            "expected mix fixes one critical count, while simulated cohorts vary in composition and "
            "average over the sawtooth of the discrete test, so power at the required N above can "
            "differ from simulated power by about that much.",
            "- tests/test_v2_dependence_power.py checks the DFT and truncated-convolution CDFs against "
            "`fair_win_count_probability` and each other (to 1e-12), the ICC calibration against "
            "simulated pairs and the simulated exact test against `series_capped_win_test`, and pins "
            "the v1 and memo numbers above.", ""]


def _limits(r) -> list:
    return ["## Limits", "",
            "- Different series are assumed independent. A shock shared across series (one crypto move "
            "across BTC and ETH range series, one weather system across cities, one news event) is not "
            "modelled, and cap 1 does not protect against it. Clustering on a coarser unit would cut the "
            "number of clusters further.",
            "- One dependence shape: a probit random effect with prices drawn independently inside a "
            "series. Negative dependence, such as mutually exclusive events, would make the exact test "
            "conservative rather than liberal.",
            "- At cap 1 over the whole cohort a series contributes once, so the venue's number of "
            "series bounds N. Treating series × close window as the cluster would raise the count, but "
            "only if dependence dies out between windows, which is untested.",
            "- Price mix and series sizes are assumptions, not measurements. The two alternatives "
            "bracket a wide range: relative (0.8 × fair) shrinks the effect with the price; absolute "
            "(fair − .03) keeps a 3-point effect at every price and makes events at or below .03 "
            "certain losers. A real effect may follow neither.",
            f"- The {SIZE_TOL:.3f} tolerance is a choice; the JSON has every raw size.",
            f"- Runtime {r['runtime_seconds']} s.", ""]


def render(r) -> str:
    x = _facts(r)
    L = [f"# v2 Kalshi cohort — series-level test size and power ({r['tag']})", "",
         "DRAFT input for a v2 registration. Nothing here is registered. Synthetic outcomes only; "
         "no market data or results were read. One arm is simulated; the other is its mirror image. "
         f"Generated by `power/run_v2_dependence_power.py --n-mc {r['n_mc']}`.", ""]
    return "\n".join(L + _recommendation(r, x) + _setup(r) + _structure_table(r)
                     + _size_tables(r) + _power_tables(r, x) + _checks(r, x) + _limits(r))


if __name__ == "__main__":
    raise SystemExit(main())
