"""Restore artifacts/snapshots/ (1,118 cached Wikipedia revisions, ~195 MB).

The snapshots are not tracked in git (too large for the repo). They are
published once as a tarball and verified on download against the committed
manifest artifacts/snapshots.sha256 (sha256sum format, so
`cd artifacts && shasum -a 256 -c snapshots.sha256` works too).

Only the Phase 1 rebuild scripts (session4_validate, a sector-map refresh)
read the snapshots; the test suite and the tracked _sector_map.json do not.

One-time publish (maintainer, from alphaforge-python/data/market/pit/):
    tar -czf pit_snapshots.tar.gz -C artifacts snapshots
    gh release create pit-snapshots-v1 pit_snapshots.tar.gz

Restore (stdlib only; run from alphaforge-python/):
    export PIT_SNAPSHOTS_URL=https://github.com/<owner>/<repo>/releases/download/pit-snapshots-v1/pit_snapshots.tar.gz
    python data/market/pit/fetch_snapshots.py            # download if needed, then verify
    python data/market/pit/fetch_snapshots.py --verify   # verify local files only

Without the tarball, fetch_content.fetch_all_candidate_wikitext() re-fetches
the same revisions from the Wikipedia API (revision content is fixed by revid).
"""

from __future__ import annotations

import argparse
import hashlib
import os
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

ARTIFACTS = Path(__file__).resolve().parent / "artifacts"
MANIFEST = ARTIFACTS / "snapshots.sha256"
URL_ENV = "PIT_SNAPSHOTS_URL"


def read_manifest(manifest: Path = MANIFEST) -> dict[str, str]:
    """Map relative path (e.g. 'snapshots/123.json') -> expected sha256 hex."""
    entries: dict[str, str] = {}
    for line in manifest.read_text().splitlines():
        digest, name = line.split(maxsplit=1)
        entries[name.lstrip("*")] = digest
    return entries


def find_bad(expected: dict[str, str], root: Path = ARTIFACTS) -> list[str]:
    """Manifest entries that are missing under ``root`` or fail their checksum."""
    return [
        name for name, digest in expected.items()
        if not (root / name).is_file()
        or hashlib.sha256((root / name).read_bytes()).hexdigest() != digest
    ]


def download(url: str, expected: dict[str, str], root: Path = ARTIFACTS) -> None:
    """Fetch the tarball and extract only the members the manifest names."""
    with tempfile.TemporaryDirectory() as tmp:
        archive = Path(tmp) / "pit_snapshots.tar.gz"
        urllib.request.urlretrieve(url, archive)
        with tarfile.open(archive) as tar:
            members = [m for m in tar.getmembers() if m.isfile() and m.name in expected]
            tar.extractall(root, members=members, filter="data")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--verify", action="store_true",
                        help="only check local files against the manifest")
    parser.add_argument("--url", default=os.environ.get(URL_ENV),
                        help=f"tarball URL (default: ${URL_ENV})")
    args = parser.parse_args(argv)

    expected = read_manifest()
    if not args.verify and find_bad(expected):
        if not args.url:
            parser.error(f"set {URL_ENV} or pass --url")
        download(args.url, expected)

    bad = find_bad(expected)
    if bad:
        print(f"FAIL: {len(bad)}/{len(expected)} snapshot files missing or corrupt "
              f"(first: {bad[:3]})", file=sys.stderr)
        return 1
    print(f"OK: {len(expected)} snapshot files verified against {MANIFEST.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
