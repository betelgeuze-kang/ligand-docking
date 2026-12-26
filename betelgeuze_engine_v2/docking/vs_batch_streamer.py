"""Deterministic chunked GPU-ILS batch streamer with Checkpoint v2 (Wave 10C Phase A).

Schema: ``betelgeuze.vs_streaming_checkpoint/2.0.0`` (frozen Day-0 contract).
Public API: ``stream_vs_batch(cases, ...)`` and alias ``run_streaming_vs(...)``.
Legacy v1 checkpoints are rejected fail-closed with ``checkpoint_version_mismatch``.
"""

from __future__ import annotations
import hashlib
import json
import os
import re
import subprocess
import time
from pathlib import Path
from typing import Any, Mapping, Sequence

STREAMER_SCHEMA_ID = "betelgeuze.engine_v2_vs_batch_streamer/1.0.0"
CHECKPOINT_FORMAT_VERSION = "2.0.0"
CHECKPOINT_SCHEMA_ID = "betelgeuze.vs_streaming_checkpoint/2.0.0"
DEFAULT_VRAM_CAP_GIB = 12.8
DEFAULT_MAX_WORKGROUPS_PER_WAVE = 4096
R4_SCHEMA_ID = "betelgeuze.rescorer_r4_pose_vs/1.0.0"
CLAIM_FLAGS = {
    "claim_safe": False,
    "calibrated": False,
    "scientifically_validated": False,
    "scientific_validity_green": False,
    "product_qualified": False,
}
_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
_VALID_CHECKPOINT_ERROR_CODES = frozenset(
    {
        "checkpoint_version_mismatch",
        "checkpoint_signature_mismatch",
        "checkpoint_corrupted",
        "checkpoint_duplicate_batch",
    }
)
CHECKPOINT_ERROR_CODES = (
    "checkpoint_version_mismatch",
    "checkpoint_signature_mismatch",
    "checkpoint_corrupted",
    "checkpoint_duplicate_batch",
)
HEADER_REQUIRED_FIELDS = (
    "type",
    "schema_id",
    "checkpoint_format_version",
    "receptor_sha256",
    "ligand_manifest_sha256",
    "pocket_sha256",
    "engine_build_sha256",
    "rescorer_weights_sha256",
    "feature_schema_version",
    "store_top_pose_coords",
    "signature",
    "signature_sha256",
)
BATCH_REQUIRED_FIELDS = ("type", "batch_index", "case_ids", "results", "result_sha256")


class CheckpointError(ValueError):
    def __init__(self, message: str, error_code: str | None = None) -> None:
        text = str(message)
        if error_code is None:
            prefix = text.split(":", 1)[0].strip()
            if prefix in _VALID_CHECKPOINT_ERROR_CODES:
                error_code = prefix
        self.error_code = error_code
        super().__init__(text)


class VramCapExceeded(RuntimeError):
    """Raised when observed/projected VRAM exceeds the configured cap."""


class RescorerR4Error(ValueError):
    """Fail-closed R4-PoseVS weights/feature/native error."""


def _cp_error(code: str, detail: str) -> CheckpointError:
    return CheckpointError(f"{code}: {detail}", error_code=code)


def _canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _validate_sha256(value: Any, name: str, *, allow_none: bool = False) -> str | None:
    if value is None:
        if allow_none:
            return None
        raise ValueError(f"{name} must be a lowercase 64-hex SHA-256")
    if not isinstance(value, str) or not _HEX64_RE.match(value):
        raise ValueError(f"{name} must be a lowercase 64-hex SHA-256")
    return value


def _plain_json_value(value: Any) -> Any:
    if value is None or isinstance(value, (bool, str)):
        return value
    if isinstance(value, int) and not isinstance(value, bool):
        return int(value)
    if isinstance(value, float):
        return float(value)
    try:
        import numpy as np

        if isinstance(value, np.ndarray):
            arr = np.ascontiguousarray(value, dtype=np.float64)
            return {
                "shape": list(arr.shape),
                "f64_sha256": _sha256_bytes(arr.tobytes()),
            }
        if isinstance(value, np.generic):
            return value.item()
    except Exception:
        pass
    if isinstance(value, Mapping):
        return {
            str(k): _plain_json_value(v)
            for k, v in sorted(value.items(), key=lambda kv: str(kv[0]))
        }
    if isinstance(value, (list, tuple)):
        return [_plain_json_value(v) for v in value]
    if isinstance(value, bytes):
        return {"bytes_sha256": _sha256_bytes(value)}
    return str(value)


def _array_sha256(values: Any) -> str:
    import numpy as np

    arr = np.ascontiguousarray(np.asarray(values, dtype=np.float64))
    return _sha256_bytes(arr.tobytes())


def compute_engine_build_sha256() -> str:
    native_sha: str | None = None
    try:
        import betelgeuze_engine_v2_native as native

        path = Path(str(getattr(native, "__file__", "")))
        if path.is_file() and path.suffix == ".so":
            native_sha = _sha256_file(path)
        elif path.is_file():
            so_files = sorted(p for p in path.parent.glob("*.so") if p.is_file())
            if so_files:
                h = hashlib.sha256()
                for so in so_files:
                    h.update(so.read_bytes())
                native_sha = h.hexdigest()
            else:
                native_sha = _sha256_file(path)
    except Exception:
        native_sha = None
    hip_sha: str | None = None
    try:
        env_path = os.environ.get("BETELGEUZE_HIP_ILS_PROVIDER_LIBRARY")
        if env_path and Path(env_path).is_file():
            hip_sha = _sha256_file(Path(env_path))
    except Exception:
        hip_sha = None
    return _sha256_text(_canonical_json([native_sha, hip_sha]))


def canonical_pocket_sha256(pocket: Mapping[str, Any]) -> str:
    if (
        not isinstance(pocket, Mapping)
        or "center" not in pocket
        or "size" not in pocket
    ):
        raise ValueError("pocket must be a mapping with center and size")
    center = list(pocket["center"])
    size = list(pocket["size"])
    if len(center) != 3 or len(size) != 3:
        raise ValueError("pocket center/size must have length 3")
    vals = []
    for v in center + size:
        fv = float(v)
        if not (fv == fv and abs(fv) != float("inf")):
            raise ValueError("pocket center/size must be finite")
        vals.append(fv)
    return _sha256_text(_canonical_json({"center": vals[:3], "size": vals[3:]}))


