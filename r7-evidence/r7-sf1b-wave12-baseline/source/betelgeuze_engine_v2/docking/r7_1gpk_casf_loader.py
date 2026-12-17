"""SHA-bound, isolated loading of the two-molecule CASF preparation tuples.

The R7 SF-1A preparation runner deliberately ships a blocked default so that no
real CASF data can be read by accident.  This module supplies the explicit,
opt-in real implementation used by an authorised preparation run:

``RealCASFLoader`` reads the frozen manifest ``file`` value directly (the four
approved 1gpk files are extensionless: ``1gpk_159``, ``1gpk_182``,
``1gpk_194``, ``1gpk_231``; no ``.pickle`` suffix is ever appended), verifies
the raw file bytes against the caller's expected SHA-256 (and the optional
candidate-to-SHA map), and unpickles the payload only inside the existing
OS-isolated (``bwrap``) child process.  The parent never calls ``pickle.load``.
The child's imported RDKit ``__init__.py`` and ``rdchem`` native module hashes
are checked against the pinned runtime before any result is trusted.  The
payload must be exactly a two-tuple of RDKit molecules: Mol0 is the SF-1A
ligand and Mol1 is a diagnostics-only pocket.

This is development/test code.  It contains no docking, scoring or
minimisation, and it does not read any real CASF path by itself.
"""

from __future__ import annotations

import base64
import binascii
import collections.abc
import hashlib
import json
import math
import os
import pickle
import re
from pathlib import Path
from typing import Any

from . import isolated_pickle_loader as iso
from . import r7_1gpk_preparation as prep
from . import r7_1gpk_preparation_runner as runner

__all__ = [
    "FROZEN_CANDIDATE_BINDINGS",
    "FROZEN_CANDIDATE_FILENAMES",
    "FROZEN_CANDIDATE_SHA256",
    "RealCASFLoader",
    "frozen_candidate_bindings",
    "prevalidate_candidate_file_binding",
    "write_synthetic_casf_pickle",
]

_CANDIDATE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
_FILENAME = _CANDIDATE_ID
_PICKLE_SUFFIX = ".pickle"

#: Frozen manifest ``file`` values (extensionless) and pinned SHA-256s for the
#: four approved 1gpk candidates.  These are derived from
#: ``r7_1gpk_preparation`` pins; never edit them here.
FROZEN_CANDIDATE_FILENAMES: dict[str, str] = dict(prep.FROZEN_CASF_CANDIDATE_FILENAMES)
FROZEN_CANDIDATE_SHA256: dict[str, str] = {
    candidate_id: prep.FROZEN_CASF_FILE_SHA256[candidate_id]
    for candidate_id in prep.APPROVED_CANDIDATE_IDS
}
FROZEN_CANDIDATE_BINDINGS: dict[str, dict[str, str]] = (
    prep.frozen_casf_candidate_bindings()
)


def frozen_candidate_bindings() -> dict[str, dict[str, str]]:
    """Return a fresh copy of the frozen candidate filename/SHA binding map."""

    return prep.frozen_casf_candidate_bindings()


def prevalidate_candidate_file_binding(
    candidate_id: str,
    *,
    filename: str,
    sha256: str,
) -> dict[str, str]:
    """Pre-validation contract: bind candidate_id + filename + SHA without I/O.

    Rejects unknown candidates, filename mismatches (including any ``.pickle``
    name), missing fields, and SHA mismatches against the frozen pins.
    """

    return prep.prevalidate_frozen_casf_candidate_binding(
        candidate_id, filename=filename, sha256=sha256
    )


def _validate_filename(filename: str) -> str:
    value = prep._require_text(
        filename, "candidate filename", code=runner.CASF_TUPLE_INVALID
    )
    if (
        not _FILENAME.fullmatch(value)
        or value.endswith(_PICKLE_SUFFIX)
        or "/" in value
        or "\\" in value
    ):
        raise prep.PreparationError(
            runner.CASF_TUPLE_INVALID,
            "candidate filename must be a single extensionless safe filename component",
        )
    return value


