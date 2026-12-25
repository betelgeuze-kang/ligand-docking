"""Step 9 Wave C W3: viewer physics metadata badges/toggles integration tests."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
VIEWER = ROOT / "viewer"


def test_viewer_physics_metadata_static_contract():
    index = (VIEWER / "index.html").read_text(encoding="utf-8")
    app = (VIEWER / "app.js").read_text(encoding="utf-8")
    css = (VIEWER / "style.css").read_text(encoding="utf-8")
    bridge = (VIEWER / "commercial_bridge.js").read_text(encoding="utf-8")
    for token in (
        'id="physicsMetadataPanel"', 'id="physicsMetadataBadges"',
        'id="physicsMetadataToggles"', 'id="toggleMetalIons"',
        'id="toggleBindingWaters"', 'id="toggleFlexResidues"',
    ):
        assert token in index
    for token in (
        "function normalizePhysicsMetadata", "function setPhysicsMetadata",
        "function clearPhysicsMetadata", "function setPhysicsCategoryVisibility",
        "setPhysicsMetadata,", "getPhysicsMetadataState:",
        "PHYSICS_WATER_NAMES", "BETELGEUZE_WATER", "flex_residues", "chi_angles",
    ):
        assert token in app
    assert "innerHTML" not in app[app.index("function physicsMetadataItems"): app.index("function setDockingInteractions")]
    assert "localStorage" not in app[app.index("function physicsMetadataItems"): app.index("function setDockingInteractions")]
    assert ".physics-badge-metal" in css and ".physics-badge-water" in css and ".physics-badge-flex" in css
    assert "setPhysicsMetadata" in bridge and "metadata" in bridge


def test_viewer_physics_metadata_node_vm(tmp_path):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not available")
    harness = tmp_path / "physics_viz_harness.js"
    harness.write_text(r"""
const assert = require("assert");
const fs = require("fs");
const vm = require("vm");
const appCtx = {
  console,
  window: { location: { search: "", protocol: "http:" }, setTimeout, clearTimeout },
  document: { addEventListener() {}, getElementById() { return null; } },
  requestAnimationFrame: () => 0,
  cancelAnimationFrame() {},
};
appCtx.window.window = appCtx.window;
vm.createContext(appCtx);
vm.runInContext(fs.readFileSync(process.argv[2], "utf8"), appCtx);
const viewer = appCtx.window.BetelgeuzeViewer;
assert(viewer && typeof viewer.setPhysicsMetadata === "function");
const pdb = [
  "ATOM      1  CA  ALA A  10       0.000   0.000   0.000  1.00 20.00           C",
  "HETATM    2 ZN    ZN A 201       1.000   1.000   1.000  1.00 20.00          ZN",
  "HETATM    3  O   HOH A 301       2.000   2.000   2.000  1.00 20.00           O",
  "HETATM    4  C1  LIG L   1       3.000   3.000   3.000  1.00  0.00           C",
].join("\n");
const result = viewer.setPhysicsMetadata({
  metadata: { flex_residues: ["A:ALA10"], chi_angles: [60.0, -70.0] },
  pdbText: pdb,
});
assert.strictEqual(result.ok, true);
assert.strictEqual(result.present, true);
assert.strictEqual(result.metalCount, 1);
assert.strictEqual(result.waterCount, 1);
assert.strictEqual(result.flexCount, 1);
assert.strictEqual(result.chiCount, 2);
const state = viewer.getPhysicsMetadataState();
assert.strictEqual(state.present, true);
assert.strictEqual(state.metadata.water.items[0].includes("HOH"), true);
assert.strictEqual(state.metadata.flex.items[0], "A:ALA10");
assert.strictEqual(viewer.setPhysicsCategoryVisibility("water", false).ok, true);
assert.strictEqual(viewer.getPhysicsMetadataState().visibility.water, false);
viewer.setPhysicsCategoryVisibility("water", true);
const none = viewer.setPhysicsMetadata({ metadata: { claim_safe: false } });
assert.strictEqual(none.present, false);
assert.strictEqual(viewer.setPhysicsCategoryVisibility("unknown", false).ok, false);
const cleared = viewer.clearPhysicsMetadata();
assert.strictEqual(cleared.ok, true);
assert.strictEqual(viewer.getPhysicsMetadataState().present, false);
console.log("viewer physics metadata node vm checks passed");
""", encoding="utf-8")
    result = subprocess.run([node, str(harness), str(VIEWER / "app.js")],
                            capture_output=True, text=True, check=False, timeout=30)
    assert result.returncode == 0, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    assert "viewer physics metadata node vm checks passed" in result.stdout
