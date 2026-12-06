"""Isolated float64 terminal-leaf chart; no force field, optimizer, or I/O.

Constraints are explicit directed (free parent, leaf, length) triples. No atom
chemistry or bond inference. Coordinates and lengths use Units.length; energies
and Cartesian gradients use Units.energy and energy/length respectively.
"""
from dataclasses import dataclass
import hashlib
import json
import numpy as np


class ChartError(ValueError):
    pass


@dataclass(frozen=True)
class Units:
    length: str
    energy: str

    def __post_init__(self):
        if (self.length, self.energy) not in (("nm", "kJ/mol"), ("angstrom", "kcal/mol")):
            raise ChartError("Explicit supported unit pair required")


def _array(value, shape=None):
    try:
        raw = np.asarray(value)
        # Do not coerce object, complex, string, or boolean containers to reals.
        if raw.dtype.kind not in "iuf":
            raise ChartError("Real integer/float numeric arrays required")
        if isinstance(value, (list, tuple)):
            for item in np.asarray(value, dtype=object).flat:
                if isinstance(item, (bool, np.bool_, str, bytes, complex, np.complexfloating)):
                    raise ChartError("Boolean/string/complex entries are not coordinates")
        a = np.asarray(raw, dtype=np.float64)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ChartError("Invalid real numeric input") from exc
    if (shape is not None and a.shape != shape) or not np.isfinite(a).all():
        raise ChartError("Wrong shape or nonfinite numeric input")
    return a


def _immutable(a):
    a = np.asarray(a, dtype=np.float64)
    return np.frombuffer(a.tobytes(), dtype=np.float64).reshape(a.shape)


