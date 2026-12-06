"""Permanent semantic claims for generated /tmp fixtures; no physical issuer.

The fixed purpose, exact six fake keys and a separate immutable input recipe
form the filename. Software/profile/request/output/budget/lease declarations
are routing metadata only. The input recipe authenticates no actual molecule,
original key, source eligibility, lease, budget or physical execution right.
An uncertain create/write/fsync never removes or makes a claim reusable.
Exclusion covers the same fixed generated registry inode/namespace only. A
different registry is a separate fixture namespace, not global replay proof.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat
import threading

PURPOSE = "same_saved185_serial_1_then_2_cpu_singlepoint"
KEY_ROLES = ("nm", "native", "legacy", "internal", "receptor", "cross")
INPUT_FIELDS = frozenset({"schema", "frame_id", "coordinate_encoding",
    "receptor_nm_hex", "ligand_nm_hex", "reference_receptor_nm_hex",
    "physical_input_source_sha256", "packet_source_bytes_sha256", "saved_cache_payload_bytes_sha256",
    "ligand_parameter_bytes_sha256", "ligand_topology_bytes_sha256", "ligand_physical_source_bytes_sha256"})
ROUTING_FIELDS = frozenset({"output", "request_sha256", "run_id", "profiles",
    "software_namespace", "software_sha256", "budget_declaration", "timestamp",
    "lease_declaration"})
MAX_INPUT_BYTES = 16 * 1024
MAX_ROUTING_BYTES = 4 * 1024
MAX_CLAIM_BYTES = 32 * 1024


class SemanticClaimRefusal(ValueError):
    pass


class ClaimAlreadyExists(SemanticClaimRefusal):
    pass


class PhysicalIssuanceBlocked(RuntimeError):
    pass


def need(ok, label):
    if not ok:
        raise SemanticClaimRefusal(label)


def plain(value):
    if type(value) is dict:
        need(all(type(key) is str for key in value), "plain JSON string fields required")
        for item in value.values():
            plain(item)
    elif type(value) is list:
        for item in value:
            plain(item)
    elif type(value) is float:
        need(math.isfinite(value), "finite plain JSON value required")
    else:
        need(value is None or type(value) in (str, int, bool), "exact plain JSON types required")


def wire(value):
    plain(value)
    return (json.dumps(value, sort_keys=True, ensure_ascii=False,
                       separators=(",", ":"), allow_nan=False) + "\n").encode()


def decode(blob):
    need(type(blob) is bytes and len(blob) <= MAX_CLAIM_BYTES, "bounded claim bytes required")
    def pairs(rows):
        result = {}
        for key, value in rows:
            need(key not in result, "duplicate JSON field refused")
            result[key] = value
        return result
    def invalid(token):
        raise SemanticClaimRefusal("nonfinite JSON token refused: " + token)
    try:
        value = json.loads(blob, object_pairs_hook=pairs, parse_constant=invalid)
    except SemanticClaimRefusal:
        raise
    except (ValueError, UnicodeError) as error:
        raise SemanticClaimRefusal("plain canonical JSON claim required") from error
    plain(value)
    need(wire(value) == blob, "exact canonical JSON bytes required")
    return value


def sha(blob):
    return hashlib.sha256(blob).hexdigest()


def digest(value):
    need(type(value) is str and re.fullmatch("[0-9a-f]{64}", value) is not None,
         "exact lowercase SHA256 required")
    return value


def immutable_generated_input(value):
    """Generated physical-input metadata; source hashes mean input bytes.

    No provider/module/wheel hash or prepared model identity is an input field.
    Byte-source labels are declarations, not proof of actual source authority.
    """
    plain(value)
    need(type(value) is dict and set(value) == INPUT_FIELDS, "exact generated immutable input fields required")
    need(value["schema"] == "generated_semantic_immutable_input/1"
         and type(value["schema"]) is str
         and type(value["frame_id"]) is str and value["frame_id"] == "GENERATED_FAKE"
         and value["coordinate_encoding"] == "binary64_hex_nm"
         and type(value["coordinate_encoding"]) is str, "fixed generated input schema/frame/encoding required")
    for name in INPUT_FIELDS:
        if name.endswith("_sha256"):
            digest(value[name])
    for name in ("receptor_nm_hex", "ligand_nm_hex", "reference_receptor_nm_hex"):
        rows = value[name]
        need(type(rows) is list and 1 <= len(rows) <= 16, "bounded generated coordinate metadata required")
        for row in rows:
            need(type(row) is list and len(row) == 3, "exact generated coordinate triples required")
            for text in row:
                need(type(text) is str and len(text) <= 64, "plain bounded binary64 hex required")
                try:
                    number = float.fromhex(text)
                except (ValueError, OverflowError) as error:
                    raise SemanticClaimRefusal("binary64 hex coordinate metadata required") from error
                need(math.isfinite(number) and number.hex() == text, "canonical finite binary64 hex required")
    need(len(value["receptor_nm_hex"]) == len(value["reference_receptor_nm_hex"]),
         "generated receptor reference coverage required")
    need(len(wire(value)) <= MAX_INPUT_BYTES, "bounded immutable input recipe required")
    return json.loads(wire(value))


def semantic_identity(original_six_fake_keys, immutable_input):
    need(type(original_six_fake_keys) is dict
         and all(type(key) is str for key in original_six_fake_keys), "plain fake key role names required")
    need(set(original_six_fake_keys) == set(KEY_ROLES), "exact six fake original key roles required")
    for value in original_six_fake_keys.values():
        digest(value)
    recipe = immutable_generated_input(immutable_input)
    return {"purpose": PURPOSE, "immutable_input_sha256": sha(wire(recipe)),
            "original_six_fake_keys": json.loads(wire(original_six_fake_keys))}


def routing(value):
    plain(value)
    need(type(value) is dict and set(value) <= ROUTING_FIELDS, "exact optional routing metadata fields required")
    need(len(wire(value)) <= MAX_ROUTING_BYTES, "bounded routing metadata required")
    return json.loads(wire(value))


def identity(st):
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


def registry_path(value):
    need(type(value) is str, "plain absolute generated registry path required")
    path = Path(value)
    need(path.is_absolute() and path != Path("/tmp") and path.is_relative_to("/tmp")
         and "engine-v2-isolated-physical-lease-registry" not in path.parts
         and path.resolve(strict=True) == path and not path.is_symlink(),
         "canonical existing generated /tmp registry only")
    observed = os.stat(path, follow_symlinks=False)
    need(stat.S_ISDIR(observed.st_mode) and observed.st_uid == os.geteuid()
         and not observed.st_mode & 0o077, "owner-only generated registry directory required")
    return path, (observed.st_dev, observed.st_ino)


def _registry_fd(path, expected):
    current, actual = registry_path(str(path))
    need(actual == expected, "generated registry identity changed")
    fd = os.open(current, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        st = os.fstat(fd)
        need((st.st_dev, st.st_ino) == expected and stat.S_ISDIR(st.st_mode)
             and st.st_uid == os.geteuid() and not st.st_mode & 0o077,
             "exact held generated registry directory required")
    except BaseException:
        os.close(fd)
        raise
    return fd


@dataclass(frozen=True, slots=True)
class GeneratedClaimReceipt:
    path: str
    bytes: int
    sha256: str
    semantic_campaign_sha256: str
    immutable_input_sha256: str
    file_device: int
    file_inode: int
    generated_registry_only: bool = True
    physical_authority: bool = False
    runtime_capability_issued: bool = False
    actual_original_keys_authenticated: bool = False
    actual_global_lease_authenticated: bool = False


class GeneratedSemanticCampaignClaim:
    """One owner attempt. Existing or uncertain claims are never removed."""

    def __init__(self, registry, *, original_six_fake_keys, immutable_input, routing_metadata=None):
        self._registry, self._registry_identity = registry_path(registry)
        self._identity_bytes = wire(semantic_identity(original_six_fake_keys, immutable_input))
        self._input_bytes = wire(immutable_generated_input(immutable_input))
        self._routing_bytes = wire(routing({} if routing_metadata is None else routing_metadata))
        self._pid, self._thread = os.getpid(), threading.get_ident()
        self._attempted, self._created = False, False
        self._status, self._receipt, self.cleanup_errors = "UNATTEMPTED", None, []

    @property
    def semantic_campaign_sha256(self):
        return sha(self._identity_bytes)

    @property
    def path(self):
        return self._registry / (self.semantic_campaign_sha256 + ".json")

    @property
    def status(self):
        return self._status

    def acquire(self):
        need((os.getpid(), threading.get_ident()) == (self._pid, self._thread),
             "only creating owner PID/thread may attempt generated claim")
        need(not self._attempted, "generated claim attempt is terminal; no retry")
        self._attempted = True
        self._status = "ATTEMPTED_NO_RETRY"
        ident = decode(self._identity_bytes)
        document = {"schema": "generated_semantic_campaign_claim/1",
            "semantic_identity": ident, "immutable_input": decode(self._input_bytes),
            "semantic_campaign_sha256": self.semantic_campaign_sha256,
            "routing_metadata": decode(self._routing_bytes),
            "creator": {"pid": self._pid, "thread": self._thread},
            "no_retry": True, "generated_registry_only": True,
            "physical_authority": False, "runtime_capability_issued": False,
            "actual_original_keys_authenticated": False, "actual_global_lease_authenticated": False}
        blob = wire(document)
        need(len(blob) <= MAX_CLAIM_BYTES, "bounded complete generated claim required")
        directory_fd = file_fd = None
        primary = None
        receipt = None
        try:
            directory_fd = _registry_fd(self._registry, self._registry_identity)
            flags = os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK
            try:
                file_fd = os.open(self.path.name, flags, 0o600, dir_fd=directory_fd)
            except FileExistsError as error:
                self._status = "EXISTING_PERMANENT_NO_RETRY"
                raise ClaimAlreadyExists("semantic generated claim already exists; routing cannot grant replay") from error
            self._created = True
            self._status = "UNCERTAIN_PERMANENT_NO_RETRY"
            opened = os.fstat(file_fd)
            need(stat.S_ISREG(opened.st_mode) and opened.st_uid == os.geteuid()
                 and not opened.st_mode & 0o077 and opened.st_nlink == 1,
                 "new private regular single-link claim required")
            view = memoryview(blob)
            while view:
                written = os.write(file_fd, view)
                need(type(written) is int and 0 < written <= len(view), "positive bounded generated claim write required")
                view = view[written:]
            os.fsync(file_fd)
            before_read = os.fstat(file_fd)
            os.lseek(file_fd, 0, os.SEEK_SET)
            observed = bytearray()
            while len(observed) <= MAX_CLAIM_BYTES:
                chunk = os.read(file_fd, min(4096, MAX_CLAIM_BYTES + 1 - len(observed)))
                if not chunk:
                    break
                observed.extend(chunk)
            need(bytes(observed) == blob and decode(bytes(observed)) == document,
                 "complete generated claim bytes changed")
            after_read = os.fstat(file_fd)
            need(identity(before_read) == identity(after_read), "held generated claim changed during readback")
            os.fsync(directory_fd)
            # File timestamp resolution can be coarser than a same-tick edit.
            # Reobserve bytes after directory fsync while the original FD is
            # still held; metadata equality alone is not content continuity.
            final_blob = os.pread(file_fd, MAX_CLAIM_BYTES + 1, 0)
            need(final_blob == blob and decode(final_blob) == document,
                 "final held generated claim bytes changed")
            final = os.fstat(file_fd)
            named = os.stat(self.path.name, dir_fd=directory_fd, follow_symlinks=False)
            _, current_registry = registry_path(str(self._registry))
            need(current_registry == self._registry_identity and stat.S_ISREG(named.st_mode)
                 and identity(final) == identity(after_read) == identity(named)
                 and final.st_nlink == 1,
                 "generated claim file/path/registry identity changed")
            receipt = GeneratedClaimReceipt(str(self.path), len(blob), sha(blob),
                self.semantic_campaign_sha256, ident["immutable_input_sha256"], final.st_dev, final.st_ino)
        except BaseException as error:
            primary = error
            if self._created:
                self._status = "UNCERTAIN_PERMANENT_NO_RETRY"
        finally:
            for fd in (file_fd, directory_fd):
                if fd is not None:
                    try:
                        os.close(fd)
                    except BaseException as error:
                        self.cleanup_errors.append({"type": type(error).__name__, "message": str(error)[:512]})
                        if primary is None:
                            primary = error
                        if self._created:
                            self._status = "UNCERTAIN_PERMANENT_NO_RETRY"
        if primary is not None:
            raise primary
        self._receipt, self._status = receipt, "DURABLE_GENERATED_PERMANENT_NO_RETRY"
        return receipt


def inspect_generated_claim(registry, *, original_six_fake_keys, immutable_input):
    """Cold structure/identity read only; no durability or live lease proof."""
    path, expected_registry = registry_path(registry)
    expected = semantic_identity(original_six_fake_keys, immutable_input)
    name = sha(wire(expected)) + ".json"
    directory_fd = _registry_fd(path, expected_registry)
    file_fd = None
    try:
        initial = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
        need(stat.S_ISREG(initial.st_mode) and initial.st_size <= MAX_CLAIM_BYTES,
             "bounded regular generated claim before open required")
        file_fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK,
                          dir_fd=directory_fd)
        before = os.fstat(file_fd)
        need(stat.S_ISREG(before.st_mode) and before.st_uid == os.geteuid()
             and not before.st_mode & 0o077 and before.st_nlink == 1
             and identity(initial) == identity(before), "exact private generated claim FD required")
        chunks, length = [], 0
        while length <= MAX_CLAIM_BYTES:
            chunk = os.read(file_fd, min(4096, MAX_CLAIM_BYTES + 1 - length))
            if not chunk:
                break
            chunks.append(chunk)
            length += len(chunk)
        after = os.fstat(file_fd)
        named = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
        _, current_registry = registry_path(registry)
        need(current_registry == expected_registry and identity(initial) == identity(before)
             == identity(after) == identity(named), "generated claim changed during inspection")
        blob = b"".join(chunks)
        final_blob = os.pread(file_fd, MAX_CLAIM_BYTES + 1, 0)
        final = os.fstat(file_fd)
        final_named = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
        need(final_blob == blob and identity(final) == identity(after) == identity(final_named),
             "final held generated inspection bytes/path changed")
        document = decode(blob)
        fields = {"schema", "semantic_identity", "immutable_input", "semantic_campaign_sha256",
            "routing_metadata", "creator", "no_retry", "generated_registry_only", "physical_authority",
            "runtime_capability_issued", "actual_original_keys_authenticated", "actual_global_lease_authenticated"}
        need(type(document) is dict and set(document) == fields
             and document["schema"] == "generated_semantic_campaign_claim/1"
             and document["semantic_identity"] == expected
             and wire(document["immutable_input"]) == wire(immutable_generated_input(immutable_input))
             and document["semantic_campaign_sha256"] == name[:-5], "exact generated semantic claim binding required")
        routing(document["routing_metadata"])
        creator = document["creator"]
        need(type(creator) is dict and set(creator) == {"pid", "thread"}
             and all(type(v) is int and v > 0 for v in creator.values()), "exact positive creator identity required")
        need(document["no_retry"] is document["generated_registry_only"] is True
             and document["physical_authority"] is document["runtime_capability_issued"]
             is document["actual_original_keys_authenticated"] is document["actual_global_lease_authenticated"] is False,
             "generated claim cannot grant runtime/physical authority")
        return {"schema": "generated_semantic_claim_inspection/1", "path": str(path / name),
            "bytes": len(blob), "sha256": sha(blob), "semantic_campaign_sha256": name[:-5],
            "structure_checked": True, "durability_attested": False, "live_owner_authenticated": False,
            "physical_authority": False, "runtime_capability_issued": False}
    finally:
        try:
            if file_fd is not None:
                os.close(file_fd)
        finally:
            os.close(directory_fd)


def issue_physical_capability(*args, **kwargs):
    raise PhysicalIssuanceBlocked("Generated semantic claim has no actual original input/lease/approved budget/physical issuer")
