"""Bootstrap CIs must not depend on Python's per-process string-hash salt.

factor_study and capacity_study used to seed their bootstraps with
abs(hash(label)). str hashing is salted per interpreter, so every run drew
different CIs. Each run below is a fresh interpreter with a different
PYTHONHASHSEED, through the real call sites; the CIs must match exactly.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SCRIPT = r"""
import json, time
import numpy as np, pandas as pd
from research import capacity_study, factor_study as fs

rng = np.random.default_rng(0)
idx = pd.bdate_range("2020-01-01", periods=400)
cols = [f"T{i}" for i in range(15)]
returns = pd.DataFrame(rng.normal(3e-4, 0.015, (400, 15)), index=idx, columns=cols)
signal = pd.DataFrame(rng.normal(size=(400, 15)), index=idx, columns=cols)
ref = pd.DataFrame(rng.normal(0, 0.01, (400, 6)), index=idx,
                   columns=["MKT", "SMB", "HML", "RMW", "CMA", "UMD"])

res, net, _ = fs._run_variant("neutral", {"Signal": signal}, returns,
                              fs.build_forward_returns(returns), time.time(), ref)
alpha = res["Signal"]["ff5_alpha"]
print(json.dumps({
    "net": res["Signal"]["net"]["sharpe_bootstrap"],
    "alpha": [alpha["residual_sharpe_ci_lo"], alpha["residual_sharpe_ci_hi"]],
    "regimes": capacity_study.regime_conditional_sharpe(net["Signal"], returns.mean(axis=1)),
}, sort_keys=True))
"""


def _run(hash_salt: str) -> dict:
    env = {**os.environ, "PYTHONHASHSEED": hash_salt}
    proc = subprocess.run([sys.executable, "-c", SCRIPT], cwd=ROOT, env=env,
                          capture_output=True, text=True, check=True)
    return json.loads(proc.stdout.strip().splitlines()[-1])  # last line; progress prints precede it


def test_bootstrap_cis_identical_across_processes():
    first, second = _run("1"), _run("2")
    assert first == second
    assert first["net"]["ci_lo"] < first["net"]["ci_hi"]
    assert first["alpha"][0] < first["alpha"][1]
    assert all(r["sharpe_ci_lo"] < r["sharpe_ci_hi"] for r in first["regimes"].values())