# The child receives only the payload bytes on stdin, never a path.  It repeats
# the SHA check so a caller cannot bypass the bindings by handing it bytes
# directly, then returns enough metadata for the parent to validate roles and
# reconstruct conformers with full coordinate precision.  ``Mol.ToBinary``
# alone loses a few 1e-8 Angstrom; the packed positions restore exact values.
_CASF_CHILD = r"""
import base64
import hashlib
import io
import json
import pickle
import sys

from rdkit import Chem


class _RestrictedUnpickler(pickle.Unpickler):
    def find_class(self, module, name):
        allowed = policy.get("allowed", {}).get(module)
        if allowed is not None and name in allowed:
            return super().find_class(module, name)
        raise pickle.UnpicklingError(
            "disallowed pickle global: {}.{}".format(module, name)
        )


def _encode_mol(mol):
    conformers = []
    for conf in mol.GetConformers():
        positions = []
        for index in range(mol.GetNumAtoms()):
            point = conf.GetAtomPosition(index)
            positions.append([point.x, point.y, point.z])
        conformers.append(
            {
                "id": int(conf.GetId()),
                "is3d": bool(conf.Is3D()),
                "positions": positions,
            }
        )
    return {
        "is_mol": True,
        "atom_count": int(mol.GetNumAtoms()),
        "atom_symbols": [atom.GetSymbol() for atom in mol.GetAtoms()],
        "mol_binary_b64": base64.b64encode(mol.ToBinary()).decode("ascii"),
        "conformers": conformers,
    }


def _encode(value):
    if not isinstance(value, Chem.Mol):
        return {"is_mol": False, "type": type(value).__name__}
    return _encode_mol(value)


policy = json.loads(sys.argv[1])
runtime = {}
if policy.get("report_runtime"):
    try:
        import rdkit
        runtime["rdkit_file"] = getattr(rdkit, "__file__", None)
        with open(rdkit.__file__, "rb") as handle:
            runtime["rdkit_sha256"] = hashlib.sha256(handle.read()).hexdigest()
        from rdkit.Chem import rdchem as _rdchem
        runtime["rdkit_rdchem_file"] = getattr(_rdchem, "__file__", None)
        with open(_rdchem.__file__, "rb") as handle:
            runtime["rdkit_rdchem_sha256"] = hashlib.sha256(handle.read()).hexdigest()
    except BaseException as exc:
        runtime["error"] = type(exc).__name__ + ": " + str(exc)
payload = sys.stdin.buffer.read()
digest = hashlib.sha256(payload).hexdigest()
expected = policy.get("expected_sha256")
if expected is not None and digest != expected:
    raise SystemExit("payload digest does not match the expected frozen SHA256")

obj = _RestrictedUnpickler(io.BytesIO(payload)).load()
result = {
    "payload_sha256": digest,
    "type": type(obj).__name__,
    "is_tuple": isinstance(obj, tuple),
}
if policy.get("report_runtime"):
    result["runtime"] = runtime
if isinstance(obj, tuple):
    result["tuple_len"] = len(obj)
    if len(obj) == 2:
        result["items"] = [_encode(obj[0]), _encode(obj[1])]
print(json.dumps(result))
"""


def _validate_candidate_id(candidate_id: str | os.PathLike[str]) -> str:
    value = prep._require_text(
        candidate_id, "candidate_id", code=runner.CASF_TUPLE_INVALID
    )
    if not _CANDIDATE_ID.fullmatch(value):
        raise prep.PreparationError(
            runner.CASF_TUPLE_INVALID,
            "candidate_id must be a single safe filename component",
            candidate_id=value,
        )
    return value