def _case_ligand_content_sha256(case: Mapping[str, Any]) -> str:
    for key in ("ligand_content_sha256", "ligand_sha256"):
        val = case.get(key)
        if isinstance(val, str) and _HEX64_RE.match(val):
            return val
    for pkey in ("ligand_path", "sdf_path", "ligand_sdf_path"):
        pval = case.get(pkey)
        if pval and Path(str(pval)).is_file():
            return _sha256_file(Path(str(pval)))
    content = {}
    for key in (
        "smiles",
        "ligand_smiles",
        "ligand_sdf",
        "ligand_content",
        "ref_coords",
        "coordinates",
        "heavy_mask",
        "bonds",
        "rotatable_bonds",
    ):
        if key in case and case[key] is not None:
            content[key] = _plain_json_value(case[key])
    if not content:
        content = {"case_id": str(case.get("case_id", ""))}
    return _sha256_text(_canonical_json(content))


def ligand_manifest_sha256(
    pairs: Sequence[tuple[str, str]] | Sequence[Mapping[str, Any]],
) -> str:
    entries = list(pairs)
    rows: list[list[str]] = []
    if entries and all(isinstance(item, Mapping) for item in entries):
        for idx, case in enumerate(entries):
            rows.append(
                [
                    str(case.get("case_id", f"case_{idx}")),
                    _case_ligand_content_sha256(case),
                ]
            )
    else:
        for item in entries:
            if isinstance(item, (list, tuple)) and len(item) == 2:
                rows.append([str(item[0]), str(item[1])])
            else:
                raise ValueError(
                    "ligand_manifest_sha256 expects (case_id, sha) pairs or case mappings"
                )
    return _sha256_text(_canonical_json(rows))


def _derive_receptor_sha256(
    cases: Sequence[Mapping[str, Any]],
    receptor_sha256: str | None,
    receptor_path: str | os.PathLike[str] | None,
) -> str:
    if receptor_sha256 is not None:
        return str(_validate_sha256(receptor_sha256, "receptor_sha256"))
    if receptor_path is not None:
        p = Path(receptor_path)
        if not p.is_file():
            raise ValueError(f"receptor_path not found: {p}")
        return _sha256_file(p)
    if cases:
        first = cases[0]
        val = first.get("receptor_sha256")
        if isinstance(val, str) and _HEX64_RE.match(val):
            return val
        for pkey in ("receptor_path", "receptor_pdb_path", "receptor_file"):
            pval = first.get(pkey)
            if pval and Path(str(pval)).is_file():
                return _sha256_file(Path(str(pval)))
        for ckey in ("receptor_pdb", "receptor_content"):
            cval = first.get(ckey)
            if isinstance(cval, (str, bytes)):
                return _sha256_bytes(
                    cval.encode("utf-8") if isinstance(cval, str) else cval
                )
        session = first.get("scorer_v2_session") or first.get("session")
        if session is not None:
            try:
                typing = getattr(session, "typing", None)
                for attr in ("rec_heavy_coords", "rec_all_coords"):
                    arr = getattr(typing, attr, None) if typing is not None else None
                    if arr is not None:
                        import numpy as np

                        a = np.ascontiguousarray(np.asarray(arr, dtype=np.float64))
                        return _sha256_bytes(a.tobytes())
                receptor = getattr(session, "receptor", None)
                if receptor is not None:
                    import numpy as np

                    arr = np.asarray(receptor.coordinates_np[0], dtype=np.float64)
                    return _sha256_bytes(np.ascontiguousarray(arr).tobytes())
            except Exception:
                pass
        receptor_bits = {
            str(k): _plain_json_value(v)
            for k, v in first.items()
            if str(k).startswith("receptor")
        }
        if receptor_bits:
            return _sha256_text(_canonical_json(receptor_bits))
    return _sha256_text(_canonical_json({"receptor": "unspecified"}))


def _derive_pocket_sha256(
    cases: Sequence[Mapping[str, Any]],
    pocket: Mapping[str, Any] | None,
    pocket_sha256: str | None,
) -> str:
    if pocket_sha256 is not None:
        return str(_validate_sha256(pocket_sha256, "pocket_sha256"))
    if pocket is not None:
        return canonical_pocket_sha256(pocket)
    if cases:
        first = cases[0]
        p = first.get("pocket")
        if isinstance(p, Mapping) and "center" in p and "size" in p:
            return canonical_pocket_sha256(p)
        if "pocket_center" in first and "pocket_size" in first:
            return canonical_pocket_sha256(
                {"center": first["pocket_center"], "size": first["pocket_size"]}
            )
    return canonical_pocket_sha256({"center": [0.0, 0.0, 0.0], "size": [0.0, 0.0, 0.0]})


def _resolve_r4_weights(
    weights_path: str | os.PathLike[str] | None, feature_schema_version: str | None
) -> tuple[str | None, str | None]:
    if weights_path is None:
        if feature_schema_version is not None and not isinstance(
            feature_schema_version, str
        ):
            raise ValueError("feature_schema_version must be a string or None")
        return None, None
    p = Path(weights_path)
    if not p.is_file():
        raise RescorerR4Error(f"rescorer_r4_unavailable: weights file not found: {p}")
    try:
        raw = p.read_bytes()
        payload = json.loads(raw.decode("utf-8"))
    except Exception as exc:
        raise RescorerR4Error(
            f"rescorer_r4_unavailable: cannot parse weights JSON: {exc}"
        ) from exc
    if not isinstance(payload, Mapping):
        raise RescorerR4Error("rescorer_r4_unavailable: weights JSON must be a mapping")
    schema = payload.get("schema_id")
    if not isinstance(schema, str) or not schema:
        raise RescorerR4Error(
            "rescorer_r4_unavailable: weights JSON missing string schema_id"
        )
    if schema != R4_SCHEMA_ID:
        raise RescorerR4Error(
            f"rescorer_r4_unavailable: unexpected weights schema_id {schema!r}"
        )
    if feature_schema_version is not None:
        if not isinstance(feature_schema_version, str) or not feature_schema_version:
            raise ValueError(
                "feature_schema_version must be a non-empty string when provided"
            )
        fsv = feature_schema_version
    else:
        fsv = schema
    return _sha256_bytes(raw), fsv


