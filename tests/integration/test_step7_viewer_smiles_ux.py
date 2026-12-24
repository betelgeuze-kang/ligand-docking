"""Step 7 Track C tests: CLI SMILES/pH 7.4 preparation and viewer SMILES UX."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import textwrap
import time
import types

import pytest
from fastapi.testclient import TestClient

from api.commercial_app import create_app
from betelgeuze_app import cli as app_cli

ROOT = Path(__file__).resolve().parents[2]
VIEWER = ROOT / "viewer"
RECEPTOR_PDB = "ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00 20.00           C\nEND\n"
LIGAND_SDF = "ligand\n  test\n\n  1  0  0  0  0  0  0  0  0  0999 V2000\nM  END\n"
PREPARED_SDF = (
    "aspirin_prepared\n  betelgeuze\n\n"
    "  1  0  0  0  0  0  0  0  0  0999 V2000\n"
    "    0.0000    0.0000    0.0000 C   0  0  0  0  0  0  0  0  0  0  0  0\n"
    "M  END\n$$$$\n"
)
LEGACY_VIEWER_STRINGS = (
    "MD Dynamics Viewer",
    "commercial_bridge.js",
    "dockingReceptorInput",
    "Receptor (PDB only)",
    "Ligand (SDF/MOL/PDB)",
    'id="dockingReceptorInput" accept=".pdb"',
    'id="dockingLigandInput" accept=".sdf,.mol,.pdb"',
    'id="fileInput" accept=".pdb,.cif,',
)


def _install_fake_smiles_and_pipeline(monkeypatch, *, captured, sdf_text=PREPARED_SDF):
    smiles_module = types.ModuleType("betelgeuze_engine_v2.io.smiles_prep")

    def prepare_ligand_from_smiles(smiles, *, ph=7.4, protonation_policy="ph74_heuristic"):
        captured["smiles_call"] = {
            "smiles": smiles,
            "ph": ph,
            "protonation_policy": protonation_policy,
        }
        return {
            "sdf_text": sdf_text,
            "status": "ok",
            "prepared_smiles": "CC(=O)Oc1ccccc1C(=O)O",
            "formal_charge": -1,
            "rules_applied": ["carboxylic_acid_deprotonated", "pH74_heuristic"],
            "salt_warnings": ["counterion removed: Na+"],
            "tautomer_warnings": [],
            "stereo_warnings": ["unspecified stereocenter"],
            "claim_safe": False,
            "calibrated": False,
            "scientifically_validated": False,
        }

    smiles_module.prepare_ligand_from_smiles = prepare_ligand_from_smiles
    pipeline_module = types.ModuleType("betelgeuze_app.docking_pipeline")

    def run_docking_pipeline(**kwargs):
        captured["pipeline_call"] = dict(kwargs)
        return {"status": "ok", "claim_safe": False, "ranking": []}

    pipeline_module.run_docking_pipeline = run_docking_pipeline
    monkeypatch.setitem(
        sys.modules, "betelgeuze_engine_v2.io.smiles_prep", smiles_module
    )
    monkeypatch.setitem(
        sys.modules, "betelgeuze_app.docking_pipeline", pipeline_module
    )


def test_viewer_smiles_ux_static_contracts_and_legacy_preservation():
    index = (VIEWER / "index.html").read_text(encoding="utf-8")
    bridge = (VIEWER / "commercial_bridge.js").read_text(encoding="utf-8")
    style = (VIEWER / "style.css").read_text(encoding="utf-8")
    for text in LEGACY_VIEWER_STRINGS:
        assert text in index, text
    for token in (
        'id="dockingLigandSmiles"',
        'id="dockingPreparePh74" checked',
        'id="dockingSmilesPrepStatus"',
        'id="dockingSmiles2D"',
        "Ligand SMILES (pH 7.4 준비, 선택)",
        "pH 7.4 휴리스틱 프로토네이션 준비 (비보정 연구용)",
        'type="text" id="dockingLigandSmiles"',
        'type="checkbox" id="dockingPreparePh74"',
    ):
        assert token in index, token
    assert "localStorage" not in index.lower()
    assert "localStorage" not in bridge.lower()
    assert "innerHTML" not in bridge
    for token in (
        "ligand_smiles",
        "prepare_ph",
        "protonation_policy",
        "ph74_heuristic",
        "prepared_ligand.sdf",
        "prepared_smiles",
        "formal_charge",
        "rules_applied",
        "salt_warnings",
        "tautomer_warnings",
        "stereo_warnings",
        "claim_safe",
        "calibrated",
        "scientifically_validated",
        "renderPreparation",
        "resetPreparationUi",
        "dockingSmilesPrepStatus",
        "dockingSmiles2D",
        "dockingPreparePh74",
        "dockingLigandSmiles",
        "top pose interactions",
        "H-bond residues",
        "appendTopPoseDetails",
    ):
        assert token in bridge, token
    for token in (
        ".docking-checkbox-label",
        ".docking-smiles-prep-details",
        ".docking-smiles-2d",
        ".smiles-2d-ring",
        ".docking-smiles-badge",
        ".docking-preparation-artifact",
    ):
        assert token in style, token


def test_viewer_bridge_smiles_payload_and_preparation_render_node_vm(tmp_path):
    node = __import__("shutil").which("node")
    if not node:
        pytest.skip("node is not available")
    script = tmp_path / "step7_viewer_smiles_harness.js"
    script.write_text(
        textwrap.dedent(
            r"""
            const fs = require("fs");
            const vm = require("vm");

            function makeElement(id) {
              const listeners = {};
              return {
                id,
                value: "",
                checked: false,
                disabled: false,
                files: [],
                textContent: "",
                className: "",
                href: "",
                download: "",
                target: "",
                rel: "",
                title: "",
                tabIndex: 0,
                tagName: id,
                dataset: {},
                style: {},
                children: [],
                classList: { toggle() {}, add() {} },
                setAttribute(key, value) { this[key] = value; },
                appendChild(child) { this.children.push(child); return child; },
                replaceChildren() { this.children = []; },
                addEventListener(type, fn) {
                  (listeners[type] = listeners[type] || []).push(fn);
                },
                querySelectorAll() { return []; },
                remove() {},
                click() {},
              };
            }

            const nodes = {};
            [
              "dockingReceptorInput", "dockingReceptorCifInput", "dockingLigandInput",
              "dockingLigandSmiles", "dockingPreparePh74", "dockingPocketCenter",
              "dockingPocketSize", "dockingConformersInput", "dockingEngineProfile",
              "dockingJobStatus", "dockingJobId", "dockingApiToken",
              "btnDockingSubmit", "btnDockingCancel", "btnDockingRefresh",
              "dockingSmilesPrepStatus", "dockingSmiles2D",
            ].forEach((id) => { nodes[id] = makeElement(id); });
            nodes.dockingConformersInput.value = "8";
            nodes.dockingEngineProfile.value = "v2+ils+r35";
            nodes.dockingPreparePh74.checked = true;

            const documentStub = {
              readyState: "loading",
              getElementById: (id) => nodes[id] || null,
              createElement: (tag) => makeElement(tag),
              createElementNS: (ns, tag) => makeElement(tag),
              addEventListener() {},
              body: { appendChild() {} },
            };
            const fetchCalls = [];
            const sandbox = {
              console, setTimeout, clearTimeout, Headers,
              Event: class {}, Blob: class {},
              URL: { createObjectURL: () => "blob:x", revokeObjectURL() {} },
              document: documentStub,
              fetch: async (url, options = {}) => {
                fetchCalls.push({ url: String(url), options });
                return {
                  ok: false, status: 400, statusText: "Bad Request",
                  json: async () => ({ detail: "mock rejection" }),
                  text: async () => "",
                };
              },
              window: {
                location: { protocol: "http:" },
                sessionStorage: {
                  _store: {},
                  getItem(k) { return this._store[k] ?? null; },
                  setItem(k, v) { this._store[k] = v; },
                  removeItem(k) { delete this._store[k]; },
                },
                toast: null,
              },
            };
            sandbox.window.window = sandbox.window;
            sandbox.window.document = documentStub;
            vm.createContext(sandbox);
            vm.runInContext(fs.readFileSync(process.argv[2], "utf8"), sandbox);
            const bridge = sandbox.window.CommercialBridge;

            function textOf(node) {
              return [String(node.textContent || "")]
                .concat((node.children || []).map(textOf))
                .join(" ")
                .replace(/\s+/g, " ")
                .trim();
            }

            (async () => {
              nodes.dockingReceptorInput.files = [
                { name: "receptor.pdb", text: async () => "RECEPTOR" },
              ];
              nodes.dockingLigandInput.files = [];
              nodes.dockingLigandSmiles.value = "  CC(=O)Oc1ccccc1C(=O)O  ";
              nodes.dockingPreparePh74.checked = true;
              await bridge.submitJob();
              const smilesCall = JSON.parse(fetchCalls[fetchCalls.length - 1].options.body);

              nodes.dockingPreparePh74.checked = false;
              await bridge.submitJob();
              const offCall = JSON.parse(fetchCalls[fetchCalls.length - 1].options.body);

              nodes.dockingLigandSmiles.value = "";
              nodes.dockingPreparePh74.checked = true;
              nodes.dockingLigandInput.files = [
                { name: "ligand.sdf", text: async () => "LIGAND_UPLOAD" },
              ];
              await bridge.submitJob();
              const fileCall = JSON.parse(fetchCalls[fetchCalls.length - 1].options.body);

              nodes.dockingReceptorInput.files = [];
              nodes.dockingLigandInput.files = [];
              const before = fetchCalls.length;
              await bridge.submitJob();
              const missingFetchDelta = fetchCalls.length - before;
              const missingStatus = nodes.dockingJobStatus.textContent;

              const job = {
                job_id: "job-smiles",
                status: "succeeded",
                artifacts: ["prepared_ligand.sdf", "top_poses.pdb"],
                preparation: {
                  status: "ok",
                  prepared_smiles: "CC(=O)Oc1ccccc1C(=O)O",
                  formal_charge: -1,
                  formula: "C9H8O4",
                  ph: 7.4,
                  protonation_policy: "ph74_heuristic",
                  rules_applied: ["carboxylic_acid_deprotonated"],
                  salt_warnings: ["counterion removed: Na+"],
                  tautomer_warnings: [],
                  stereo_warnings: ["unspecified stereocenter"],
                  claim_safe: false,
                  calibrated: false,
                  scientifically_validated: false,
                },
              };
              const rendered = bridge.renderPreparation(job);
              const prepStatus = textOf(nodes.dockingSmilesPrepStatus);
              const prepCanvas = textOf(nodes.dockingSmiles2D);
              function findLink(node) {
                if (node.href) return node;
                for (const child of node.children || []) {
                  const found = findLink(child);
                  if (found) return found;
                }
                return null;
              }
              const link = findLink(nodes.dockingSmilesPrepStatus);
              const cleared = bridge.renderPreparation({
                job_id: "job-file",
                status: "succeeded",
                artifacts: ["top_poses.pdb"],
              });
              console.log(JSON.stringify({
                smilesCall,
                offCall,
                fileCall,
                missingFetchDelta,
                missingStatus,
                renderedNonNull: rendered !== null,
                prepStatus,
                prepCanvas,
                preparedHref: link ? link.href : "",
                preparedLinkText: link ? link.textContent : "",
                clearedNull: cleared === null,
                clearedStatus: textOf(nodes.dockingSmilesPrepStatus),
                clearedCanvas: textOf(nodes.dockingSmiles2D),
              }));
            })().catch((error) => {
              console.error(error);
              process.exit(1);
            });
            """
        ),
        encoding="utf-8",
    )
    completed = subprocess.run(
        [node, str(script), str(VIEWER / "commercial_bridge.js")],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert completed.returncode == 0, f"stdout:\n{completed.stdout}\nstderr:\n{completed.stderr}"
    result = json.loads(completed.stdout.strip().splitlines()[-1])

    smiles_call = result["smilesCall"]
    assert smiles_call["receptor"] == {"filename": "receptor.pdb", "content": "RECEPTOR"}
    assert smiles_call["ligand_smiles"] == "CC(=O)Oc1ccccc1C(=O)O"
    assert smiles_call["prepare_ph"] == 7.4
    assert smiles_call["protonation_policy"] == "ph74_heuristic"
    assert "ligand" not in smiles_call

    off_call = result["offCall"]
    assert off_call["ligand_smiles"] == "CC(=O)Oc1ccccc1C(=O)O"
    assert off_call["prepare_ph"] == 7.4
    assert off_call["protonation_policy"] == "off"
    assert "ligand" not in off_call

    file_call = result["fileCall"]
    assert file_call["ligand"] == {"filename": "ligand.sdf", "content": "LIGAND_UPLOAD"}
    assert "ligand_smiles" not in file_call
    assert "prepare_ph" not in file_call
    assert "protonation_policy" not in file_call

    assert result["missingFetchDelta"] == 0
    assert "receptor와 ligand" in result["missingStatus"]
    assert result["renderedNonNull"] is True
    status_text = result["prepStatus"]
    for text in (
        "SMILES 준비: ok",
        "pH 7.4",
        "policy ph74_heuristic",
        "prepared_smiles: CC(=O)Oc1ccccc1C(=O)O",
        "formal_charge: -1",
        "rules_applied: carboxylic_acid_deprotonated",
        "salt warnings: counterion removed: Na+",
        "stereo warnings: unspecified stereocenter",
        "claim_safe=false",
        "calibrated=false",
        "scientifically_validated=false",
        "prepared_ligand.sdf",
    ):
        assert text in status_text, (text, status_text)
    assert "/api/v1/docking/jobs/job-smiles/artifacts/prepared_ligand.sdf" in result["preparedHref"]
    assert "prepared_ligand.sdf" in result["preparedLinkText"]
    assert "formula C9H8O4" in result["prepCanvas"]
    assert "2D 스키매틱" in result["prepCanvas"]
    assert result["clearedNull"] is True
    assert "메타데이터가 없습니다" in result["clearedStatus"]
    assert result["clearedCanvas"] == ""


def test_cli_smiles_preparation_writes_sdf_and_reports_metadata(tmp_path, monkeypatch, capsys):
    captured: dict = {}
    _install_fake_smiles_and_pipeline(monkeypatch, captured=captured)
    out_dir = tmp_path / "smiles_out"
    receptor = tmp_path / "receptor.pdb"
    receptor.write_text(RECEPTOR_PDB, encoding="utf-8")
    rc = app_cli.main(
        [
            "dock",
            "--receptor",
            str(receptor),
            "--smiles",
            "CC(=O)Oc1ccccc1C(=O)O",
            "--out-dir",
            str(out_dir),
        ]
    )
    assert rc == 0
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "ok"
    assert result["claim_safe"] is False
    preparation = result["preparation"]
    assert preparation["status"] == "ok"
    assert preparation["prepared_smiles"] == "CC(=O)Oc1ccccc1C(=O)O"
    assert preparation["formal_charge"] == -1
    assert preparation["rules_applied"] == [
        "carboxylic_acid_deprotonated",
        "pH74_heuristic",
    ]
    assert preparation["salt_warnings"] == ["counterion removed: Na+"]
    assert preparation["stereo_warnings"] == ["unspecified stereocenter"]
    assert preparation["input_smiles"] == "CC(=O)Oc1ccccc1C(=O)O"
    assert preparation["ph"] == 7.4
    assert preparation["protonation_policy"] == "ph74_heuristic"
    assert preparation["claim_safe"] is False
    assert preparation["calibrated"] is False
    assert preparation["scientifically_validated"] is False
    prepared_path = out_dir / "prepared_ligand.sdf"
    assert prepared_path.is_file()
    assert prepared_path.read_text(encoding="utf-8") == PREPARED_SDF
    assert preparation["prepared_ligand_path"] == str(prepared_path)
    assert captured["smiles_call"] == {
        "smiles": "CC(=O)Oc1ccccc1C(=O)O",
        "ph": 7.4,
        "protonation_policy": "ph74_heuristic",
    }
    assert captured["pipeline_call"]["ligand_path"] == prepared_path
    assert captured["pipeline_call"]["receptor_path"] == receptor
    assert captured["pipeline_call"]["out_dir"] == out_dir

    capsys.readouterr()
    rc = app_cli.main(
        [
            "dock",
            "--receptor",
            str(receptor),
            "--smiles",
            "CC(=O)Oc1ccccc1C(=O)O",
            "--ph",
            "6.5",
            "--protonation-policy",
            "off",
            "--out-dir",
            str(out_dir),
            "--top-k",
            "2",
        ]
    )
    assert rc == 0
    result_off = json.loads(capsys.readouterr().out)
    assert captured["smiles_call"] == {
        "smiles": "CC(=O)Oc1ccccc1C(=O)O",
        "ph": 6.5,
        "protonation_policy": "off",
    }
    assert captured["pipeline_call"]["ligand_path"] == prepared_path
    assert captured["pipeline_call"]["top_k"] == 2
    assert result_off["preparation"]["requested_ph"] == 6.5
    assert result_off["preparation"]["requested_protonation_policy"] == "off"


def test_cli_legacy_ligand_path_unchanged_and_one_of_validation(tmp_path, monkeypatch, capsys):
    captured: dict = {}
    _install_fake_smiles_and_pipeline(monkeypatch, captured=captured)
    out_dir = tmp_path / "file_out"
    receptor = tmp_path / "receptor.pdb"
    ligand = tmp_path / "ligand.sdf"
    receptor.write_text(RECEPTOR_PDB, encoding="utf-8")
    ligand.write_text(LIGAND_SDF, encoding="utf-8")
    rc = app_cli.main(
        [
            "dock",
            "--receptor",
            str(receptor),
            "--ligand",
            str(ligand),
            "--out-dir",
            str(out_dir),
        ]
    )
    assert rc == 0
    result = json.loads(capsys.readouterr().out)
    assert "preparation" not in result
    assert "smiles_call" not in captured
    assert captured["pipeline_call"]["ligand_path"] == ligand
    assert not (out_dir / "prepared_ligand.sdf").exists()

    parser = app_cli._dock_parser()
    with pytest.raises(SystemExit) as missing:
        parser.parse_args(["--receptor", "r.pdb", "--out-dir", "out"])
    assert missing.value.code == 2
    with pytest.raises(SystemExit) as both:
        parser.parse_args(
            [
                "--receptor", "r.pdb", "--ligand", "l.sdf", "--smiles", "CCO",
                "--out-dir", "out",
            ]
        )
    assert both.value.code == 2
    for bad_ph in ("-0.1", "14.1", "nan", "not-a-number"):
        with pytest.raises(SystemExit) as bad:
            parser.parse_args(
                [
                    "--receptor", "r.pdb", "--smiles", "CCO", "--ph", bad_ph,
                    "--out-dir", "out",
                ]
            )
        assert bad.value.code == 2
    defaults = vars(parser.parse_args(["--receptor", "r.pdb", "--smiles", "CCO", "--out-dir", "out"]))
    assert defaults["ph"] == 7.4
    assert defaults["protonation_policy"] == "ph74_heuristic"
    assert vars(parser.parse_args([
        "--receptor", "r.pdb", "--smiles", "CCO", "--protonation-policy", "off",
        "--out-dir", "out",
    ]))["protonation_policy"] == "off"


def test_cli_smiles_missing_prep_module_fails_closed_cleanly(tmp_path, monkeypatch, capsys):
    captured: dict = {}
    _install_fake_smiles_and_pipeline(monkeypatch, captured=captured)
    monkeypatch.setitem(sys.modules, "betelgeuze_engine_v2.io.smiles_prep", None)
    out_dir = tmp_path / "missing_prep"
    receptor = tmp_path / "receptor.pdb"
    receptor.write_text(RECEPTOR_PDB, encoding="utf-8")
    rc = app_cli.main(
        [
            "dock",
            "--receptor",
            str(receptor),
            "--smiles",
            "CCO",
            "--out-dir",
            str(out_dir),
        ]
    )
    assert rc == 2
    captured_output = capsys.readouterr()
    assert captured_output.out == ""
    error = json.loads(captured_output.err)
    assert error["code"] == "smiles_prep_unavailable"
    assert "smiles_prep" in error["message"]
    assert "pipeline_call" not in captured
    assert not (out_dir / "prepared_ligand.sdf").exists()


def test_cli_smiles_preparation_result_shapes():
    class FakePreparation:
        def __init__(self):
            self.sdf_text = PREPARED_SDF
            self.prepared_smiles = "CCO"
            self.formal_charge = 0
            self.rules_applied = ["rule_a"]
            self.warnings = ["warning_a"]
            self.claim_safe = True  # must be forced false below by CLI wrapper

    text, metadata = app_cli._extract_smiles_preparation_result(FakePreparation())
    assert text == PREPARED_SDF
    assert metadata["prepared_smiles"] == "CCO"
    assert metadata["rules_applied"] == ["rule_a"]
    assert metadata["warnings"] == ["warning_a"]
    text, metadata = app_cli._extract_smiles_preparation_result(
        {"sdf_text": PREPARED_SDF, "metadata": {"formal_charge": -1}, "ph": 7.0}
    )
    assert text == PREPARED_SDF
    assert metadata["formal_charge"] == -1
    assert metadata["ph"] == 7.0
    text, metadata = app_cli._extract_smiles_preparation_result(
        (PREPARED_SDF, {"prepared_smiles": "CCO"})
    )
    assert text == PREPARED_SDF
    assert metadata["prepared_smiles"] == "CCO"
    with pytest.raises(ValueError):
        app_cli._extract_smiles_preparation_result({})
    with pytest.raises(ValueError):
        app_cli._extract_smiles_preparation_result("   ")


def test_cli_smiles_zero_torch_subprocess(tmp_path):
    out_dir = tmp_path / "zero_torch_smiles"
    receptor = tmp_path / "receptor.pdb"
    receptor.write_text(RECEPTOR_PDB, encoding="utf-8")
    code = textwrap.dedent(
        """
        import contextlib, io, json, sys, types
        from pathlib import Path

        sys.modules["torch"] = None
        receptor, out_dir = Path(sys.argv[1]), Path(sys.argv[2])
        smiles_module = types.ModuleType("betelgeuze_engine_v2.io.smiles_prep")
        def prepare_ligand_from_smiles(smiles, *, ph=7.4, protonation_policy="ph74_heuristic"):
            return {
                "sdf_text": "prepared\\n  test\\n\\nM  END\\n",
                "status": "ok",
                "prepared_smiles": "CCO",
                "formal_charge": 0,
                "rules_applied": [],
                "salt_warnings": [],
                "tautomer_warnings": [],
                "stereo_warnings": [],
                "claim_safe": False,
                "calibrated": False,
                "scientifically_validated": False,
            }
        smiles_module.prepare_ligand_from_smiles = prepare_ligand_from_smiles
        sys.modules["betelgeuze_engine_v2.io.smiles_prep"] = smiles_module
        pipeline = types.ModuleType("betelgeuze_app.docking_pipeline")
        def run_docking_pipeline(**kwargs):
            return {"status": "ok", "claim_safe": False, "ranking": []}
        pipeline.run_docking_pipeline = run_docking_pipeline
        sys.modules["betelgeuze_app.docking_pipeline"] = pipeline
        from betelgeuze_app.cli import main
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            rc = main([
                "dock", "--receptor", str(receptor),
                "--smiles", "CC(=O)Oc1ccccc1C(=O)O", "--ph", "7.4",
                "--out-dir", str(out_dir),
            ])
        assert rc == 0, rc
        assert sys.modules.get("torch") is None, "torch imported by SMILES dock CLI"
        result = json.loads(buffer.getvalue())
        assert result["preparation"]["claim_safe"] is False
        assert (out_dir / "prepared_ligand.sdf").is_file()
        print(json.dumps({
            "torch_absent": sys.modules.get("torch") is None,
            "prep_status": result["preparation"]["status"],
            "prepared_sdf": (out_dir / "prepared_ligand.sdf").is_file(),
        }))
        """
    )
    completed = subprocess.run(
        [sys.executable, "-B", "-c", code, str(receptor), str(out_dir)],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    assert completed.returncode == 0, f"stdout:\n{completed.stdout}\nstderr:\n{completed.stderr}"
    output = json.loads(completed.stdout.strip().splitlines()[-1])
    assert output == {"torch_absent": True, "prep_status": "ok", "prepared_sdf": True}


def test_viewer_step7_assets_served_and_legacy_upload_still_works(tmp_path):
    def executor(receptor_path, ligand_path, out_dir, pocket):
        summary = {"status": "succeeded", "claim_safe": False, "ranking": []}
        (out_dir / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
        (out_dir / "top_poses.pdb").write_text(
            "MODEL        1\n" + RECEPTOR_PDB + "ENDMDL\n", encoding="utf-8"
        )
        return summary

    app = create_app(work_dir=tmp_path, executor=executor)
    with TestClient(app) as client:
        index = client.get("/")
        assert index.status_code == 200
        for token in (
            "dockingLigandSmiles", "dockingPreparePh74", "dockingSmilesPrepStatus",
            "dockingSmiles2D", "MD Dynamics Viewer", "commercial_bridge.js",
        ):
            assert token in index.text, token
        bridge = client.get("/commercial_bridge.js")
        assert bridge.status_code == 200
        for token in (
            "ligand_smiles", "prepare_ph", "protonation_policy", "prepared_ligand.sdf",
            "renderPreparation", "/api/v1/docking/jobs", "loadStructureTextIntoViewer",
        ):
            assert token in bridge.text, token
        style = client.get("/style.css")
        assert style.status_code == 200
        assert ".docking-smiles-2d" in style.text
        submitted = client.post(
            "/api/v1/docking/jobs",
            json={
                "receptor": {"filename": "receptor.pdb", "content": RECEPTOR_PDB},
                "ligand": {"filename": "ligand.sdf", "content": LIGAND_SDF},
            },
        )
        assert submitted.status_code == 202, submitted.text
        job_id = submitted.json()["job_id"]
        deadline = time.monotonic() + 10.0
        job = None
        while time.monotonic() < deadline:
            response = client.get(f"/api/v1/docking/jobs/{job_id}")
            assert response.status_code == 200
            job = response.json()
            if job["progress"]["terminal"]:
                break
            time.sleep(0.02)
        assert job is not None and job["status"] == "succeeded"
        assert job["claim_safe"] is False
