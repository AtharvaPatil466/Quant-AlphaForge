"""Stage 3 MDE grid: minimum detectable true Sharpe by trial count and OOS length.

Same gate and noise model as the December equity calibration
(reports/EQUITY_CALIBRATION_2026-12-03.md): demeaned SPY daily log returns,
circular stationary blocks of mean length 21, two independent window paths per
simulation, a constant drift per target Sharpe, and a pass only if BOTH windows
have count-only DSR > 0.95 (observed skew and excess kurtosis), a 95%
stationary-bootstrap Sharpe interval with a positive lower end, and a positive
Sharpe. Draws are shared across drifts and trial counts within a window length.

This is power on noise with injected synthetic alpha. It reads no strategy
returns. It writes only power/out/mde_grid_<date>.{json,md}.

Run:  python3 power/run_mde_grid.py --spy alphaforge-vix/data/etps/spy.parquet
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
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import afgauntlet as g  # noqa: E402
from power.calibrate import _block_bootstrap_path, daily_log_returns  # noqa: E402
from reports.equity_calibration import ANN, BLOCK, N_BOOT_POWER, bootstrap_moments  # noqa: E402

TRIALS = (1, 3, 6, 10, 28)
YEARS = (5, 10, 15)
GRID = np.round(np.arange(0.0, 6.0001, 0.05), 2)
SEED = 20261231
DSR_THRESHOLD = 0.95
LEVELS = (0.5, 0.8)
REPORT_SHARPES = (0.5, 0.75, 1.0, 1.5)
# Re-runs the December equity design with this code; that report gives 4.04 at 80%.
EQUITY_CHECK = {"n_trials": 24, "windows": [501, 502], "reported_mde80": 4.04}


def simulate(noise, windows, trials, n_mc, rng):
    """Detection counts, shape (len(trials), len(GRID))."""
    noise = noise - noise.mean()
    shifts = GRID * noise.std(ddof=1) / math.sqrt(ANN)
    hits = np.zeros((len(trials), len(GRID)), dtype=int)
    for _ in range(n_mc):
        passes = np.ones(hits.shape, dtype=bool)
        for n in windows:
            path = _block_bootstrap_path(noise, n, BLOCK, rng)
            means, stds = bootstrap_moments(path, N_BOOT_POWER, rng)
            ci_lo = np.quantile((means[:, None] + shifts) / stds[:, None], 0.025, axis=0)
            obs = (path.mean() + shifts) / path.std(ddof=1) * math.sqrt(ANN)
            skew, kurt = g.sample_skewness(path), g.sample_excess_kurtosis(path)
            for i, k in enumerate(trials):
                dsr = np.array([g.deflated_sharpe_ratio(s, k, n, skew, kurt) for s in obs])
                passes[i] &= (ci_lo > 0) & (dsr > DSR_THRESHOLD) & (obs > 0)
        hits += passes
    return hits


def mde(rates, level):
    """Interpolated smallest grid Sharpe reaching `level`; NaN if never reached."""
    if not np.all(np.diff(rates) >= 0):
        raise ValueError("power curve is not monotone in Sharpe")
    if rates[-1] < level:
        return float("nan")
    return float(np.interp(level, rates, GRID))


def summarize(hits, n_mc, trials):
    rows = []
    for k, counts in zip(trials, hits):
        rates = counts / n_mc
        row = {"n_trials": k, "power": rates.round(5).tolist(),
               "power_at": {f"{s:g}": float(rates[np.isclose(GRID, s)][0]) for s in REPORT_SHARPES}}
        for level in LEVELS:
            se = math.sqrt(level * (1 - level) / n_mc)
            row[f"mde{int(level * 100)}"] = mde(rates, level)
            # Sharpe range over which the true curve could cross `level` (±2 binomial SE).
            row[f"mde{int(level * 100)}_mc_band"] = [mde(rates, level - 2 * se), mde(rates, level + 2 * se)]
        rows.append(row)
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--spy", type=Path, required=True, help="SPY parquet with adj_close or close")
    parser.add_argument("--n-mc", type=int, default=10000)
    parser.add_argument("--tag", default="2026-12-31")
    args = parser.parse_args(argv)
    frame = pd.read_parquet(args.spy)
    noise = daily_log_returns(frame["adj_close" if "adj_close" in frame else "close"].to_numpy())
    rng = np.random.default_rng(SEED)
    started = time.time()
    configs = []
    for years in YEARS:
        n = years * int(ANN)
        hits = simulate(noise, [n, n], TRIALS, args.n_mc, rng)
        configs.append({"years_per_half": years, "n_obs_per_half": n,
                        "trials": summarize(hits, args.n_mc, TRIALS)})
        print(f"{years}y done after {time.time() - started:.0f}s", flush=True)
    check = simulate(noise, EQUITY_CHECK["windows"], [EQUITY_CHECK["n_trials"]], args.n_mc, rng)
    result = {
        "noise": {"source": "SPY daily log returns (adj_close)", "days": int(noise.size),
                  "years": round(noise.size / ANN, 1),
                  "sha256": hashlib.sha256(args.spy.read_bytes()).hexdigest()},
        "seed": SEED, "n_mc": args.n_mc, "n_boot": N_BOOT_POWER, "block": BLOCK,
        "dsr_threshold": DSR_THRESHOLD, "grid": GRID.tolist(), "configs": configs,
        "equity_check": {**EQUITY_CHECK, **summarize(check, args.n_mc, [EQUITY_CHECK["n_trials"]])[0]},
        "runtime_seconds": round(time.time() - started),
    }
    out = HERE / "out" / f"mde_grid_{args.tag}"
    out.with_suffix(".json").write_text(json.dumps(result, indent=2, allow_nan=True) + "\n")
    out.with_suffix(".md").write_text(render(result))
    print(render(result))
    return 0


def _fmt(x):
    return f">{GRID[-1]:g}" if math.isnan(x) else f"{x:.2f}"


def _band(b):
    return f"{_fmt(b[0])}–{_fmt(b[1])}"


def render(r):
    years = [c["years_per_half"] for c in r["configs"]]
    head = "| Trials | " + " | ".join(f"{y}y halves ({y * 252}d each)" for y in years) + " |"
    rule = "|---:|" + "---:|" * len(years)
    L = [
        f"# MDE grid — trials × OOS length ({r['n_mc']} simulations per cell)",
        "",
        "Power on noise with injected synthetic alpha; no strategy returns are read.",
        f"Noise: {r['noise']['days']:,} demeaned SPY daily log returns "
        f"({r['noise']['years']} years, SHA-256 `{r['noise']['sha256'][:12]}…`), circular stationary",
        f"blocks of mean length {r['block']}. Gate in BOTH halves: count-only DSR > {r['dsr_threshold']}",
        f"with observed skew and excess kurtosis, 95% stationary-bootstrap Sharpe interval",
        f"({r['n_boot']} resamples) with lower end > 0, and positive Sharpe. Same gate and noise",
        "model as the [December equity calibration](../../reports/EQUITY_CALIBRATION_2026-12-03.md).",
        "",
    ]
    for level in (80, 50):
        L += [f"## Minimum detectable true annualized Sharpe at {level}% power", "", head, rule]
        for i, k in enumerate(TRIALS):
            cells = [c["trials"][i] for c in r["configs"]]
            L.append(f"| {k} | " + " | ".join(
                f"**{_fmt(t[f'mde{level}'])}** ({_band(t[f'mde{level}_mc_band'])})" for t in cells) + " |")
        L.append("")
    L += ["Parentheses: Sharpe range where the curve crosses the power level ±2 binomial "
          f"standard errors (±{2 * math.sqrt(.16 / r['n_mc']) * 100:.1f} percentage points at 80%). "
          f"Grid step {r['grid'][1] - r['grid'][0]:.2f}, linear interpolation.", "",
          "## Power at selected true Sharpes", "",
          "| Trials | Halves | " + " | ".join(f"SR {s:g}" for s in REPORT_SHARPES) + " |",
          "|---:|---:|" + "---:|" * len(REPORT_SHARPES)]
    for i, k in enumerate(TRIALS):
        for c in r["configs"]:
            pa = c["trials"][i]["power_at"]
            L.append(f"| {k} | {c['years_per_half']}y | "
                     + " | ".join(f"{pa[f'{s:g}']:.3f}" for s in REPORT_SHARPES) + " |")
    e = r["equity_check"]
    L += ["", "## Checks", "",
          f"- Equity design re-run with this code ({e['n_trials']} trials, {e['windows'][0]}/"
          f"{e['windows'][1]}-day halves): MDE@80% **{_fmt(e['mde80'])}** "
          f"(band {_band(e['mde80_mc_band'])}); the December report gives {e['reported_mde80']}.",
          "- [mde_calibration.md](mde_calibration.md) (older per-point draws, 300 simulations, "
          "two-sided interval) gives 0.93 for 1 trial/10y, 2.40 for 28 trials/5y and 1.66 for 28 trials/10y.",
          "",
          "## Limits", "",
          f"- The noise pool is {r['noise']['years']} years. A 15-year half resamples about "
          f"{15 * 252 / r['noise']['days']:.0%} of it, and both halves resample the same history,",
          "  so they are not two disjoint market regimes.",
          f"- Mean block length {r['block']} days keeps dependence up to about a month. Volatility regimes "
          "lasting longer are broken up, which",
          "  likely makes long halves look more stable than real ones; treat 15-year cells as optimistic.",
          "- Constant drift on SPY-like noise. Real strategies have time-varying edge, costs and their own tails.",
          f"- Runtime {r['runtime_seconds']} s.", ""]
    return "\n".join(L)


if __name__ == "__main__":
    raise SystemExit(main())
