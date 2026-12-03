"""fetch_snapshots: download extracts only manifest members and checksums gate them."""

from __future__ import annotations

import hashlib
import tarfile

from data.market.pit import fetch_snapshots as fs


def test_download_restores_listed_files_and_rejects_corruption(tmp_path):
    src = tmp_path / "src"
    (src / "snapshots").mkdir(parents=True)
    (src / "snapshots" / "1.json").write_text('{"revid": 1}')
    (src / "extra.txt").write_text("not in manifest")
    archive = tmp_path / "pit_snapshots.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        tar.add(src / "snapshots", arcname="snapshots")
        tar.add(src / "extra.txt", arcname="extra.txt")
    digest = hashlib.sha256(b'{"revid": 1}').hexdigest()
    manifest = tmp_path / "snapshots.sha256"
    manifest.write_text(f"{digest}  snapshots/1.json\n")
    expected = fs.read_manifest(manifest)
    dest = tmp_path / "dest"
    dest.mkdir()

    assert fs.find_bad(expected, dest) == ["snapshots/1.json"]
    fs.download(archive.as_uri(), expected, dest)
    assert fs.find_bad(expected, dest) == []
    assert not (dest / "extra.txt").exists()

    (dest / "snapshots" / "1.json").write_text("tampered")
    assert fs.find_bad(expected, dest) == ["snapshots/1.json"]
