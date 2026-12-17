#!/usr/bin/env python3
"""Audit SF-1A result artifacts for the fields SF-1B needs (static, read-only).

Wave 9 MAIN deliverable: determine whether the SF-1A preparation output directory
contains everything the SF-1B prepared-context builder requires. This tool reads
already-produced JSON files only; it never imports RDKit, never loads CASF input
and never calls a scorer.

Exit codes: 0 = no gaps, 1 = gaps found (report written), 2 = usage/IO error.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import fields
from pathlib import Path
from typing import Any

CONTRACT = "r7-sf1a-sf1b-field-audit/1.0.0"

# Serialized forms that would allow reconstructing an RDKit molecule without
# touching the original CASF input again.
MOLECULE_SERIALIZATION_KEYS = (
    "molecule_mol_block",
    "molecule_molblock",
    "molecule_binary",
    "atom_bonds",
    "bond_graph",
    "bonds",
    "topology_graph",
    "connectivity",
)


def _dataclass_field_names(cls: Any) -> tuple[str, ...]:
    return tuple(field.name for field in fields(cls))


def required_prepared_fields() -> tuple[str, ...]:
    from betelgeuze_engine_v2.docking.r7_1gpk_preparation import PreparedLigandRecord

    return _dataclass_field_names(PreparedLigandRecord)


def required_receptor_fields() -> tuple[str, ...]:
    from betelgeuze_engine_v2.docking.r7_1gpk_preparation import ReceptorRecord

    return _dataclass_field_names(ReceptorRecord)


def required_reference_fields() -> tuple[str, ...]:
    from betelgeuze_engine_v2.docking.r7_1gpk_preparation import ReferenceLigandRecord

    return _dataclass_field_names(ReferenceLigandRecord)


def _load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"cannot read JSON artifact {path}: {exc}") from exc


def audit_sf1a_output(output_dir: Path) -> dict[str, Any]:
    """Return a deterministic field-coverage report for an SF-1A output dir."""

    output_dir = Path(output_dir)
    if not output_dir.is_dir():
        raise ValueError(f"output directory does not exist: {output_dir}")

    result_path = output_dir / "result.json"
    receptor_path = output_dir / "receptor_reference.json"
    result = _load_json(result_path) if result_path.is_file() else None
    receptor_payload = _load_json(receptor_path) if receptor_path.is_file() else None

    candidate_dir = output_dir / "candidate_arrays"
    candidate_artifacts: list[dict[str, Any]] = []
    if candidate_dir.is_dir():
        for path in sorted(candidate_dir.glob("*.json")):
            payload = _load_json(path)
            record = payload.get("prepared_record") if isinstance(payload, dict) else None
            record_keys = set(record) if isinstance(record, dict) else set()
            missing_record = [
                name for name in required_prepared_fields() if name == "molecule" or name not in record_keys
            ]
            molecule_keys = sorted(
                key for key in MOLECULE_SERIALIZATION_KEYS if isinstance(payload, dict) and key in payload
            )
            candidate_artifacts.append(
                {
                    "candidate_id": payload.get("candidate_id") if isinstance(payload, dict) else None,
                    "file": path.name,
                    "prepared_record_keys": sorted(record_keys),
                    "prepared_record_missing_fields": missing_record,
                    "molecule_serialization_keys_present": molecule_keys,
                    "molecule_reconstructable_without_casf": bool(molecule_keys),
                }
            )

    receptor_keys = set(receptor_payload) if isinstance(receptor_payload, dict) else set()
    receptor_molecule_keys = sorted(
        key for key in MOLECULE_SERIALIZATION_KEYS if key in receptor_keys
    )
    receptor_missing = [
        name
        for name in required_receptor_fields()
        if name not in receptor_keys
        and not (name == "molecule" and receptor_molecule_keys)
    ]

    reference_missing = [name for name in required_reference_fields() if name not in receptor_keys]

    gaps: list[str] = []
    if result is None:
        gaps.append("result.json missing")
    if receptor_payload is None:
        gaps.append("receptor_reference.json missing")
    if not candidate_artifacts:
        gaps.append("candidate_arrays/*.json missing")
    if any(item["molecule_reconstructable_without_casf"] for item in candidate_artifacts) and any(
        not item["molecule_reconstructable_without_casf"] for item in candidate_artifacts
    ):
        gaps.append("candidate molecule serialization is inconsistent across candidates")
    if candidate_artifacts and not all(
        item["molecule_reconstructable_without_casf"] for item in candidate_artifacts
    ):
        gaps.append(
            "ligand molecule/topology serialization is absent; PreparedLigandRecord.molecule "
            "cannot be reconstructed for SF-1B without re-reading CASF input"
        )
    if receptor_payload is not None and not receptor_molecule_keys:
        gaps.append(
            "receptor molecule/topology serialization is absent; ReceptorRecord.molecule "
            "cannot be reconstructed for SF-1B without re-reading the frozen complex"
        )
    if receptor_missing:
        gaps.append(
            "receptor_reference.json lacks ReceptorRecord fields: " + ", ".join(receptor_missing)
        )
    if reference_missing:
        gaps.append(
            "reference ligand record fields are absent from receptor_reference.json: "
            + ", ".join(reference_missing)
        )
    for item in candidate_artifacts:
        missing = [name for name in item["prepared_record_missing_fields"] if name != "molecule"]
        if missing:
            gaps.append(
                f"candidate {item['candidate_id']} prepared_record lacks: " + ", ".join(missing)
            )

    return {
        "contract": CONTRACT,
        "output_dir": str(output_dir),
        "result_present": result is not None,
        "result_contract": result.get("contract") if isinstance(result, dict) else None,
        "result_kind": result.get("kind") if isinstance(result, dict) else None,
        "candidate_artifacts": candidate_artifacts,
        "receptor_reference_present": receptor_payload is not None,
        "receptor_reference_keys": sorted(receptor_keys),
        "receptor_missing_fields": receptor_missing,
        "receptor_molecule_reconstructable_without_casf": bool(receptor_molecule_keys),
        "reference_ligand_missing_fields": reference_missing,
        "sf1b_required_prepared_fields": list(required_prepared_fields()),
        "sf1b_required_receptor_fields": list(required_receptor_fields()),
        "sf1b_required_reference_fields": list(required_reference_fields()),
        "gaps": gaps,
        "sf1b_consumable_without_casf": not gaps,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", required=True, help="SF-1A preparation output directory")
    parser.add_argument("--json-out", default=None, help="optional report path")
    args = parser.parse_args(argv)
    try:
        report = audit_sf1a_output(Path(args.output_dir))
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    text = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True)
    if args.json_out:
        Path(args.json_out).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if report["sf1b_consumable_without_casf"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