def _query_rocm_vram_gib() -> float | None:
    try:
        proc = subprocess.run(
            ["rocm-smi", "--showmeminfo", "vram"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except Exception:
        return None
    for line in (proc.stdout or "").splitlines():
        if "VRAM Total Used Memory" in line or "Used Memory" in line:
            nums = []
            for token in line.replace("|", " ").replace(":", " ").split():
                try:
                    nums.append(float(token.replace(",", "")))
                except ValueError:
                    continue
            if nums:
                value = nums[-1]
                return float(value) / (1024.0**3) if value > 1.0e6 else float(value)
    return None


def _rounded_f32_coords(coords: Any) -> list[list[float]]:
    import numpy as np

    arr = np.asarray(coords, dtype=np.float64)
    if arr.ndim != 2 or arr.shape[1] != 3 or arr.shape[0] < 1:
        raise _cp_error(
            "checkpoint_corrupted", "top-pose coordinates must be finite Nx3"
        )
    if not np.isfinite(arr).all():
        raise _cp_error(
            "checkpoint_corrupted", "top-pose coordinates contain non-finite values"
        )
    return np.asarray(arr, dtype=np.float32).astype(np.float64).tolist()


def _validate_pose_record(pose: Any, *, store_top_pose_coords: bool) -> None:
    if not isinstance(pose, Mapping):
        raise _cp_error("checkpoint_corrupted", "pose entry is not a mapping")
    if not store_top_pose_coords:
        return
    if "coordinates" not in pose:
        raise _cp_error(
            "checkpoint_corrupted",
            "store_top_pose_coords=True but ok pose missing coordinates",
        )
    coords = pose["coordinates"]
    if not isinstance(coords, (list, tuple)) or not coords:
        raise _cp_error(
            "checkpoint_corrupted", "stored coordinates must be non-empty Nx3"
        )
    for row in coords:
        if not isinstance(row, (list, tuple)) or len(row) != 3:
            raise _cp_error(
                "checkpoint_corrupted", "stored coordinates must have 3 columns"
            )
        for v in row:
            if (
                isinstance(v, bool)
                or not isinstance(v, (int, float))
                or not (float(v) == float(v) and abs(float(v)) != float("inf"))
            ):
                raise _cp_error(
                    "checkpoint_corrupted", "stored coordinates must be finite numbers"
                )
    if (
        "total_score" not in pose
        or isinstance(pose["total_score"], bool)
        or not isinstance(pose["total_score"], (int, float))
    ):
        raise _cp_error(
            "checkpoint_corrupted", "stored pose missing finite total_score"
        )
    ts = float(pose["total_score"])
    if not (ts == ts and abs(ts) != float("inf")):
        raise _cp_error("checkpoint_corrupted", "stored pose total_score non-finite")
    terms = pose.get("score_terms")
    if not isinstance(terms, Mapping) or "total_score" not in terms:
        raise _cp_error(
            "checkpoint_corrupted", "stored pose missing B0 score_terms/total_score"
        )
    for k, v in terms.items():
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            raise _cp_error("checkpoint_corrupted", f"score_terms.{k} must be numeric")
        fv = float(v)
        if not (fv == fv and abs(fv) != float("inf")):
            raise _cp_error("checkpoint_corrupted", f"score_terms.{k} non-finite")


def _compact_pose(
    pose: Mapping[str, Any], *, store_top_pose_coords: bool = False
) -> dict[str, Any]:
    terms = pose.get("score_terms", {}) or {}
    compact_terms = {}
    for key in sorted(terms):
        val = terms[key]
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            compact_terms[str(key)] = float(val)
    coords = pose.get("coordinates")
    total_score = float(pose.get("total_score", 0.0))
    if store_top_pose_coords:
        compact_terms.setdefault("total_score", total_score)
    compact = {
        "total_score": total_score,
        "b0": total_score,
        "grid_energy": float(pose.get("grid_energy", 0.0)),
        "translation": [float(v) for v in pose.get("translation", [])],
        "quaternion": [float(v) for v in pose.get("quaternion", [])],
        "torsions": [float(v) for v in pose.get("torsions", [])],
        "coordinates_sha256": _array_sha256(coords) if coords is not None else None,
        "score_terms": compact_terms,
    }
    if store_top_pose_coords:
        if coords is None:
            raise _cp_error(
                "checkpoint_corrupted",
                "store_top_pose_coords=True but pose missing coordinates",
            )
        compact["coordinates"] = _rounded_f32_coords(coords)
    if "rescorer_r4" in pose and isinstance(pose["rescorer_r4"], Mapping):
        compact["rescorer_r4"] = dict(pose["rescorer_r4"])
    return compact


def _native_r4_features(case: Mapping[str, Any], pose: Mapping[str, Any]):
    for pk, vk in (
        ("pose_features", "vs_features"),
        ("r4_pose_features", "r4_vs_features"),
        ("r4_features", "r4_features"),
        ("features", "features"),
    ):
        if pk in pose and vk in pose:
            return [float(v) for v in pose[pk]], [float(v) for v in pose[vk]]
    case_feats = case.get("r4_features")
    if isinstance(case_feats, Mapping):
        idx = int(pose.get("index", 0))
        entry_feats = case_feats.get(str(idx + 1)) or case_feats.get(idx)
        if (
            isinstance(entry_feats, Mapping)
            and "pose_features" in entry_feats
            and "vs_features" in entry_feats
        ):
            return [float(v) for v in entry_feats["pose_features"]], [
                float(v) for v in entry_feats["vs_features"]
            ]
    return None


def _compute_r4_for_pose(
    case: Mapping[str, Any],
    pose: Mapping[str, Any],
    weights_path: Path,
    r2_cache: dict[int, Any],
) -> dict[str, Any]:
    feats = _native_r4_features(case, pose)
    if feats is None:
        try:
            import numpy as np
            from betelgeuze_engine_v2.docking.rescorer_r4_pose_vs import (
                extract_pose_feature_vectors,
            )

            session = case.get("scorer_v2_session") or case.get("session")
            if session is None:
                raise ValueError(
                    "case missing scorer_v2_session for R4 feature extraction"
                )
            key = id(session)
            if key not in r2_cache:
                from betelgeuze_engine_v2.docking.rescorer_r2 import R2ComplexContext

                r2_cache[key] = R2ComplexContext.from_prepared(
                    session.receptor,
                    session.ligand,
                    session,
                    ligand_reference_coordinates=session.ligand.coordinates_np[0],
                )
            coords = pose.get("coordinates")
            if coords is None:
                raise ValueError("pose missing coordinates for R4 feature extraction")
            base = float(pose.get("total_score", pose.get("b0", 0.0)))
            arr = extract_pose_feature_vectors(
                r2_cache[key],
                [np.asarray(coords, dtype=np.float64)],
                base_scores=[base],
                scorer=None,
            )
            if arr.shape != (1, 35):
                raise ValueError(f"unexpected R4 feature shape {arr.shape}")
            feats = ([float(v) for v in arr[0]], [float(v) for v in arr[0]])
        except Exception as exc:
            raise RescorerR4Error(
                f"rescorer_r4_unavailable: feature extraction failed: {exc}"
            ) from exc
    try:
        import betelgeuze_engine_v2_native as native

        fn = getattr(native, "score_r4_pose_vs_batch", None)
        if fn is None:
            raise ValueError("native score_r4_pose_vs_batch unavailable")
        out = fn(
            str(weights_path), [{"pose_features": feats[0], "vs_features": feats[1]}]
        )
        if not out or not isinstance(out[0], Mapping):
            raise ValueError("native R4 returned invalid output")
        return {
            k: out[0][k]
            for k in (
                "pose_score",
                "predicted_pKd",
                "vs_rank_score",
                "confidence_tier",
                "applicability_warning",
            )
        }
    except Exception as exc:
        raise RescorerR4Error(
            f"rescorer_r4_unavailable: native inference failed: {exc}"
        ) from exc


def _compact_case_result(
    case_id: str,
    provider_out: Mapping[str, Any],
    *,
    store_top_k: int = 1,
    store_top_pose_coords: bool = False,
    case: Mapping[str, Any] | None = None,
    r4_weights_path: Path | None = None,
    r2_cache: dict[int, Any] | None = None,
) -> dict[str, Any]:
    results = provider_out.get("results", []) or []
    res = results[0] if results else {}
    poses = res.get("poses", []) or []
    k = max(1, int(store_top_k))
    compact_poses = []
    for p in poses[:k]:
        if r4_weights_path is not None:
            if case is None:
                raise RescorerR4Error(
                    "rescorer_r4_unavailable: missing case for feature extraction"
                )
            if isinstance(p, Mapping):
                p = dict(p)
                p["rescorer_r4"] = _compute_r4_for_pose(
                    case, p, r4_weights_path, r2_cache if r2_cache is not None else {}
                )
        compact_poses.append(
            _compact_pose(p, store_top_pose_coords=store_top_pose_coords)
        )
    return {
        "case_id": str(case_id),
        "status": "ok" if res else "empty",
        "n_poses": len(poses),
        "top_k": compact_poses,
        "summary": {
            "total_mc_evals": int(
                provider_out.get("summary", {}).get("total_mc_evals", 0)
            ),
            "total_workgroups": int(
                provider_out.get("summary", {}).get("total_workgroups", 0)
            ),
            "pack_factor": int(provider_out.get("summary", {}).get("pack_factor", 1)),
        },
        "result_sha256": _sha256_text(
            _canonical_json({"case_id": str(case_id), "poses": compact_poses})
        ),
    }


def validate_checkpoint_header_v2(header: Any) -> dict[str, Any]:
    if not isinstance(header, Mapping):
        raise _cp_error("checkpoint_corrupted", "checkpoint header must be a mapping")
    fmt = header.get("checkpoint_format_version")
    schema = header.get("schema_id")
    if fmt != CHECKPOINT_FORMAT_VERSION or schema != CHECKPOINT_SCHEMA_ID:
        raise _cp_error(
            "checkpoint_version_mismatch",
            f"unsupported checkpoint schema_id={schema!r} checkpoint_format_version={fmt!r}; expected {CHECKPOINT_SCHEMA_ID} / {CHECKPOINT_FORMAT_VERSION}",
        )
    if header.get("type") != "header":
        raise _cp_error("checkpoint_signature_mismatch", "header type must be 'header'")
    missing = [f for f in HEADER_REQUIRED_FIELDS if f not in header]
    if missing:
        raise _cp_error(
            "checkpoint_signature_mismatch",
            f"header missing required fields: {missing}",
        )
    for field in (
        "receptor_sha256",
        "ligand_manifest_sha256",
        "pocket_sha256",
        "signature_sha256",
    ):
        if not isinstance(header.get(field), str) or not _HEX64_RE.match(header[field]):
            raise _cp_error(
                "checkpoint_signature_mismatch",
                f"header field {field} must be lowercase 64-hex",
            )
    if (
        not isinstance(header.get("engine_build_sha256"), str)
        or not header["engine_build_sha256"]
    ):
        raise _cp_error(
            "checkpoint_signature_mismatch",
            "header field engine_build_sha256 must be a non-empty string",
        )
    if header.get("rescorer_weights_sha256") is not None and (
        not isinstance(header["rescorer_weights_sha256"], str)
        or not _HEX64_RE.match(header["rescorer_weights_sha256"])
    ):
        raise _cp_error(
            "checkpoint_signature_mismatch", "header rescorer_weights_sha256 invalid"
        )
    if header.get("feature_schema_version") is not None and (
        not isinstance(header["feature_schema_version"], str)
        or not header["feature_schema_version"]
    ):
        raise _cp_error(
            "checkpoint_signature_mismatch",
            "header feature_schema_version must be non-empty str or null",
        )
    if not isinstance(header.get("store_top_pose_coords"), bool):
        raise _cp_error(
            "checkpoint_signature_mismatch", "header store_top_pose_coords must be bool"
        )
    sig = header.get("signature")
    if not isinstance(sig, Mapping):
        raise _cp_error(
            "checkpoint_signature_mismatch", "header signature must be a mapping"
        )
    if _sha256_text(_canonical_json(dict(sig))) != header["signature_sha256"]:
        raise _cp_error(
            "checkpoint_signature_mismatch", "header signature_sha256 mismatch"
        )
    return dict(header)


def _parse_checkpoint_lines(path: Path):
    raw = path.read_bytes()
    if not raw or not raw.strip():
        raise _cp_error("checkpoint_corrupted", "checkpoint file is empty")
    parts = raw.split(b"\n")
    trailing_fragment = False
    if raw.endswith(b"\n"):
        complete = parts[:-1]
    else:
        complete = parts[:-1]
        tail = parts[-1]
        if tail:
            try:
                json.loads(tail.decode("utf-8"))
                complete = complete + [tail]
            except Exception:
                trailing_fragment = True
    header = None
    batches: dict[int, dict[str, Any]] = {}
    for line_no, raw_line in enumerate(complete, start=1):
        if raw_line.strip() == b"":
            raise _cp_error("checkpoint_corrupted", f"empty complete line {line_no}")
        try:
            obj = json.loads(raw_line.decode("utf-8"))
        except Exception as exc:
            raise _cp_error(
                "checkpoint_corrupted", f"unparseable complete line {line_no}: {exc}"
            ) from exc
        if not isinstance(obj, Mapping):
            raise _cp_error(
                "checkpoint_corrupted", f"line {line_no} is not a JSON object"
            )
        if line_no == 1:
            header = dict(obj)
            continue
        if obj.get("type") == "batch":
            missing = [f for f in BATCH_REQUIRED_FIELDS if f not in obj]
            if missing:
                raise _cp_error(
                    "checkpoint_corrupted",
                    f"batch line {line_no} missing fields: {missing}",
                )
            bi = obj.get("batch_index")
            if isinstance(bi, bool) or not isinstance(bi, int) or bi < 0:
                raise _cp_error(
                    "checkpoint_corrupted",
                    f"batch line {line_no} has invalid batch_index",
                )
            if bi in batches:
                raise _cp_error(
                    "checkpoint_duplicate_batch",
                    f"duplicate batch_index {bi} at line {line_no}",
                )
            if not isinstance(obj.get("case_ids"), list) or not isinstance(
                obj.get("results"), list
            ):
                raise _cp_error(
                    "checkpoint_corrupted",
                    f"batch line {line_no} case_ids/results must be lists",
                )
            if not isinstance(obj.get("result_sha256"), str):
                raise _cp_error(
                    "checkpoint_corrupted",
                    f"batch line {line_no} missing result_sha256",
                )
            if obj["result_sha256"] != _sha256_text(_canonical_json(obj["results"])):
                raise _cp_error(
                    "checkpoint_corrupted", f"batch {bi} result_sha256 mismatch"
                )
            batches[bi] = dict(obj)
        else:
            raise _cp_error(
                "checkpoint_corrupted",
                f"line {line_no} has unexpected type {obj.get('type')!r}",
            )
    if header is None:
        raise _cp_error(
            "checkpoint_version_mismatch",
            "missing header line / checkpoint_format_version",
        )
    header = validate_checkpoint_header_v2(header)
    for bi, batch in batches.items():
        for rec in batch["results"]:
            if not isinstance(rec, Mapping):
                raise _cp_error(
                    "checkpoint_corrupted", f"batch {bi} result is not a mapping"
                )
            top_k = rec.get("top_k", [])
            if not isinstance(top_k, list):
                raise _cp_error(
                    "checkpoint_corrupted", f"batch {bi} top_k must be a list"
                )
            if rec.get("status") == "ok" and header["store_top_pose_coords"]:
                if not top_k:
                    raise _cp_error(
                        "checkpoint_corrupted",
                        f"batch {bi} ok record missing top_k poses",
                    )
                for pose in top_k:
                    _validate_pose_record(pose, store_top_pose_coords=True)
    return header, batches, trailing_fragment


def _append_jsonl(path: Path, obj: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (
        json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n"
    )
    with path.open("a", encoding="utf-8") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())


def _rewrite_checkpoint(
    path: Path, header: Mapping[str, Any], batches: Mapping[int, Mapping[str, Any]]
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as handle:
        handle.write(
            json.dumps(
                dict(header), sort_keys=True, separators=(",", ":"), ensure_ascii=True
            )
            + "\n"
        )
        for idx in sorted(batches):
            handle.write(
                json.dumps(
                    dict(batches[idx]),
                    sort_keys=True,
                    separators=(",", ":"),
                    ensure_ascii=True,
                )
                + "\n"
            )
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)


def _batch_plan(n_cases: int, batch_size: int) -> list[tuple[int, int]]:
    plan = []
    start = 0
    while start < n_cases:
        end = min(n_cases, start + max(1, int(batch_size)))
        plan.append((start, end))
        start = end
    return plan


def _max_batch_workgroups(exhaustiveness: int) -> int:
    return max(1, int(exhaustiveness) + 2)


def _verify_header_match(old: Mapping[str, Any], expected: Mapping[str, Any]) -> None:
    for field in (
        "schema_id",
        "checkpoint_format_version",
        "receptor_sha256",
        "ligand_manifest_sha256",
        "pocket_sha256",
        "engine_build_sha256",
        "rescorer_weights_sha256",
        "feature_schema_version",
        "store_top_pose_coords",
        "signature_sha256",
    ):
        if old.get(field) != expected.get(field):
            raise _cp_error(
                "checkpoint_signature_mismatch",
                f"header field {field} mismatch on resume",
            )
    if _canonical_json(dict(old.get("signature", {}))) != _canonical_json(
        dict(expected["signature"])
    ):
        raise _cp_error(
            "checkpoint_signature_mismatch",
            "header signature payload mismatch on resume",
        )


def stream_vs_batch(
    cases,
    *,
    batch_size: int = 128,
    exhaustiveness: int = 4,
    mc_steps: int = 0,
    n_polish: int = 8,
    cluster_rmsd: float = 1.0,
    master_seed: int = 7,
    grid_spacing: float = 0.30,
    grid_margin: float = 3.0,
    grid_precision: str = "f32",
    thread_count: int = 4,
    checkpoint_path=None,
    resume: bool = True,
    max_workgroups_per_wave: int = DEFAULT_MAX_WORKGROUPS_PER_WAVE,
    vram_cap_gib: float = DEFAULT_VRAM_CAP_GIB,
    vram_probe_hook=None,
    progress_callback=None,
    result_callback=None,
    output_jsonl=None,
    max_new_batches=None,
    store_top_k: int = 1,
    async_overlap: bool = False,
    receptor_sha256=None,
    receptor_path=None,
    pocket=None,
    pocket_sha256=None,
    ligand_manifest_sha256=None,
    engine_build_sha256=None,
    rescorer_r4_weights_path=None,
    feature_schema_version=None,
    store_top_pose_coords: bool = False,
):
    if not isinstance(cases, (list, tuple)):
        cases = list(cases)
    case_list = list(cases)
    if not case_list:
        raise ValueError("cases must be non-empty")
    if not isinstance(store_top_pose_coords, bool):
        raise ValueError("store_top_pose_coords must be a bool")
    if not isinstance(async_overlap, bool):
        raise ValueError("async_overlap must be a bool")
    if (
        batch_size < 1
        or vram_cap_gib <= 0.0
        or max_workgroups_per_wave < 1
        or max_workgroups_per_wave > DEFAULT_MAX_WORKGROUPS_PER_WAVE
    ):
        raise ValueError("invalid batch/vram/workgroup limits")
    est_wg = _max_batch_workgroups(int(exhaustiveness))
    max_cases_for_wg = max(1, int(max_workgroups_per_wave) // est_wg)
    effective_batch_size = min(int(batch_size), max_cases_for_wg)
    effective_async_overlap = (
        bool(async_overlap) and int(batch_size) >= 128 and effective_batch_size >= 128
    )
    case_ids = [
        str(case.get("case_id", f"case_{i}")) for i, case in enumerate(case_list)
    ]
    if len(set(case_ids)) != len(case_ids):
        raise ValueError(
            "case_id values must be unique for deterministic checkpointing"
        )
    plan = _batch_plan(len(case_list), effective_batch_size)
    total_batches = len(plan)
    output_path = Path(output_jsonl) if output_jsonl is not None else None
    checkpoint = Path(checkpoint_path) if checkpoint_path is not None else None
    receptor_sha = _derive_receptor_sha256(case_list, receptor_sha256, receptor_path)
    if ligand_manifest_sha256 is not None:
        ligand_manifest_sha = str(
            _validate_sha256(ligand_manifest_sha256, "ligand_manifest_sha256")
        )
    else:
        ligand_manifest_sha = globals()["ligand_manifest_sha256"](case_list)
    pocket_sha = _derive_pocket_sha256(case_list, pocket, pocket_sha256)
    if engine_build_sha256 is not None:
        if not isinstance(engine_build_sha256, str) or not engine_build_sha256:
            raise ValueError("engine_build_sha256 must be a non-empty string")
        engine_sha = engine_build_sha256
    else:
        engine_sha = compute_engine_build_sha256()
    r4_weights_sha, resolved_feature_schema = _resolve_r4_weights(
        rescorer_r4_weights_path, feature_schema_version
    )
    r4_weights_path = (
        Path(rescorer_r4_weights_path) if rescorer_r4_weights_path is not None else None
    )
    signature_payload = {
        "schema_id": STREAMER_SCHEMA_ID,
        "checkpoint_schema_id": CHECKPOINT_SCHEMA_ID,
        "checkpoint_format_version": CHECKPOINT_FORMAT_VERSION,
        "case_ids_sha256": _sha256_text(_canonical_json(case_ids)),
        "n_cases": len(case_ids),
        "effective_batch_size": effective_batch_size,
        "requested_batch_size": int(batch_size),
        "exhaustiveness": int(exhaustiveness),
        "mc_steps": int(mc_steps),
        "n_polish": int(n_polish),
        "cluster_rmsd": float(cluster_rmsd),
        "master_seed": int(master_seed),
        "grid_spacing": float(grid_spacing),
        "grid_margin": float(grid_margin),
        "grid_precision": str(grid_precision),
        "thread_count": int(thread_count),
        "max_workgroups_per_wave": int(max_workgroups_per_wave),
        "store_top_k": int(store_top_k),
        "async_overlap": bool(async_overlap),
        "async_overlap_effective": bool(effective_async_overlap),
        "receptor_sha256": receptor_sha,
        "ligand_manifest_sha256": ligand_manifest_sha,
        "pocket_sha256": pocket_sha,
        "engine_build_sha256": engine_sha,
        "rescorer_weights_sha256": r4_weights_sha,
        "feature_schema_version": resolved_feature_schema,
        "store_top_pose_coords": bool(store_top_pose_coords),
    }
    signature_sha = _sha256_text(_canonical_json(signature_payload))
    header = {
        "type": "header",
        "schema_id": CHECKPOINT_SCHEMA_ID,
        "checkpoint_format_version": CHECKPOINT_FORMAT_VERSION,
        "receptor_sha256": receptor_sha,
        "ligand_manifest_sha256": ligand_manifest_sha,
        "pocket_sha256": pocket_sha,
        "engine_build_sha256": engine_sha,
        "rescorer_weights_sha256": r4_weights_sha,
        "feature_schema_version": resolved_feature_schema,
        "store_top_pose_coords": bool(store_top_pose_coords),
        "signature": signature_payload,
        "signature_sha256": signature_sha,
        **{k: False for k in CLAIM_FLAGS},
    }
    case_id_to_index = {cid: i for i, cid in enumerate(case_ids)}
    completed_batches: dict[int, dict[str, Any]] = {}
    if checkpoint is not None:
        if resume and checkpoint.is_file():
            old_header, old_batches, trailing_fragment = _parse_checkpoint_lines(
                checkpoint
            )
            _verify_header_match(old_header, header)
            for bi, entry in old_batches.items():
                if bi >= total_batches:
                    raise _cp_error(
                        "checkpoint_signature_mismatch",
                        f"checkpoint batch {bi} out of range",
                    )
                start, end = plan[bi]
                if entry.get("case_ids") != case_ids[start:end]:
                    raise _cp_error(
                        "checkpoint_signature_mismatch",
                        f"checkpoint batch {bi} case_ids mismatch",
                    )
            completed_batches = old_batches
            if trailing_fragment:
                _rewrite_checkpoint(checkpoint, old_header, old_batches)
        elif not resume and checkpoint.is_file():
            checkpoint.unlink()
        if not checkpoint.is_file():
            _append_jsonl(checkpoint, header)
    if output_path is not None and not resume and output_path.is_file():
        output_path.unlink()
    from betelgeuze_engine_v2.docking import hip_ils_provider as provider

    r2_cache: dict[int, Any] = {}

    def make_record(
        local_i: int, start: int, provider_out: Mapping[str, Any]
    ) -> dict[str, Any]:
        case = case_list[start + local_i]
        return _compact_case_result(
            case_ids[start + local_i],
            {
                "results": [provider_out["results"][local_i]],
                "summary": provider_out.get("summary", {}),
            },
            store_top_k=int(store_top_k),
            store_top_pose_coords=bool(store_top_pose_coords),
            case=case,
            r4_weights_path=r4_weights_path,
            r2_cache=r2_cache,
        )

    results_by_index: dict[int, dict[str, Any]] = {}
    executed_this_call = 0
    async_executor = None
    async_pending = None
    async_queue = []
    if effective_async_overlap:
        from concurrent.futures import ThreadPoolExecutor

        async_missing = [
            bi for bi in range(total_batches) if bi not in completed_batches
        ]
        if max_new_batches is not None:
            async_missing = async_missing[: int(max_new_batches)]
        async_executor = ThreadPoolExecutor(max_workers=1)
        async_queue = list(async_missing)

        def _search_batch(bi: int):
            s0, e0 = plan[bi]
            prepared_local = provider.prepare_hip_ils_batch(
                case_list[s0:e0],
                exhaustiveness=int(exhaustiveness),
                mc_steps=int(mc_steps),
                n_polish=int(n_polish),
                cluster_rmsd=float(cluster_rmsd),
                master_seed=int(master_seed),
                thread_count=int(thread_count),
                grid_spacing=float(grid_spacing),
                grid_margin=float(grid_margin),
                grid_precision=str(grid_precision),
            )
            state_local = provider.search_prepared_hip_ils(
                prepared_local, grid=None, use_grid_cache=False
            )
            return bi, prepared_local, state_local

    for batch_index in range(total_batches):
        start, end = plan[batch_index]
        if batch_index in completed_batches:
            entry = completed_batches[batch_index]
            if entry.get("case_ids") != case_ids[start:end]:
                raise _cp_error(
                    "checkpoint_signature_mismatch",
                    f"checkpoint batch {batch_index} case_ids mismatch",
                )
            for rec in entry.get("results", []):
                results_by_index[case_id_to_index[rec["case_id"]]] = rec
            continue
        if (
            (not effective_async_overlap)
            and max_new_batches is not None
            and executed_this_call >= int(max_new_batches)
        ):
            continue
        if effective_async_overlap:
            if not async_queue:
                continue
            bi_cur = async_queue.pop(0)
            if bi_cur != batch_index:
                continue
            if async_pending is None:
                _bi0, prepared_cur, state_cur = _search_batch(batch_index)
            else:
                _bi0, prepared_cur, state_cur = async_pending
                async_pending = None
            probe = vram_probe_hook or _query_rocm_vram_gib
            vram_before = probe()
            if vram_before is not None and float(vram_before) > float(vram_cap_gib):
                raise VramCapExceeded(
                    f"VRAM before batch {batch_index} {vram_before:.3f} GiB > cap {vram_cap_gib:.3f} GiB"
                )
            next_pending = (
                async_executor.submit(_search_batch, async_queue[0])
                if async_queue
                else None
            )
            t0 = time.perf_counter()
            provider_out = provider.finalize_prepared_hip_ils(
                prepared_cur, state_cur, polish=True
            )
            elapsed = (
                time.perf_counter()
                - t0
                + float(state_cur.get("search_call_ms", 0.0)) / 1000.0
            )
            if next_pending is not None:
                async_pending = next_pending.result()
            vram_after = probe()
            observed_peak = max(
                [v for v in (vram_before, vram_after) if v is not None], default=None
            )
            if observed_peak is not None and float(observed_peak) > float(vram_cap_gib):
                raise VramCapExceeded(
                    f"VRAM peak after batch {batch_index} {observed_peak:.3f} GiB > cap {vram_cap_gib:.3f} GiB"
                )
            summary = provider_out.get("summary", {})
            wave_wg = int(summary.get("total_workgroups", 0))
            if wave_wg > int(max_workgroups_per_wave):
                raise ValueError(
                    f"provider wave workgroups {wave_wg} exceed cap {max_workgroups_per_wave}"
                )
            records = []
            for local_i, cid in enumerate(case_ids[start:end]):
                rec = make_record(local_i, start, provider_out)
                records.append(rec)
                results_by_index[start + local_i] = rec
                if result_callback is not None:
                    result_callback(cid, rec)
            entry = {
                "type": "batch",
                "batch_index": batch_index,
                "case_start": start,
                "case_end": end,
                "case_ids": case_ids[start:end],
                "results": records,
                "result_sha256": _sha256_text(_canonical_json(records)),
                "execution_ms": float(elapsed * 1000.0),
                "vram_before_gib": vram_before,
                "vram_after_gib": vram_after,
                "provider_summary": {
                    "total_mc_evals": int(summary.get("total_mc_evals", 0)),
                    "total_workgroups": wave_wg,
                    "pack_factor": int(summary.get("pack_factor", 1)),
                    "grid_build_ms": float(summary.get("grid_build_ms", 0.0)),
                    "search_kernel_ms": float(summary.get("search_kernel_ms", 0.0)),
                    "cpu_polish_ms": float(summary.get("total_cpu_polish_ms", 0.0)),
                    "grid_bytes": int(summary.get("grid_bytes", 0)),
                },
                "async_overlapped": True,
            }
            completed_batches[batch_index] = entry
            executed_this_call += 1
            if checkpoint is not None:
                _append_jsonl(checkpoint, entry)
            if progress_callback is not None:
                progress_callback(
                    {
                        "batch_index": batch_index,
                        "total_batches": total_batches,
                        "cases_done": end,
                        "n_cases": len(case_list),
                        "execution_ms": entry["execution_ms"],
                        "wave_workgroups": wave_wg,
                        "vram_after_gib": vram_after,
                    }
                )
            continue
        batch_cases = case_list[start:end]
        prepared = provider.prepare_hip_ils_batch(
            batch_cases,
            exhaustiveness=int(exhaustiveness),
            mc_steps=int(mc_steps),
            n_polish=int(n_polish),
            cluster_rmsd=float(cluster_rmsd),
            master_seed=int(master_seed),
            thread_count=int(thread_count),
            grid_spacing=float(grid_spacing),
            grid_margin=float(grid_margin),
            grid_precision=str(grid_precision),
        )
        probe = vram_probe_hook or _query_rocm_vram_gib
        vram_before = probe()
        if vram_before is not None and float(vram_before) > float(vram_cap_gib):
            raise VramCapExceeded(
                f"VRAM before batch {batch_index} {vram_before:.3f} GiB > cap {vram_cap_gib:.3f} GiB"
            )
        t0 = time.perf_counter()
        provider_out = provider.execute_prepared_hip_ils(
            prepared, grid=None, use_grid_cache=False, polish=True
        )
        elapsed = time.perf_counter() - t0
        vram_after = probe()
        observed_peak = max(
            [v for v in (vram_before, vram_after) if v is not None], default=None
        )
        if observed_peak is not None and float(observed_peak) > float(vram_cap_gib):
            raise VramCapExceeded(
                f"VRAM peak after batch {batch_index} {observed_peak:.3f} GiB > cap {vram_cap_gib:.3f} GiB"
            )
        summary = provider_out.get("summary", {})
        wave_wg = int(summary.get("total_workgroups", 0))
        if wave_wg > int(max_workgroups_per_wave):
            raise ValueError(
                f"provider wave workgroups {wave_wg} exceed cap {max_workgroups_per_wave}"
            )
        records = []
        for local_i, cid in enumerate(case_ids[start:end]):
            rec = make_record(local_i, start, provider_out)
            records.append(rec)
            results_by_index[start + local_i] = rec
            if result_callback is not None:
                result_callback(cid, rec)
        entry = {
            "type": "batch",
            "batch_index": batch_index,
            "case_start": start,
            "case_end": end,
            "case_ids": case_ids[start:end],
            "results": records,
            "result_sha256": _sha256_text(_canonical_json(records)),
            "execution_ms": float(elapsed * 1000.0),
            "vram_before_gib": vram_before,
            "vram_after_gib": vram_after,
            "provider_summary": {
                "total_mc_evals": int(summary.get("total_mc_evals", 0)),
                "total_workgroups": wave_wg,
                "pack_factor": int(summary.get("pack_factor", 1)),
                "grid_build_ms": float(summary.get("grid_build_ms", 0.0)),
                "search_kernel_ms": float(summary.get("search_kernel_ms", 0.0)),
                "cpu_polish_ms": float(summary.get("total_cpu_polish_ms", 0.0)),
                "grid_bytes": int(summary.get("grid_bytes", 0)),
            },
        }
        completed_batches[batch_index] = entry
        executed_this_call += 1
        if checkpoint is not None:
            _append_jsonl(checkpoint, entry)
        if progress_callback is not None:
            progress_callback(
                {
                    "batch_index": batch_index,
                    "total_batches": total_batches,
                    "cases_done": end,
                    "n_cases": len(case_list),
                    "execution_ms": entry["execution_ms"],
                    "wave_workgroups": wave_wg,
                    "vram_after_gib": vram_after,
                }
            )
    if async_executor is not None:
        async_executor.shutdown(wait=True)
    ordered_results = [results_by_index[i] for i in sorted(results_by_index)]
    batch_entries = [completed_batches[i] for i in sorted(completed_batches)]
    execution_ms_total = float(
        sum(float(b.get("execution_ms", 0.0)) for b in batch_entries)
    )
    vram_values = [
        float(v)
        for b in batch_entries
        for v in (b.get("vram_before_gib"), b.get("vram_after_gib"))
        if v is not None
    ]
    max_wave_wg = max(
        (
            int(b.get("provider_summary", {}).get("total_workgroups", 0))
            for b in batch_entries
        ),
        default=0,
    )
    total_mc_evals = sum(
        int(b.get("provider_summary", {}).get("total_mc_evals", 0))
        for b in batch_entries
    )
    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_out = output_path.with_suffix(output_path.suffix + ".tmp")
        with tmp_out.open("w", encoding="utf-8") as handle:
            for rec in ordered_results:
                handle.write(
                    json.dumps(
                        rec, sort_keys=True, separators=(",", ":"), ensure_ascii=True
                    )
                    + "\n"
                )
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_out, output_path)
    complete = len(ordered_results) == len(case_list)
    results_hash = _sha256_text(_canonical_json(ordered_results))
    checkpoint_sha = (
        _sha256_file(checkpoint)
        if checkpoint is not None and checkpoint.is_file()
        else None
    )
    return {
        "schema_id": STREAMER_SCHEMA_ID,
        "checkpoint_schema_id": CHECKPOINT_SCHEMA_ID,
        "checkpoint_format_version": CHECKPOINT_FORMAT_VERSION,
        "completed": bool(complete),
        "n_cases": len(case_list),
        "n_completed": len(ordered_results),
        "total_batches": total_batches,
        "batches_completed": len(batch_entries),
        "batches_executed_this_call": int(executed_this_call),
        "effective_batch_size": effective_batch_size,
        "async_overlap_requested": bool(async_overlap),
        "async_overlap_effective": bool(effective_async_overlap),
        "total_mc_evals": int(total_mc_evals),
        "total_batch_execution_ms": float(execution_ms_total),
        "max_wave_workgroups": int(max_wave_wg),
        "max_observed_vram_gib": float(max(vram_values)) if vram_values else None,
        "signature_sha256": signature_sha,
        "header": {k: header[k] for k in HEADER_REQUIRED_FIELDS},
        "checkpoint_path": str(checkpoint) if checkpoint is not None else None,
        "checkpoint_sha256": checkpoint_sha,
        "output_jsonl": str(output_path) if output_path is not None else None,
        "results": ordered_results,
        "results_sha256": results_hash,
        "max_workgroups_per_wave": int(max_workgroups_per_wave),
        "vram_cap_gib": float(vram_cap_gib),
        "rescorer_r4": {
            "enabled": r4_weights_path is not None,
            "weights_path": str(r4_weights_path)
            if r4_weights_path is not None
            else None,
            "rescorer_weights_sha256": r4_weights_sha,
            "feature_schema_version": resolved_feature_schema,
        },
        "claim_flags": dict(CLAIM_FLAGS),
        "claim_safe": False,
        "calibrated": False,
        "scientifically_validated": False,
    }


def run_streaming_vs(cases, **kwargs):
    return stream_vs_batch(cases, **kwargs)


canonical_json_text = _canonical_json
sha256_text = _sha256_text
sha256_file = _sha256_file
parse_checkpoint_v2 = _parse_checkpoint_lines
rewrite_checkpoint_v2 = _rewrite_checkpoint
validate_pose_record = _validate_pose_record


__all__ = [
    "CHECKPOINT_ERROR_CODES",
    "CHECKPOINT_FORMAT_VERSION",
    "CHECKPOINT_SCHEMA_ID",
    "HEADER_REQUIRED_FIELDS",
    "STREAMER_SCHEMA_ID",
    "DEFAULT_VRAM_CAP_GIB",
    "DEFAULT_MAX_WORKGROUPS_PER_WAVE",
    "CheckpointError",
    "RescorerR4Error",
    "VramCapExceeded",
    "canonical_json_text",
    "sha256_text",
    "sha256_file",
    "compute_engine_build_sha256",
    "canonical_pocket_sha256",
    "ligand_manifest_sha256",
    "validate_checkpoint_header_v2",
    "parse_checkpoint_v2",
    "rewrite_checkpoint_v2",
    "validate_pose_record",
    "stream_vs_batch",
    "run_streaming_vs",
]