class TerminalLeafChart:
    """Fixed chart x=decode(z), with Euclidean (not mass-weighted) projection.

    z and unwhitened q have length units. RMS whitening fixes W at reference:
    W=inv(cholesky(J0.T@J0 / n_atoms).T), q=W z. Thus Jz0.T Jz0/N=I.
    The supported graph is disjoint stars plus unconstrained atoms. A leaf may
    appear exactly once, and may never be a parent. Physical terminal status
    outside this supplied constraint graph is the caller's responsibility.
    """
    VERSION = "terminal-leaf-chart/1"
    MAX_ATOMS = 256  # Dense educational prototype: explicit bounded memory.

    def __setattr__(self, name, value):
        if getattr(self, "_sealed", False):
            raise AttributeError("Chart is immutable; create a fresh chart/history")
        object.__setattr__(self, name, value)

    def __init__(self, reference, constraints, *, units, whitening="none",
                 min_cosine=0.05, rank_rtol=1e-12, reference_rtol=1e-7):
        r = _array(reference)
        if r.ndim != 2 or r.shape[1] != 3 or not 1 <= len(r) <= self.MAX_ATOMS:
            raise ChartError("Reference must have 1..256 atoms with three coordinates")
        if not isinstance(units, Units):
            raise ChartError("Units must be explicit")
        if whitening not in ("none", "rms"):
            raise ChartError("Unknown whitening")
        if not np.isfinite([min_cosine, rank_rtol, reference_rtol]).all():
            raise ChartError("Nonfinite policy")
        if not 0 < min_cosine < 1 or not 0 < rank_rtol < 1 or not 0 <= reference_rtol <= 1e-3:
            raise ChartError("Invalid domain/rank/reference tolerance")
        if not isinstance(constraints, (list, tuple)) or len(constraints) >= len(r):
            raise ChartError("Constraint count/type out of bounds")
        parsed = []
        for c in constraints:
            if not isinstance(c, (list, tuple)) or len(c) != 3:
                raise ChartError("Expected explicit (parent, leaf, length)")
            p, l, d = c
            if any(isinstance(i, (bool, np.bool_)) or not isinstance(i, (int, np.integer)) for i in (p, l)):
                raise ChartError("Atom indices must be integers")
            if not 0 <= p < len(r) or not 0 <= l < len(r) or p == l:
                raise ChartError("Invalid atom indices")
            if not isinstance(d, (int, float, np.number)) or isinstance(d, (bool, np.bool_)) or np.iscomplexobj(d) or not np.isfinite(d) or d <= 0:
                raise ChartError("Explicit finite positive length required")
            parsed.append((int(p), int(l), float(d)))
        leaves = [l for p, l, d in parsed]
        if len(set(leaves)) != len(leaves) or set(leaves) & {p for p, l, d in parsed}:
            raise ChartError("Only unique leaves with FREE parents supported")
        self.constraints = tuple(sorted(parsed, key=lambda c: c[1]))
        self.reference = _immutable(r)
        self.units, self.whitening = units, whitening
        self.min_cosine, self.rank_rtol, self.reference_rtol = float(min_cosine), float(rank_rtol), float(reference_rtol)
        self.n_atoms, self.n_constraints = len(r), len(parsed)
        self.free = tuple(i for i in range(len(r)) if i not in leaves)
        self.dimension = 3 * len(self.free) + 2 * len(parsed)
        normals, bases = [], []
        for p, l, d in self.constraints:
            delta = r[l] - r[p]
            length = np.linalg.norm(delta)
            if not np.isfinite(length) or length == 0 or abs(length / d - 1) > reference_rtol:
                raise ChartError("Reference length outside declared relative tolerance")
            n = delta / length
            axis = np.eye(3)[np.argmin(abs(n))]
            e1 = np.cross(n, axis); e1 /= np.linalg.norm(e1)
            normals.append(n); bases.append(np.column_stack((e1, np.cross(n, e1))))
        self.normals = _immutable(np.asarray(normals).reshape(-1, 3))
        self.bases = _immutable(np.asarray(bases).reshape(-1, 3, 2))
        x0, j0, _ = self._raw(np.zeros(self.dimension))
        self._rank(j0, self.dimension)
        w = np.eye(self.dimension)
        if whitening == "rms":
            chol = np.linalg.cholesky(j0.T @ j0 / len(r))
            w = np.linalg.solve(chol.T, w)
        self.W = _immutable(w)
        self.canonical_reference = _immutable(x0)
        self.reference_difference = _immutable(x0 - r)
        # Bit comparison deliberately distinguishes +0 and -0 too.
        self.requires_fresh_objective = x0.tobytes() != self.reference.tobytes()
        self._identity_json = json.dumps(self._manifest(), sort_keys=True, separators=(",", ":"), allow_nan=False)
        self.identity = hashlib.sha256(self._identity_json.encode()).hexdigest()
        self._sealed = True

    def _manifest(self):
        return dict(version=self.VERSION, reference=self.reference.tolist(),
                    reference_bytes_sha256=hashlib.sha256(self.reference.tobytes()).hexdigest(),
                    constraints=self.constraints, units=[self.units.length, self.units.energy],
                    domain={"min_cosine": self.min_cosine}, rank_rtol=self.rank_rtol,
                    reference_rtol=self.reference_rtol, whitening=self.whitening,
                    W=self.W.tolist(), normals=self.normals.tolist(), bases=self.bases.tolist(),
                    free=self.free, dimension=self.dimension,
                    canonical_bytes_sha256=hashlib.sha256(self.canonical_reference.tobytes()).hexdigest())

    def assert_history_identity(self, expected):
        now = json.dumps(self._manifest(), sort_keys=True, separators=(",", ":"), allow_nan=False)
        actual = hashlib.sha256(now.encode()).hexdigest()
        if expected != self.identity or actual != self.identity or now != self._identity_json:
            raise ChartError("History/chart identity mismatch or tampering")

    def bind_initial_objective(self, evaluated_coordinates):
        """Require exact canonical coordinates before caller reuses an evaluation."""
        a = _array(evaluated_coordinates, (self.n_atoms, 3))
        if a.tobytes() != self.canonical_reference.tobytes():
            raise ChartError("Fresh objective evaluation at canonical decode(0) required")
        return self.identity

    def _rank(self, matrix, expected):
        if not np.isfinite(matrix).all():
            raise ChartError("Nonfinite matrix")
        s = np.linalg.svd(matrix, compute_uv=False)
        rank = int(np.count_nonzero(s > self.rank_rtol * s[0])) if len(s) else 0
        if rank != expected:
            raise ChartError("Numerical rank deficient under declared tolerance")
        return rank, float(s[0] / s[-1]) if len(s) else 1.0

    def _raw(self, q):
        x = self.reference.copy()
        j = np.zeros((3 * self.n_atoms, self.dimension))
        offsets = {atom: 3 * i for i, atom in enumerate(self.free)}
        for atom, k in offsets.items():
            x[atom] += q[k:k+3]
            j[3*atom:3*atom+3, k:k+3] = np.eye(3)
        dots = []
        for k, (p, l, d) in enumerate(self.constraints):
            c = 3 * len(self.free) + 2 * k
            with np.errstate(over="ignore", invalid="ignore"):
                v = self.normals[k] + self.bases[k] @ (q[c:c+2] / d)
                norm = np.linalg.norm(v)
            if not np.isfinite(norm) or norm == 0:
                raise ChartError("Unrepresentable chart point")
            n = v / norm
            dot = float(n @ self.normals[k]); dots.append(dot)
            if dot < self.min_cosine:
                raise ChartError("Point outside fixed hemisphere domain")
            x[l] = x[p] + d * n
            j[3*l:3*l+3, offsets[p]:offsets[p]+3] = np.eye(3)
            j[3*l:3*l+3, c:c+2] = (np.eye(3) - np.outer(n, n)) @ self.bases[k] / norm
        if not np.isfinite(x).all():
            raise ChartError("Nonfinite decoded coordinates")
        # Large translations can erase a bond in float64; fail closed.
        for p, l, d in self.constraints:
            if abs(np.linalg.norm(x[l] - x[p]) / d - 1) > 1e-10:
                raise ChartError("Float64 cannot preserve requested distance")
        return x, j, np.asarray(dots)

    def evaluate_geometry(self, z):
        self.assert_history_identity(self.identity)
        z = _array(z, (self.dimension,))
        with np.errstate(over="ignore", invalid="ignore"):
            q = self.W @ z
        if not np.isfinite(q).all():
            raise ChartError("Unrepresentable chart coordinates")
        x, j, dots = self._raw(q)
        j = j @ self.W
        rank, condition = self._rank(j, self.dimension)
        return x, j, dict(rank=rank, condition=condition,
                         min_cosine=float(dots.min()) if len(dots) else 1.0)

    def decode(self, z):
        return self.evaluate_geometry(z)[0]

    def jacobian(self, z):
        return self.evaluate_geometry(z)[1]

    def pullback(self, z, cartesian_gradient):
        """Returns J.T @ gradient; for raw forces use -pullback(z, F)."""
        g = _array(cartesian_gradient, (self.n_atoms, 3))
        with np.errstate(over="ignore", invalid="ignore"):
            result = self.jacobian(z).T @ g.ravel()
        return _array(result, (self.dimension,))

    def constraint_jacobian(self, z):
        """Rows differentiate length residual |leaf-parent|-d."""
        x = self.decode(z)
        c = np.zeros((self.n_constraints, 3 * self.n_atoms))
        for k, (p, l, d) in enumerate(self.constraints):
            n = x[l] - x[p]; n /= np.linalg.norm(n)
            c[k, 3*p:3*p+3] = -n; c[k, 3*l:3*l+3] = n
        self._rank(c, self.n_constraints)
        return c

    def tangent_projection(self, z):
        c = self.constraint_jacobian(z)
        if not len(c):
            return np.eye(3 * self.n_atoms)
        # Exact dense Euclidean orthogonal projector; independent of whitening.
        return np.eye(3 * self.n_atoms) - c.T @ np.linalg.solve(c @ c.T, c)

    def tangent_force(self, z, raw_force):
        f = _array(raw_force, (self.n_atoms, 3))
        with np.errstate(over="ignore", invalid="ignore"):
            result = (self.tangent_projection(z) @ f.ravel()).reshape(self.n_atoms, 3)
        return _array(result, (self.n_atoms, 3))
