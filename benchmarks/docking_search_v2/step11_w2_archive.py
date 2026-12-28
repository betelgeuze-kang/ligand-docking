"""Verify the frozen W2 evidence across a linear main and its source history."""

import hashlib
import subprocess
from pathlib import Path

SOURCE = "2aae6473d1946b2a54558c3c481135b2454960b3"
TRANSCRIPT = "p0_verification_run.log"
FIXTURE = Path("tests/fixtures/step11_m55") / TRANSCRIPT
DIGEST = "e7988ee34a42db2aab05b2d8e8ee583dc2019ec268ca16f701d0972578de6660"
M55 = Path("benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w2")


def transcript(root: Path) -> Path:
    """Keep the original 6,891-byte regression fixture and its logical manifest name."""
    path = root / FIXTURE
    if (
        path.is_symlink()
        or not path.is_file()
        or hashlib.sha256(path.read_bytes()).hexdigest() != DIGEST
    ):
        raise ValueError("missing or modified frozen M55 transcript fixture")
    return path


def source_tip(root: Path, evidence_dir: Path, protocol: str) -> str:
    """Check protocol ancestry directly or via an identical, pinned source tree.

    A squash does not preserve parents. In that case require the original
    protocol-to-submission history AND matching Git modes, names and blob IDs
    for the entire submitted panel, including the relocated test fixture.
    """
    prefix = ["git", "-C", str(root)]
    direct = subprocess.run(
        [*prefix, "merge-base", "--is-ancestor", protocol, "HEAD"], capture_output=True
    )
    if direct.returncode == 0:
        return "HEAD"
    if direct.returncode != 1:
        raise ValueError(f"cannot resolve protocol history for {protocol}")
    rel = evidence_dir.relative_to(root)
    if rel not in {
        M55,
        M55.parent.parent / "step11_stage2_5_6/w2",
        M55.parent.parent / "step11_stage2_5_8/w2",
    }:
        raise ValueError("unexpected W2 evidence root")

    def tree(ref: str, path: Path) -> dict[str, bytes]:
        records = subprocess.check_output(
            [*prefix, "ls-tree", "-rz", ref, "--", path.as_posix()]
        )
        return {
            name.decode(): meta
            for row in records.split(b"\0")
            if row
            for meta, name in [row.split(b"\t", 1)]
        }

    if subprocess.run(
        [*prefix, "merge-base", "--is-ancestor", protocol, SOURCE], capture_output=True
    ).returncode:
        raise ValueError("protocol not in frozen W2 source history")
    original, current = tree(SOURCE, rel), tree("HEAD", rel)
    if rel == M55:
        fixture = tree("HEAD", FIXTURE)
        old_name = (M55 / TRANSCRIPT).as_posix()
        if old_name in current or FIXTURE.as_posix() not in fixture:
            raise ValueError("invalid M55 transcript layout")
        current[old_name] = fixture[FIXTURE.as_posix()]
    if not original or current != original:
        raise ValueError("squashed W2 evidence differs from pinned source")
    return SOURCE


PANEL = M55.parent.parent / "step11_stage2_5_1/w2"
TABLES = {
    "alternative_hit_results.tsv": (
        4946312, "54746f3c60a45f5768b1432e4635ec2c261246a97a07e2708036703144962adc"
    ),
    "alternative_reference_alt_results.tsv": (
        3796614, "9df1ae07dbf4b9aef546630e9a83b44f0236b3408b9d8c33898b113d36e8ce5a"
    ),
}


def restore_tables(root: Path) -> None:
    """Restore ignored inputs for the frozen scripts, never replacing existing files."""
    import gzip
    import os
    import tempfile

    directory = root / PANEL
    if directory.resolve() != root.resolve() / PANEL:
        raise ValueError("unexpected W2 panel path")
    for name, (size, digest) in TABLES.items():
        target = directory / name
        packed = directory / (name + ".gz")
        if packed.is_symlink() or not packed.is_file():
            raise ValueError(f"invalid archive: {packed}")
        with gzip.open(packed, "rb") as source:
            data = source.read(size + 1)
        if len(data) != size or hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(f"invalid table in {packed}")
        if not target.exists():
            with tempfile.NamedTemporaryFile(dir=directory) as temp:
                temp.write(data)
                temp.flush()
                try:
                    os.link(temp.name, target)
                except FileExistsError:
                    pass  # A concurrent test session may have restored it.
        if (target.is_symlink() or not target.is_file()
                or target.stat().st_size != size or target.read_bytes() != data):
            raise ValueError(f"conflicting local table: {target}")


if __name__ == "__main__":
    restore_tables(Path(__file__).resolve().parents[2])
