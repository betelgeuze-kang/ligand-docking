"""Regression tests for the frozen M55 transcript and squashed W2 source binding."""

from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "benchmarks/docking_search_v2"))
import step11_w2_archive as archive  # noqa: E402


def test_frozen_transcript_is_byte_exact(tmp_path):
    data = archive.transcript(ROOT).read_bytes()
    assert len(data) == 6891
    target = tmp_path / archive.FIXTURE
    target.parent.mkdir(parents=True)
    with pytest.raises(ValueError, match="missing or modified"):
        archive.transcript(tmp_path)
    target.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
    with pytest.raises(ValueError, match="missing or modified"):
        archive.transcript(tmp_path)


def test_linear_checkout_requires_exact_archived_tree_and_protocol(
    tmp_path, monkeypatch
):
    def git(*args):
        return (
            subprocess.check_output(
                [
                    "git",
                    "-c",
                    "user.name=Audit",
                    "-c",
                    "user.email=audit@example.invalid",
                    "-c",
                    "commit.gpgsign=false",
                    *args,
                ],
                cwd=tmp_path,
            )
            .decode()
            .strip()
        )

    git("init", "-q")
    panel = tmp_path / archive.M55
    panel.mkdir(parents=True)
    (panel / "protocol").write_text("frozen")
    git("add", ".")
    git("commit", "-qm", "protocol")
    protocol = git("rev-parse", "HEAD")
    (panel / archive.TRANSCRIPT).write_bytes(archive.transcript(ROOT).read_bytes())
    git("add", "-f", ".")
    git("commit", "-qm", "result")
    source = git("rev-parse", "HEAD")
    monkeypatch.setattr(archive, "SOURCE", source)

    fixture = tmp_path / archive.FIXTURE
    fixture.parent.mkdir(parents=True)
    (panel / archive.TRANSCRIPT).rename(fixture)
    git("add", "-Af", ".")
    linear = git("commit-tree", git("write-tree"), "-m", "squash")
    git("update-ref", "HEAD", linear)
    assert archive.source_tip(tmp_path, panel, protocol) == source
    fixture.write_bytes(b"changed")
    git("commit", "-qam", "changed fixture")
    with pytest.raises(ValueError, match="differs"):
        archive.source_tip(tmp_path, panel, protocol)
    with pytest.raises(ValueError, match="not in frozen"):
        archive.source_tip(
            tmp_path, panel, git("commit-tree", git("write-tree"), "-m", "other")
        )


def test_restore_rejects_conflicts_and_corrupt_payloads(tmp_path):
    import gzip

    directory = tmp_path / archive.PANEL
    directory.mkdir(parents=True)
    for name in archive.TABLES:
        packed = name + ".gz"
        (directory / packed).write_bytes((ROOT / archive.PANEL / packed).read_bytes())
    archive.restore_tables(tmp_path)
    archive.restore_tables(tmp_path)
    table = directory / next(iter(archive.TABLES))
    table.write_bytes(b"local")
    with pytest.raises(ValueError, match="conflicting local"):
        archive.restore_tables(tmp_path)
    assert table.read_bytes() == b"local"
    table.with_suffix(".tsv.gz").write_bytes(gzip.compress(b"changed"))
    with pytest.raises(ValueError, match="invalid table"):
        archive.restore_tables(tmp_path)
