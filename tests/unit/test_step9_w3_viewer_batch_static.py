"""Step 9 Wave A W3 unit checks for batch table viewer static assets."""
from __future__ import annotations

from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[2]
VIEWER = ROOT / "viewer"


def test_batch_table_js_syntax_and_no_innerhtml_or_localstorage():
    bridge = (VIEWER / "commercial_bridge.js").read_text(encoding="utf-8")
    index = (VIEWER / "index.html").read_text(encoding="utf-8")
    assert "innerHTML" not in bridge
    assert "localStorage" not in bridge.lower()
    assert "localStorage" not in index.lower()
    node = shutil.which("node")
    if node:
        completed = subprocess.run(
            [node, "--check", str(VIEWER / "commercial_bridge.js")],
            capture_output=True,
            text=True,
            check=False,
        )
        assert completed.returncode == 0, completed.stderr


def test_batch_table_stereoisomer_and_charge_helper_rules():
    bridge = (VIEWER / "commercial_bridge.js").read_text(encoding="utf-8")
    assert "stereoisomer_count" in bridge
    assert "stereo_warnings" in bridge
    assert "formal_charge" in bridge
    assert "input_smiles" in bridge
    assert "prepared_ligand.sdf" in bridge
