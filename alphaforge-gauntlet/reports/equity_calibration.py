"""Retrospective equity gate calibration. See EQUITY_CALIBRATION_2026-12-03.md."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
import sys
import zipfile
from itertools import product
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import afgauntlet as g
from power.calibrate import _block_bootstrap_path

ANN = 252
BLOCK = 21
SEED = 20261203
GRID = np.array([0, 0.5, 1, 1.5, 2, 2.5, 3, 3.25, 3.5, 3.75, 4, 4.25, 4.5, 5, 5.5])
N_MC = 600
N_BOOT_POWER = 300


def french_daily(path, columns):
    with zipfile.ZipFile(path) as archive:
        (name,) = archive.namelist()
        lines = archive.read(name).decode("latin1").splitlines()
    # French files contain a prose header, a date-keyed CSV table, and a footer.
    rows = [s for s in lines if s[:8].isdigit() and s[8:9] == ","]
    header = next(s for s in lines if s.startswith(","))
    frame = pd.read_csv(io.StringIO("\n".join([header, *rows])), index_col=0)
    frame.columns = frame.columns.str.strip()
    frame.index = pd.to_datetime(frame.index.astype(str), format="%Y%m%d")
    if frame.index.has_duplicates or not frame.index.is_monotonic_increasing:
        raise ValueError(f"Dates out of order or duplicated in {path}")
    return frame[columns].replace([-99.99, -999], np.nan) / 100


def empirical_dsr(sr, n, trials, declared_count):
    """Historical Gaussian-moment denominator. Hold N fixed to isolate dispersion."""
    sd = np.std(trials, ddof=1)
    benchmark = sd * g.expected_max_sharpe(declared_count)
    se = math.sqrt((ANN + sr * sr / 2) / (n - 1))
    return NormalDist().cdf((sr - benchmark) / se)


def audit(snapshot):
    panel = snapshot["panel_residual_sharpes"]
    phase4 = panel + list(snapshot["portfolio_grid_maxima"].values())
    mixed = phase4 + list(snapshot["combination_full_period_sharpes"].values())
    oos = snapshot["oos"]
    rows = []
    for phase, tests in oos.items():
        full = mixed if phase == "phase5" else phase4
        for name, windows in tests.items():
            for window, record in windows.items():
                sr, n = record["sharpe"], record["n_days"]
                peers = [test[window]["sharpe"] for test in oos["phase4"].values()]
                if phase == "phase5":
                    peers.extend(
                        test[window]["sharpe"] for test in oos["phase5"].values()
                    )
                archived = record["dsr"]
                replicated = g.deflated_sharpe_ratio_from_trials(sr, n, full)
                assert abs(replicated - archived) < 1e-8
                rows.append(
                    dict(
                        phase=phase,
                        name=name,
                        window=window,
                        sr=sr,
                        n=n,
                        ci_excludes_zero=record["ci_excludes_zero"],
                        legacy=archived,
                        canonical_empirical=replicated,
                        canonical_count=g.deflated_sharpe_ratio(sr, len(full), n),
                        panel_only=empirical_dsr(sr, n, panel, len(full)),
                        panel_plus_grids=empirical_dsr(sr, n, phase4, len(full)),
                        same_window_alpha=empirical_dsr(sr, n, peers, len(full)),
                    )
                )
    # Apply the measured cross-trial dispersions to all 96 original scenarios.
    flips = {}
    for key, family in [
        ("panel_only", panel),
        ("panel_plus_grids", phase4),
        ("mixed", mixed),
    ]:
        count = 0
        for sr, trials, n in product(
            [0, 0.25, 0.5, 0.75, 1, 1.5, 2, 3], [10, 28, 56], [252, 504, 1260, 2520]
        ):
            ref = g.deflated_sharpe_ratio(sr, trials, n)
            count += int((ref > 0.95) != (empirical_dsr(sr, n, family, trials) > 0.95))
        flips[key] = count
    return mixed, {
        "dispersion": {
            k: np.std(v, ddof=1)
            for k, v in [
                ("panel_only", panel),
                ("panel_plus_grids", phase4),
                ("mixed", mixed),
            ]
        },
        "grid_flips_vs_analytic_of_96": flips,
        "historical_rows": rows,
    }


def bootstrap_moments(r, reps, rng):
    """Stationary-bootstrap mean/std pairs in bounded-memory batches."""
    n = len(r)
    steps = np.arange(n)
    means, stds = [], []
    for first in range(0, reps, 64):
        shape = (min(64, reps - first), n)
        restart = rng.random(shape) < 1 / BLOCK
        restart[:, 0] = True
        # Each geometric block starts at an independent uniform circular index.
        last = np.maximum.accumulate(np.where(restart, steps, 0), axis=1)
        origins = rng.integers(n, size=shape)
        idx = (np.take_along_axis(origins, last, axis=1) + steps - last) % n
        sample = r[idx]
        means.extend(sample.mean(axis=1))
        stds.extend(sample.std(axis=1, ddof=1))
    return np.asarray(means), np.asarray(stds)


def positive_control(frame, trials):
    periods = {
        "equity_dates": [("2022", "2023"), ("2024", "2025")],
        "long_history": [("1964", "1994"), ("1995", "2025")],
    }
    results = {}
    for config, windows in periods.items():
        results[config] = {}
        for name, col in frame.items():
            pair = []
            for ix, (start, end) in enumerate(windows):
                r = col.loc[start:end].dropna().to_numpy()
                means, stds = bootstrap_moments(
                    r, 2000, np.random.default_rng(SEED + ix)
                )
                ci = np.quantile(means / stds * math.sqrt(ANN), [0.025, 0.975])
                sr = g.annualized_sharpe(r)
                pair.append(
                    dict(
                        n=len(r),
                        dates=[start, end],
                        sr=sr,
                        ci=ci.tolist(),
                        canonical=g.gate_deflated_sharpe(r, len(trials)).value,
                        historical=g.deflated_sharpe_ratio_from_trials(
                            sr * math.sqrt(len(r) / (len(r) - 1)), len(r), trials
                        ),
                    )
                )
            results[config][name] = {
                "windows": pair,
                **{
                    method: all(
                        w["sr"] > 0 and w["ci"][0] > 0 and w[method] > 0.95
                        for w in pair
                    )
                    for method in ["canonical", "historical"]
                },
            }
    return results


def power(noise, trials, window_sizes):
    """Use the same independent pair of noise paths across all injected drifts."""
    rng = np.random.default_rng(SEED)
    noise = noise - np.mean(noise)
    shifts = GRID * np.std(noise, ddof=1) / math.sqrt(ANN)
    hits = {k: np.zeros(len(GRID), dtype=int) for k in ("canonical", "historical")}
    for _ in range(N_MC):
        passes = {k: np.ones(len(GRID), dtype=bool) for k in hits}
        for n in window_sizes:
            path = _block_bootstrap_path(noise, n, BLOCK, rng)
            means, stds = bootstrap_moments(path, N_BOOT_POWER, rng)
            # Adding constant drift preserves sample volatility and central moments.
            ci_lo = np.quantile(
                (means[:, None] + shifts) / stds[:, None], 0.025, axis=0
            )
            obs = (path.mean() + shifts) / path.std(ddof=1) * math.sqrt(ANN)
            skew, kurt = g.sample_skewness(path), g.sample_excess_kurtosis(path)
            canonical = np.array(
                [g.deflated_sharpe_ratio(s, len(trials), n, skew, kurt) for s in obs]
            )
            historical_obs = obs * math.sqrt(n / (n - 1))
            historical = np.array(
                [empirical_dsr(s, n, trials, len(trials)) for s in historical_obs]
            )
            for key, dsr in [("canonical", canonical), ("historical", historical)]:
                passes[key] &= (ci_lo > 0) & (dsr > 0.95) & (obs > 0)
        for k in hits:
            hits[k] += passes[k]
    out = {
        "seed": SEED,
        "n_mc": N_MC,
        "n_boot": N_BOOT_POWER,
        "n": window_sizes,
        "block": BLOCK,
        "n_trials": len(trials),
        "grid": GRID.tolist(),
    }
    for key, counts in hits.items():
        rates = counts / N_MC
        assert np.all(np.diff(rates) >= 0) and rates[-1] >= 0.8
        out[key] = {
            "power": rates.tolist(),
            **{
                f"mde{percent}": float(np.interp(percent / 100, rates, GRID))
                for percent in (50, 80)
            },
        }
    return out


def corrected_dsr():
    snapshot = json.loads((HERE / "equity_2026_12_gate_moments.json").read_text())
    return [
        {
            **row,
            "canonical_count": g.deflated_sharpe_ratio(
                row["sharpe"],
                snapshot["n_trials"],
                row["n"],
                row["skew"],
                row["excess_kurtosis"],
            ),
        }
        for row in snapshot["windows"]
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ff5_zip", type=Path)
    parser.add_argument("mom_zip", type=Path)
    parser.add_argument("spy_parquet", type=Path)
    parser.add_argument(
        "--output",
        type=Path,
        default=HERE / "out" / "equity_calibration_2026-12-03.json",
    )
    args = parser.parse_args()
    ff5 = french_daily(args.ff5_zip, ["Mkt-RF", "SMB", "HML", "RMW", "CMA"])
    frame = ff5.join(french_daily(args.mom_zip, ["Mom"]), how="inner")
    snapshot = json.loads((HERE / "equity_2026_05_gate_inputs.json").read_text())
    trials, audit_data = audit(snapshot)
    spy = pd.read_parquet(args.spy_parquet)
    price = spy["adj_close"] if "adj_close" in spy else spy["close"]
    noise = np.diff(np.log(price.to_numpy()))
    assert np.isfinite(noise).all()
    sizes = [v["n_days"] for v in snapshot["oos"]["phase5"]["MV"].values()]
    result = {
        "sources": {
            key: hashlib.sha256(path.read_bytes()).hexdigest()
            for key, path in [
                ("ff5_zip", args.ff5_zip),
                ("mom_zip", args.mom_zip),
                ("spy", args.spy_parquet),
            ]
        },
        "noise_days": len(noise),
        "audit": audit_data,
        "corrected_phase5": corrected_dsr(),
        "positive_controls": positive_control(frame, trials),
        "mde": power(noise, trials, sizes),
    }
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")


if __name__ == "__main__":
    main()
