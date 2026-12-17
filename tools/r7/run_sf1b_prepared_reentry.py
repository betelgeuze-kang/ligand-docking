#!/usr/bin/env python3
"""SF-1B prepared-artifact reentry CLI.

Consumes an SF-1A run directory (artifact_manifest.json + molecule artifacts)
and rebuilds the SF-1B context, candidate proposal identities and native
worker dry-run payload without opening any CASF/PDB/SDF source file.

Contract: r7-sf1b-reentry/1.0.0
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from betelgeuze_engine_v2.docking import r7_1gpk_preparation as prep  # noqa: E402
from betelgeuze_engine_v2.docking import r7_sf1a_artifact_store as store  # noqa: E402
from betelgeuze_engine_v2.docking import r7_sf1b_contract_registry as contracts  # noqa: E402
from betelgeuze_engine_v2.docking import r7_sf1b_prepared_context as sf1b  # noqa: E402
from betelgeuze_engine_v2.docking import r7_sf1b_prepared_run as run  # noqa: E402
from betelgeuze_engine_v2.molecular.models import StructureProvenance  # noqa: E402

REENTRY_CONTRACT = contracts.REENTRY_CLI_CONTRACT


class ReentryError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _reference_system(loaded: Any) -> Any:
    reference_record = loaded.reference_record
    reference_molecule = loaded.reference_molecule
    coordinate_sha256 = loaded.reference_coordinate_sha256
    return sf1b.rdkit_molecule_to_all_atom_system(
        reference_molecule,
        system_id=f"reference:{reference_record.ligand_key}",
        provenance=StructureProvenance(
            source_format="sf1a_reference_artifact",
            source_id=reference_record.ligand_key,
            source_sha256=coordinate_sha256,
            source_digest_verified=True,
        ),
        residue_name="REF",
        chain_id="A",
        hetero=True,
    )


def build_reentry(run_dir: str | Path, *, expected_target: str | None = None,
                  expected_candidates: tuple[str, ...] | None = None) -> dict[str, Any]:
    try:
        loaded = store.load_sf1a_run(run_dir)
    except prep.PreparationError as exc:
        raise ReentryError(exc.code, exc.message) from exc
    except Exception as exc:  # noqa: BLE001
        raise ReentryError("REENTRY_LOAD_FAILED", str(exc)) from exc

    target_id = loaded.common_target.target_id
    if expected_target is not None and target_id != expected_target:
        raise ReentryError(
            "TARGET_MISMATCH",
            f"expected target {expected_target!r}, run is {target_id!r}",
        )
    expected_ids = tuple(expected_candidates) if expected_candidates is not None else (
        tuple(loaded.approval.candidate_ids)
    )
    actual_ids = tuple(loaded.approval.candidate_ids)
    if tuple(expected_ids) != actual_ids:
        raise ReentryError(
            "CANDIDATE_MISMATCH",
            f"expected candidates {list(expected_ids)}, run has {list(actual_ids)}",
        )
    bound_ids = tuple(record.candidate_id for record in loaded.bound.candidates)
    if bound_ids != actual_ids:
        raise ReentryError(
            "BOUND_SET_MISMATCH",
            f"bound set {list(bound_ids)} != approved {list(actual_ids)}",
        )

    ligand_systems = {
        candidate_id: sf1b.prepared_ligand_to_all_atom_system(
            loaded.ligand_records[candidate_id]
        )
        for candidate_id in actual_ids
    }
    receptor_system = sf1b.receptor_to_all_atom_system(loaded.receptor_record)
    reference_system = _reference_system(loaded)
    try:
        prepared = run.build_prepared_run_context(
            bound=loaded.bound,
            receptor_system=receptor_system,
            ligand_systems=ligand_systems,
            reference_system=reference_system,
            reference_coordinates_sha256=loaded.reference_coordinate_sha256,
            expected_candidates=actual_ids,
        )
    except sf1b.SF1BContextError as exc:
        raise ReentryError(
            exc.code, str(exc).removeprefix(f"{exc.code}: ")
        ) from exc

    payload = prepared.to_dict()
    payload.update(
        {
            "contract": REENTRY_CONTRACT,
            "target_id": target_id,
            "source_manifest_sha256": loaded.manifest_sha256,
            "artifact_digests": {
                "receptor_system_sha256": loaded.receptor_record.receptor_system_sha256,
                "receptor_coordinates_sha256": (
                    loaded.receptor_record.receptor_coordinates_sha256
                ),
                "reference_coordinates_sha256": loaded.reference_coordinate_sha256,
                "reference_mapping_sha256": loaded.reference_record.mapping_sha256,
            },
            "scorer_called": False,
            "evaluator_calls": 0,
            "status": "PREPARED_CONTEXT_ONLY",
        }
    )
    return payload


def _write_atomic(path: Path, payload: dict[str, Any]) -> None:
    if path.exists():
        raise ReentryError("OUTPUT_EXISTS", f"refusing to overwrite {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    text = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    with open(tmp, "x", encoding="utf-8") as handle:
        handle.write(text)
        handle.write("\n")
    os.replace(tmp, path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--expected-target", default=None)
    parser.add_argument("--expected-candidates", default=None)
    args = parser.parse_args(argv)
    expected_candidates = None
    if args.expected_candidates is not None:
        expected_candidates = tuple(
            item.strip() for item in args.expected_candidates.split(",") if item.strip()
        )
    try:
        payload = build_reentry(
            args.run_dir,
            expected_target=args.expected_target,
            expected_candidates=expected_candidates,
        )
        _write_atomic(Path(args.out), payload)
    except ReentryError as exc:
        print(f"{exc.code}: {exc.message}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001
        print(f"REENTRY_FAILED: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
