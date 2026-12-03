"""Diff rebuilt research artifacts against committed reference JSONs.

Called from the `research-ci.yml` workflow after the rebuild step. Exits 0
only if every pair exists and matches; 1 on any drift; 2 if a rebuilt or
reference artifact is missing (a missing artifact is a failure, never a skip).

Match rules: numbers within `max(1e-6, 1e-3 * abs(ref))` (absorbs BLAS /
float-order differences between machines; NaN matches only NaN); strings,
bools and nulls exactly; dict key sets and list lengths must be identical.

References live in .github/ci-reference/; what each one covers (and does
not) is documented on the `headline-metrics-diff` job in research-ci.yml.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any, List, Tuple

ROOT = Path(__file__).resolve().parents[2]
REF_DIR = ROOT / ".github" / "ci-reference"

# (rebuilt artifact, committed reference)
PAIRS: List[Tuple[Path, Path]] = [
    (
        ROOT / "alphaforge-python/research/out/factor_study_results.json",
        REF_DIR / "factor_study_results.pinned_input.json",
    ),
    (
        ROOT / "alphaforge-marl/research/out/marl_rigor_metrics.json",
        REF_DIR / "marl_rigor_metrics.json",
    ),
]


def _is_number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _numbers_match(new: float, ref: float) -> bool:
    if math.isnan(ref) or math.isnan(new):
        return math.isnan(ref) and math.isnan(new)
    return new == ref or abs(new - ref) <= max(1e-6, 1e-3 * abs(ref))


def diff_tree(new: Any, ref: Any, path: str = "$") -> List[str]:
    if _is_number(new) and _is_number(ref):
        return [] if _numbers_match(new, ref) else [f"DRIFT {path}: {ref} -> {new}"]
    if isinstance(ref, dict) and isinstance(new, dict):
        drifts = []
        if set(ref) != set(new):
            drifts.append(
                f"KEYS {path}: missing={sorted(set(ref) - set(new))} "
                f"extra={sorted(set(new) - set(ref))}"
            )
        for k in sorted(set(ref) & set(new)):
            drifts += diff_tree(new[k], ref[k], f"{path}.{k}")
        return drifts
    if isinstance(ref, list) and isinstance(new, list):
        if len(ref) != len(new):
            return [f"LENGTH {path}: {len(ref)} -> {len(new)}"]
        drifts = []
        for i, (n, r) in enumerate(zip(new, ref)):
            drifts += diff_tree(n, r, f"{path}[{i}]")
        return drifts
    return [] if new == ref else [f"DRIFT {path}: {ref!r} -> {new!r}"]


def main() -> int:
    missing = [str(p) for pair in PAIRS for p in pair if not p.exists()]
    if missing:
        for p in missing:
            print(f"MISSING {p}")
        return 2
    all_drifts: List[str] = []
    for rebuilt, reference in PAIRS:
        drifts = diff_tree(json.loads(rebuilt.read_text()), json.loads(reference.read_text()))
        print(f"{'FAIL' if drifts else 'OK  '} {rebuilt.relative_to(ROOT)} vs {reference.relative_to(ROOT)}")
        for d in drifts:
            print(f"  {d}")
        all_drifts += drifts
    return 1 if all_drifts else 0


if __name__ == "__main__":
    sys.exit(main())