class RealCASFLoader:
    """Concrete ``CASFTwoMolTupleLoader`` for SHA-pinned synthetic/approved tuples.

    ``load`` never retries and never touches a path outside ``input_dir``.  A
    symlinked candidate file is rejected.  The role check is intentionally the
    frozen SF-1A shape (37 atoms, 18 heavy, 19 H, C15H19N2O, net charge +1, one
    conformer), so a Mol0/Mol1 swap fails closed with ``LIGAND_ROLE_INVALID``.
    """

    def __init__(
        self,
        input_dir: str | os.PathLike[str],
        *,
        expected_sha256_by_candidate: collections.abc.Mapping[str, str] | None = None,
        expected_filename_by_candidate: collections.abc.Mapping[str, str] | None = None,
        user_site: str | os.PathLike[str] | None = None,
    ) -> None:
        self._input_dir = Path(input_dir)
        if expected_sha256_by_candidate is None:
            self._expected_by_candidate: dict[str, str] | None = None
        else:
            if not isinstance(expected_sha256_by_candidate, collections.abc.Mapping):
                raise TypeError("expected_sha256_by_candidate must be a mapping")
            self._expected_by_candidate = dict(expected_sha256_by_candidate)
        if expected_filename_by_candidate is None:
            self._filename_by_candidate: dict[str, str] | None = None
        else:
            if not isinstance(expected_filename_by_candidate, collections.abc.Mapping):
                raise TypeError("expected_filename_by_candidate must be a mapping")
            validated_filenames: dict[str, str] = {}
            for candidate_id, filename in expected_filename_by_candidate.items():
                validated_id = _validate_candidate_id(candidate_id)
                validated_filename = _validate_filename(filename)
                frozen_filename = FROZEN_CANDIDATE_FILENAMES.get(validated_id)
                if (
                    frozen_filename is not None
                    and validated_filename != frozen_filename
                ):
                    raise prep.PreparationError(
                        runner.CASF_TUPLE_INVALID,
                        f"candidate {validated_id} filename must be the frozen "
                        f"manifest file {frozen_filename!r}; got "
                        f"{validated_filename!r}",
                        candidate_id=validated_id,
                    )
                validated_filenames[validated_id] = validated_filename
            self._filename_by_candidate = validated_filenames
        self._user_site = Path(user_site) if user_site is not None else None
        self.runtime_identity: dict[str, str] = {}

    @property
    def input_dir(self) -> Path:
        """Return the configured input directory (never modified)."""

        return self._input_dir

    def _filename_for(self, candidate: str) -> str:
        if self._filename_by_candidate is not None:
            if candidate not in self._filename_by_candidate:
                raise prep.PreparationError(
                    runner.CASF_FILE_SHA_MISMATCH,
                    "candidate is not present in expected_filename_by_candidate",
                    candidate_id=candidate,
                )
            filename = _validate_filename(self._filename_by_candidate[candidate])
        elif candidate in FROZEN_CANDIDATE_FILENAMES:
            filename = _validate_filename(FROZEN_CANDIDATE_FILENAMES[candidate])
        else:
            filename = _validate_filename(candidate)
        frozen_filename = FROZEN_CANDIDATE_FILENAMES.get(candidate)
        if frozen_filename is not None and filename != frozen_filename:
            raise prep.PreparationError(
                runner.CASF_TUPLE_INVALID,
                f"candidate {candidate} filename must be the frozen manifest file "
                f"{frozen_filename!r}; got {filename!r}",
                candidate_id=candidate,
            )
        return filename

    def candidate_path(self, candidate_id: str) -> Path:
        """Return the deterministic frozen-manifest path without touching the FS."""

        candidate = _validate_candidate_id(candidate_id)
        return self._input_dir / self._filename_for(candidate)

    def load(self, *, candidate_id: str, expected_sha256: str) -> Any:
        """Load and validate one SHA-bound two-molecule tuple."""

        candidate = _validate_candidate_id(candidate_id)
        # Isolation and pinned-runtime identity are verified before any input
        # bytes are read (and before bwrap would be invoked).
        user_site, approved = self._verify_runtime_and_isolation(candidate)
        pin = prep._require_sha256(
            expected_sha256,
            "expected_sha256",
            code=runner.CASF_FILE_SHA_MISMATCH,
        )
        if self._expected_by_candidate is not None:
            if candidate not in self._expected_by_candidate:
                raise prep.PreparationError(
                    runner.CASF_FILE_SHA_MISMATCH,
                    "candidate is not present in expected_sha256_by_candidate",
                    candidate_id=candidate,
                )
            mapping_pin = prep._require_sha256(
                self._expected_by_candidate[candidate],
                f"expected_sha256_by_candidate[{candidate!r}]",
                code=runner.CASF_FILE_SHA_MISMATCH,
            )
            if mapping_pin != pin:
                raise prep.PreparationError(
                    runner.CASF_FILE_SHA_MISMATCH,
                    "expected SHA does not match expected_sha256_by_candidate",
                    candidate_id=candidate,
                )

        target = self.candidate_path(candidate)
        self._assert_single_file_inside_input_dir(target, candidate)
        data, actual_sha = self._read_pinned(target, pin, candidate)

        extra_paths = (user_site,)
        try:
            raw_result = iso._run_child(
                _CASF_CHILD,
                policy={
                    "apply_rlimits": True,
                    "memory_bytes": iso.DEFAULT_MEMORY_BYTES,
                    "cpu_seconds": iso.DEFAULT_CPU_SECONDS,
                    "block_network": True,
                    "block_writes": True,
                    "allowed": {
                        module: list(names)
                        for module, names in iso.REAL_INPUT_ALLOWLIST.items()
                    },
                    "extra_paths": list(extra_paths),
                    "expected_sha256": pin,
                    "report_runtime": True,
                },
                payload=data,
                limits=iso.LoadLimits(),
                isolation="bwrap",
            )
        except iso.IsolatedPickleError as exc:
            code = (
                runner.CASF_FILE_SHA_MISMATCH
                if "digest" in str(exc).lower()
                else runner.CASF_TUPLE_INVALID
            )
            raise prep.PreparationError(
                code,
                f"isolated CASF unpickling failed: {exc}",
                candidate_id=candidate,
            ) from exc

        result = self._parse_child_result(raw_result, candidate)
        self._verify_child_runtime(result, candidate, user_site, approved)
        if result["payload_sha256"] != actual_sha:
            raise prep.PreparationError(
                runner.CASF_FILE_SHA_MISMATCH,
                "isolated payload digest does not match the read file bytes",
                candidate_id=candidate,
            )
        if result.get("is_tuple") is not True or result.get("tuple_len") != 2:
            raise prep.PreparationError(
                runner.CASF_TUPLE_INVALID,
                "CASF payload must be exactly a two-tuple (Mol0 ligand, Mol1 pocket)",
                candidate_id=candidate,
            )
        items = result.get("items")
        if not isinstance(items, list) or len(items) != 2:
            raise prep.PreparationError(
                runner.CASF_TUPLE_INVALID,
                "isolated CASF result did not carry two molecule items",
                candidate_id=candidate,
            )
        ligand = self._decode_mol(
            items[0],
            role="ligand",
            role_code=runner.LIGAND_ROLE_INVALID,
            candidate_id=candidate,
        )
        pocket = self._decode_mol(
            items[1],
            role="pocket",
            role_code=runner.POCKET_ROLE_INVALID,
            candidate_id=candidate,
        )
        self._verify_ligand_role(ligand, candidate)
        self._verify_pocket_role(pocket, candidate)
        return runner.CASFTwoMolTuple(
            candidate_id=candidate,
            file_sha256=actual_sha,
            ligand_molecule=ligand,
            pocket_molecule=pocket,
        )

    def _verify_runtime_and_isolation(
        self, candidate: str
    ) -> tuple[str, dict[str, str]]:
        try:
            identity = iso.verify_default_identity()
            if self._user_site is not None:
                user_site = str(self._user_site)
            else:
                user_site = self._rdkit_extra_paths(candidate)[0]
            approved = iso.assert_runtime_matches(user_site)
            iso.require_os_isolation()
        except iso.IsolationUnavailableError as exc:
            raise prep.PreparationError(
                runner.CASF_TUPLE_INVALID,
                "OS-level isolation (bwrap) is unavailable; refusing to read "
                "CASF input bytes",
                candidate_id=candidate,
            ) from exc
        except iso.LoaderIdentityError as exc:
            raise prep.PreparationError(
                runner.CASF_TUPLE_INVALID,
                f"pinned RDKit runtime identity check failed: {exc}",
                candidate_id=candidate,
            ) from exc
        except OSError as exc:
            raise prep.PreparationError(
                runner.CASF_TUPLE_INVALID,
                f"pinned RDKit runtime identity files are unreadable: {exc}",
                candidate_id=candidate,
            ) from exc
        self.runtime_identity = {**identity.as_dict(), **approved}
        return str(Path(user_site).resolve()), approved

    def _verify_child_runtime(
        self,
        result: dict[str, Any],
        candidate: str,
        user_site: str,
        approved: dict[str, str],
    ) -> None:
        runtime = result.get("runtime")
        if not isinstance(runtime, dict):
            raise prep.PreparationError(
                runner.CASF_TUPLE_INVALID,
                "isolated CASF loader did not report its RDKit runtime identity",
                candidate_id=candidate,
            )
        if runtime.get("error"):
            raise prep.PreparationError(
                runner.CASF_TUPLE_INVALID,
                f"isolated CASF loader could not report its RDKit runtime: "
                f"{runtime.get('error')}",
                candidate_id=candidate,
            )
        if runtime.get("rdkit_sha256") != approved.get("rdkit_init_sha256"):
            raise prep.PreparationError(
                runner.CASF_TUPLE_INVALID,
                "isolated child imported a different rdkit __init__.py than the "
                "pinned runtime",
                candidate_id=candidate,
            )
        if runtime.get("rdkit_rdchem_sha256") != approved.get("rdkit_rdchem_so_sha256"):
            raise prep.PreparationError(
                runner.CASF_TUPLE_INVALID,
                "isolated child imported a different rdkit rdchem native module than "
                "the pinned runtime",
                candidate_id=candidate,
            )
        approved_site = Path(user_site).resolve()
        for field in ("rdkit_file", "rdkit_rdchem_file"):
            value = runtime.get(field)
            if not isinstance(value, str) or not value:
                raise prep.PreparationError(
                    runner.CASF_TUPLE_INVALID,
                    f"isolated child did not report {field}",
                    candidate_id=candidate,
                )
            try:
                resolved = Path(value).resolve()
            except OSError as exc:
                raise prep.PreparationError(
                    runner.CASF_TUPLE_INVALID,
                    f"isolated child reported a malformed {field}: {exc}",
                    candidate_id=candidate,
                ) from exc
            if not resolved.is_relative_to(approved_site):
                raise prep.PreparationError(
                    runner.CASF_TUPLE_INVALID,
                    "isolated child imported RDKit outside the approved user_site",
                    candidate_id=candidate,
                )

    def _assert_single_file_inside_input_dir(
        self, target: Path, candidate: str
    ) -> None:
        if not target.exists() and not target.is_symlink():
            legacy = self._input_dir / f"{candidate}{_PICKLE_SUFFIX}"
            if legacy.exists() or legacy.is_symlink():
                raise prep.PreparationError(
                    runner.CASF_TUPLE_INVALID,
                    "candidate file must use the extensionless frozen manifest "
                    "filename; a .pickle-only file is rejected",
                    candidate_id=candidate,
                )
        if target.is_symlink():
            raise prep.PreparationError(
                runner.CASF_TUPLE_INVALID,
                "candidate file must not be a symlink",
                candidate_id=candidate,
            )
        try:
            input_root = self._input_dir.resolve(strict=True)
            resolved = target.resolve(strict=True)
        except OSError as exc:
            raise prep.PreparationError(
                runner.CASF_TUPLE_INVALID,
                f"candidate file is missing or unreadable: {exc}",
                candidate_id=candidate,
            ) from exc
        if not resolved.is_relative_to(input_root) or resolved.parent != input_root:
            raise prep.PreparationError(
                runner.CASF_TUPLE_INVALID,
                "candidate path escapes input_dir",
                candidate_id=candidate,
            )
        if not resolved.is_file():
            raise prep.PreparationError(
                runner.CASF_TUPLE_INVALID,
                "candidate path is not a regular file",
                candidate_id=candidate,
            )

    def _read_pinned(
        self, target: Path, expected_sha256: str, candidate: str
    ) -> tuple[bytes, str]:
        try:
            data = target.read_bytes()
        except OSError as exc:
            raise prep.PreparationError(
                runner.CASF_TUPLE_INVALID,
                f"cannot read candidate pickle: {exc}",
                candidate_id=candidate,
            ) from exc
        actual = hashlib.sha256(data).hexdigest()
        if actual != expected_sha256:
            raise prep.PreparationError(
                runner.CASF_FILE_SHA_MISMATCH,
                "CASF file SHA-256 does not match expected_sha256",
                candidate_id=candidate,
            )
        return data, actual

    def _rdkit_extra_paths(self, candidate: str) -> tuple[str, ...]:
        Chemistry = prep._rdkit_chem()
        del Chemistry
        try:
            import rdkit
        except Exception as exc:  # pragma: no cover - guarded by _rdkit_chem
            raise prep.PreparationError(
                runner.CASF_TUPLE_INVALID,
                f"cannot locate RDKit for isolated loading: {exc}",
                candidate_id=candidate,
            ) from exc
        module_file = getattr(rdkit, "__file__", None)
        if module_file:
            site_packages = Path(module_file).resolve().parent.parent
        else:
            paths = list(getattr(rdkit, "__path__", ()))
            if not paths:
                raise prep.PreparationError(
                    runner.CASF_TUPLE_INVALID,
                    "cannot locate RDKit package path for isolated loading",
                    candidate_id=candidate,
                )
            site_packages = Path(paths[0]).resolve().parent
        return (str(site_packages),)

    def _parse_child_result(self, raw: str, candidate: str) -> dict[str, Any]:
        lines = [line for line in raw.splitlines() if line.strip()]
        if not lines:
            raise prep.PreparationError(
                runner.CASF_TUPLE_INVALID,
                "isolated CASF loader returned no metadata",
                candidate_id=candidate,
            )
        try:
            result = json.loads(lines[-1])
        except json.JSONDecodeError as exc:
            raise prep.PreparationError(
                runner.CASF_TUPLE_INVALID,
                f"isolated CASF loader returned invalid metadata: {exc}",
                candidate_id=candidate,
            ) from exc
        if not isinstance(result, dict):
            raise prep.PreparationError(
                runner.CASF_TUPLE_INVALID,
                "isolated CASF loader metadata is not an object",
                candidate_id=candidate,
            )
        return result

    def _decode_mol(
        self,
        description: Any,
        *,
        role: str,
        role_code: str,
        candidate_id: str,
    ) -> Any:
        if not isinstance(description, dict):
            raise prep.PreparationError(
                runner.CASF_TUPLE_INVALID,
                f"Mol{0 if role == 'ligand' else 1} metadata is malformed",
                candidate_id=candidate_id,
            )
        if description.get("is_mol") is not True:
            raise prep.PreparationError(
                role_code,
                f"Mol{0 if role == 'ligand' else 1} is not an RDKit Mol "
                f"(got {description.get('type')!r})",
                candidate_id=candidate_id,
            )
        atom_count = description.get("atom_count")
        symbols = description.get("atom_symbols")
        if (
            not isinstance(atom_count, int)
            or isinstance(atom_count, bool)
            or atom_count < 0
            or not isinstance(symbols, list)
            or len(symbols) != atom_count
            or any(not isinstance(symbol, str) for symbol in symbols)
        ):
            raise prep.PreparationError(
                runner.CASF_TUPLE_INVALID,
                f"Mol{0 if role == 'ligand' else 1} atom metadata is malformed",
                candidate_id=candidate_id,
            )
        encoded = description.get("mol_binary_b64")
        if not isinstance(encoded, str):
            raise prep.PreparationError(
                runner.CASF_TUPLE_INVALID,
                f"Mol{0 if role == 'ligand' else 1} binary is missing",
                candidate_id=candidate_id,
            )
        try:
            binary = base64.b64decode(encoded.encode("ascii"), validate=True)
        except (ValueError, binascii.Error) as exc:
            raise prep.PreparationError(
                runner.CASF_TUPLE_INVALID,
                f"Mol{0 if role == 'ligand' else 1} binary is not valid base64",
                candidate_id=candidate_id,
            ) from exc
        Chemistry = prep._rdkit_chem()
        try:
            molecule = Chemistry.Mol(binary)
        except Exception as exc:
            raise prep.PreparationError(
                runner.CASF_TUPLE_INVALID,
                f"Mol{0 if role == 'ligand' else 1} binary cannot be decoded: {exc}",
                candidate_id=candidate_id,
            ) from exc
        if molecule is None:
            raise prep.PreparationError(
                runner.CASF_TUPLE_INVALID,
                f"Mol{0 if role == 'ligand' else 1} binary decoded to None",
                candidate_id=candidate_id,
            )
        actual_symbols = [atom.GetSymbol() for atom in molecule.GetAtoms()]
        if molecule.GetNumAtoms() != atom_count or actual_symbols != symbols:
            raise prep.PreparationError(
                runner.CASF_TUPLE_INVALID,
                f"Mol{0 if role == 'ligand' else 1} atom order/count changed",
                candidate_id=candidate_id,
            )
        self._restore_conformers(molecule, description, role, candidate_id)
        return molecule

    def _restore_conformers(
        self,
        molecule: Any,
        description: dict[str, Any],
        role: str,
        candidate_id: str,
    ) -> None:
        conformers = description.get("conformers")
        if not isinstance(conformers, list):
            raise prep.PreparationError(
                runner.CASF_TUPLE_INVALID,
                f"{role} conformer metadata is malformed",
                candidate_id=candidate_id,
            )
        try:
            from rdkit.Geometry import Point3D
        except Exception as exc:  # pragma: no cover - guarded by RDKit
            raise prep.PreparationError(
                runner.CASF_TUPLE_INVALID,
                f"cannot import RDKit geometry: {exc}",
                candidate_id=candidate_id,
            ) from exc
        Chemistry = prep._rdkit_chem()
        try:
            molecule.RemoveAllConformers()
        except Exception as exc:
            raise prep.PreparationError(
                runner.CASF_TUPLE_INVALID,
                f"cannot reset {role} conformers: {exc}",
                candidate_id=candidate_id,
            ) from exc
        atom_count = molecule.GetNumAtoms()
        for index, item in enumerate(conformers):
            if not isinstance(item, dict):
                raise prep.PreparationError(
                    runner.CASF_TUPLE_INVALID,
                    f"{role} conformer {index} is malformed",
                    candidate_id=candidate_id,
                )
            positions = item.get("positions")
            if not isinstance(positions, list) or len(positions) != atom_count:
                raise prep.PreparationError(
                    runner.CASF_TUPLE_INVALID,
                    f"{role} conformer {index} has wrong position count",
                    candidate_id=candidate_id,
                )
            conformer = Chemistry.Conformer(atom_count)
            conformer.Set3D(bool(item.get("is3d", True)))
            identifier = item.get("id")
            if isinstance(identifier, int) and not isinstance(identifier, bool):
                conformer.SetId(identifier)
            for atom_index, position in enumerate(positions):
                if not isinstance(position, (list, tuple)) or len(position) != 3:
                    raise prep.PreparationError(
                        runner.CASF_TUPLE_INVALID,
                        f"{role} conformer {index} position is malformed",
                        candidate_id=candidate_id,
                    )
                try:
                    values = [float(value) for value in position]
                except (TypeError, ValueError) as exc:
                    raise prep.PreparationError(
                        runner.CASF_TUPLE_INVALID,
                        f"{role} conformer {index} position is not numeric",
                        candidate_id=candidate_id,
                    ) from exc
                if not all(math.isfinite(value) for value in values):
                    raise prep.PreparationError(
                        runner.CASF_TUPLE_INVALID,
                        f"{role} conformer {index} position is not finite",
                        candidate_id=candidate_id,
                    )
                conformer.SetAtomPosition(
                    atom_index, Point3D(values[0], values[1], values[2])
                )
            try:
                molecule.AddConformer(conformer, assignId=False)
            except Exception as exc:
                raise prep.PreparationError(
                    runner.CASF_TUPLE_INVALID,
                    f"cannot add {role} conformer {index}: {exc}",
                    candidate_id=candidate_id,
                ) from exc

    def _verify_ligand_role(self, ligand: Any, candidate: str) -> None:
        expected_counts = dict(prep.EXPECTED_CANDIDATE_ELEMENT_COUNTS)
        symbols = [atom.GetSymbol() for atom in ligand.GetAtoms()]
        counts: dict[str, int] = {}
        for symbol in symbols:
            counts[symbol] = counts.get(symbol, 0) + 1
        heavy_count = ligand.GetNumAtoms() - counts.get("H", 0)
        charge = sum(atom.GetFormalCharge() for atom in ligand.GetAtoms())
        if (
            ligand.GetNumAtoms() != prep.EXPECTED_CANDIDATE_ATOM_COUNT
            or heavy_count != prep.EXPECTED_CANDIDATE_HEAVY_ATOM_COUNT
            or counts.get("H", 0) != prep.EXPECTED_CANDIDATE_HYDROGEN_ATOM_COUNT
            or counts != expected_counts
            or charge != prep.EXPECTED_NET_CHARGE
        ):
            raise prep.PreparationError(
                runner.LIGAND_ROLE_INVALID,
                "Mol0 ligand does not satisfy the frozen 37-atom/18-heavy/"
                "19-H/C15H19N2O/+1 SF-1A shape",
                candidate_id=candidate,
            )
        if ligand.GetNumConformers() < 1:
            raise prep.PreparationError(
                runner.LIGAND_ROLE_INVALID,
                "Mol0 ligand has no conformer",
                candidate_id=candidate,
            )
        conformer = ligand.GetConformer()
        if conformer.GetNumAtoms() != ligand.GetNumAtoms():
            raise prep.PreparationError(
                runner.LIGAND_ROLE_INVALID,
                "Mol0 ligand conformer does not cover every atom",
                candidate_id=candidate,
            )
        try:
            positions = [
                conformer.GetAtomPosition(index)
                for index in range(ligand.GetNumAtoms())
            ]
        except Exception as exc:
            raise prep.PreparationError(
                runner.LIGAND_ROLE_INVALID,
                f"Mol0 ligand coordinates are incomplete: {exc}",
                candidate_id=candidate,
            ) from exc
        if not all(
            math.isfinite(point.x) and math.isfinite(point.y) and math.isfinite(point.z)
            for point in positions
        ):
            raise prep.PreparationError(
                runner.LIGAND_ROLE_INVALID,
                "Mol0 ligand has non-finite coordinates",
                candidate_id=candidate,
            )

    def _verify_pocket_role(self, pocket: Any, candidate: str) -> None:
        if pocket.GetNumAtoms() < 1:
            raise prep.PreparationError(
                runner.POCKET_ROLE_INVALID,
                "Mol1 pocket has no atoms",
                candidate_id=candidate,
            )
        if pocket.GetNumConformers() > 0:
            conformer = pocket.GetConformer()
            if conformer.GetNumAtoms() != pocket.GetNumAtoms():
                raise prep.PreparationError(
                    runner.POCKET_ROLE_INVALID,
                    "Mol1 pocket conformer does not cover every atom",
                    candidate_id=candidate,
                )


def write_synthetic_casf_pickle(
    input_dir: str | os.PathLike[str],
    candidate_id: str,
    mol0: Any,
    mol1: Any,
    *,
    filename: str | None = None,
) -> Path:
    """Write a synthetic ``(ligand, pocket)`` pickle and return its path.

    Test-only helper.  The default filename is the extensionless frozen
    manifest ``file`` value (never ``.pickle``); an explicit extensionless
    ``filename`` override is available for synthetic candidate ids only.
    """

    candidate = _validate_candidate_id(candidate_id)
    if filename is None:
        name = FROZEN_CANDIDATE_FILENAMES.get(candidate, candidate)
    else:
        name = _validate_filename(filename)
        frozen_filename = FROZEN_CANDIDATE_FILENAMES.get(candidate)
        if frozen_filename is not None and name != frozen_filename:
            raise prep.PreparationError(
                runner.CASF_TUPLE_INVALID,
                f"candidate {candidate} filename must be the frozen manifest file "
                f"{frozen_filename!r}; got {name!r}",
                candidate_id=candidate,
            )
    directory = Path(input_dir)
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / name
    target.write_bytes(pickle.dumps((mol0, mol1), protocol=4))
    return target
