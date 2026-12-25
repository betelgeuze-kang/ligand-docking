use numpy::{PyArray1, PyArray2, PyReadonlyArray1, PyReadonlyArray2};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use std::collections::{BTreeSet, VecDeque};

#[inline]
pub fn dot3(a: [f64; 3], b: [f64; 3]) -> f64 {
    a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
}

#[inline]
pub fn cross3(a: [f64; 3], b: [f64; 3]) -> [f64; 3] {
    [
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    ]
}

#[inline]
pub fn add3(a: [f64; 3], b: [f64; 3]) -> [f64; 3] {
    [a[0] + b[0], a[1] + b[1], a[2] + b[2]]
}

#[inline]
pub fn sub3(a: [f64; 3], b: [f64; 3]) -> [f64; 3] {
    [a[0] - b[0], a[1] - b[1], a[2] - b[2]]
}

#[inline]
pub fn mat3_mul_vec(m: &[[f64; 3]; 3], v: [f64; 3]) -> [f64; 3] {
    [
        m[0][0] * v[0] + m[0][1] * v[1] + m[0][2] * v[2],
        m[1][0] * v[0] + m[1][1] * v[1] + m[1][2] * v[2],
        m[2][0] * v[0] + m[2][1] * v[1] + m[2][2] * v[2],
    ]
}

#[inline]
pub fn mat3_mul_mat(a: &[[f64; 3]; 3], b: &[[f64; 3]; 3]) -> [[f64; 3]; 3] {
    let mut out = [[0.0; 3]; 3];
    for r in 0..3 {
        for c in 0..3 {
            out[r][c] = a[r][0] * b[0][c] + a[r][1] * b[1][c] + a[r][2] * b[2][c];
        }
    }
    out
}

#[inline]
pub fn quat_normalize(q: [f64; 4]) -> [f64; 4] {
    let n = (q[0] * q[0] + q[1] * q[1] + q[2] * q[2] + q[3] * q[3]).sqrt();
    if n <= 1.0e-15 {
        [1.0, 0.0, 0.0, 0.0]
    } else {
        let inv = 1.0 / n;
        [q[0] * inv, q[1] * inv, q[2] * inv, q[3] * inv]
    }
}

#[inline]
pub fn quat_mul(a: [f64; 4], b: [f64; 4]) -> [f64; 4] {
    [
        a[0] * b[0] - a[1] * b[1] - a[2] * b[2] - a[3] * b[3],
        a[0] * b[1] + a[1] * b[0] + a[2] * b[3] - a[3] * b[2],
        a[0] * b[2] - a[1] * b[3] + a[2] * b[0] + a[3] * b[1],
        a[0] * b[3] + a[1] * b[2] - a[2] * b[1] + a[3] * b[0],
    ]
}

#[inline]
pub fn quat_exp(omega: [f64; 3]) -> [f64; 4] {
    let theta2 = dot3(omega, omega);
    if theta2 < 1.0e-16 {
        let half2 = 0.25 * theta2;
        let w = 1.0 - 0.5 * half2;
        let scale = 0.5 * (1.0 - theta2 / 24.0);
        quat_normalize([w, omega[0] * scale, omega[1] * scale, omega[2] * scale])
    } else {
        let theta = theta2.sqrt();
        let half = 0.5 * theta;
        let s = half.sin() / theta;
        [half.cos(), omega[0] * s, omega[1] * s, omega[2] * s]
    }
}

#[inline]
pub fn quat_to_mat3(q_in: [f64; 4]) -> [[f64; 3]; 3] {
    let [w, x, y, z] = quat_normalize(q_in);
    let xx = x * x;
    let yy = y * y;
    let zz = z * z;
    let xy = x * y;
    let xz = x * z;
    let yz = y * z;
    let wx = w * x;
    let wy = w * y;
    let wz = w * z;
    [
        [1.0 - 2.0 * (yy + zz), 2.0 * (xy - wz), 2.0 * (xz + wy)],
        [2.0 * (xy + wz), 1.0 - 2.0 * (xx + zz), 2.0 * (yz - wx)],
        [2.0 * (xz - wy), 2.0 * (yz + wx), 1.0 - 2.0 * (xx + yy)],
    ]
}

#[inline]
pub fn rodrigues_mat3(axis_unit: [f64; 3], angle: f64) -> [[f64; 3]; 3] {
    let (s, c) = angle.sin_cos();
    let omc = 1.0 - c;
    let [ux, uy, uz] = axis_unit;
    [
        [c + ux * ux * omc, ux * uy * omc - uz * s, ux * uz * omc + uy * s],
        [uy * ux * omc + uz * s, c + uy * uy * omc, uy * uz * omc - ux * s],
        [uz * ux * omc - uy * s, uz * uy * omc + ux * s, c + uz * uz * omc],
    ]
}

#[derive(Clone, Debug)]
pub struct TorsionNode {
    pub parent: Option<usize>,
    pub axis_a: usize,
    pub axis_b: usize,
    pub own_atoms: Vec<usize>,
    pub own_heavy_atoms: Vec<usize>,
}

#[derive(Clone, Debug)]
pub struct TorsionState {
    pub translation: [f64; 3],
    pub quaternion: [f64; 4],
    pub torsions: Vec<f64>,
}

impl TorsionState {
    pub fn apply_tangent_step(&self, delta: &[f64], alpha: f64) -> Self {
        debug_assert_eq!(delta.len(), 6 + self.torsions.len());
        let translation = [
            self.translation[0] + alpha * delta[0],
            self.translation[1] + alpha * delta[1],
            self.translation[2] + alpha * delta[2],
        ];
        let domega = [alpha * delta[3], alpha * delta[4], alpha * delta[5]];
        let quaternion = quat_normalize(quat_mul(quat_exp(domega), self.quaternion));
        let mut torsions = Vec::with_capacity(self.torsions.len());
        for (k, &phi) in self.torsions.iter().enumerate() {
            torsions.push(phi + alpha * delta[6 + k]);
        }
        Self {
            translation,
            quaternion,
            torsions,
        }
    }

    #[inline]
    pub fn apply_tangent_step_into(&self, delta: &[f64], alpha: f64, out: &mut Self) {
        debug_assert_eq!(delta.len(), 6 + self.torsions.len());
        debug_assert_eq!(out.torsions.len(), self.torsions.len());
        out.translation = [
            self.translation[0] + alpha * delta[0],
            self.translation[1] + alpha * delta[1],
            self.translation[2] + alpha * delta[2],
        ];
        let domega = [alpha * delta[3], alpha * delta[4], alpha * delta[5]];
        out.quaternion = quat_normalize(quat_mul(quat_exp(domega), self.quaternion));
        for (dst, (&phi, &dp)) in out
            .torsions
            .iter_mut()
            .zip(self.torsions.iter().zip(&delta[6..]))
        {
            *dst = phi + alpha * dp;
        }
    }

    #[inline]
    pub fn copy_from(&mut self, other: &Self) {
        self.translation = other.translation;
        self.quaternion = other.quaternion;
        self.torsions.copy_from_slice(&other.torsions);
    }
}

/// Scratch workspace reused across repeated FK / torque evaluations to avoid heap churn.
#[derive(Clone, Debug, Default)]
pub struct TorsionScratch {
    pub coords: Vec<[f64; 3]>,
    pub r_nodes: Vec<[[f64; 3]; 3]>,
    pub o_nodes: Vec<[f64; 3]>,
    pub u_axes: Vec<[f64; 3]>,
    pub forces: Vec<[f64; 3]>,
    pub torques: Vec<[f64; 3]>,
}

impl TorsionScratch {
    pub fn new(n_atoms: usize, n_nodes: usize) -> Self {
        Self {
            coords: vec![[0.0; 3]; n_atoms],
            r_nodes: vec![[[0.0; 3]; 3]; n_nodes],
            o_nodes: vec![[0.0; 3]; n_nodes],
            u_axes: vec![[0.0; 3]; n_nodes],
            forces: vec![[0.0; 3]; n_nodes],
            torques: vec![[0.0; 3]; n_nodes],
        }
    }
}

#[derive(Clone, Debug)]
pub struct TorsionTree {
    pub n_atoms: usize,
    pub root_origin: [f64; 3],
    pub ref_local: Vec<[f64; 3]>,
    pub gyration_radius: f64,
    pub nodes: Vec<TorsionNode>, // DFS preorder; nodes[0] is root, nodes[1..] correspond to torsions[0..]
    pub n_rot: usize,
    pub heavy_indices: Vec<usize>,
}

impl TorsionTree {
    pub fn build(
        ref_coords: &[[f64; 3]],
        heavy_mask: &[bool],
        bonds: &[(usize, usize)],
        rotatable_bonds: &[(usize, usize)],
    ) -> Result<Self, String> {
        let n_atoms = ref_coords.len();
        if n_atoms == 0 {
            return Err("ligand must contain at least one atom".to_owned());
        }
        if heavy_mask.len() != n_atoms {
            return Err("heavy_mask length mismatch".to_owned());
        }
        let mut heavy_indices = Vec::new();
        for (i, &is_h) in heavy_mask.iter().enumerate() {
            if is_h {
                heavy_indices.push(i);
            }
        }
        if heavy_indices.is_empty() {
            heavy_indices = (0..n_atoms).collect();
        }

        // Compute heavy centroid as canonical reference origin
        let mut root_origin = [0.0; 3];
        for &hi in &heavy_indices {
            root_origin[0] += ref_coords[hi][0];
            root_origin[1] += ref_coords[hi][1];
            root_origin[2] += ref_coords[hi][2];
        }
        let inv_h = 1.0 / (heavy_indices.len() as f64);
        root_origin[0] *= inv_h;
        root_origin[1] *= inv_h;
        root_origin[2] *= inv_h;

        let mut ref_local = Vec::with_capacity(n_atoms);
        for &p in ref_coords {
            ref_local.push(sub3(p, root_origin));
        }

        let mut r2_sum = 0.0;
        for &hi in &heavy_indices {
            r2_sum += dot3(ref_local[hi], ref_local[hi]);
        }
        let gyration_radius = (r2_sum * inv_h).sqrt().max(1.0);

        // Build adjacency list excluding rotatable bonds to identify rigid fragments
        let mut rot_set: BTreeSet<(usize, usize)> = BTreeSet::new();
        for &(a, b) in rotatable_bonds {
            if a >= n_atoms || b >= n_atoms || a == b {
                return Err(format!("invalid rotatable bond ({a}, {b})"));
            }
            let key = if a < b { (a, b) } else { (b, a) };
            rot_set.insert(key);
        }

        let mut rigid_adj: Vec<Vec<usize>> = vec![Vec::new(); n_atoms];
        for &(a, b) in bonds {
            if a >= n_atoms || b >= n_atoms || a == b {
                return Err(format!("invalid bond ({a}, {b})"));
            }
            let key = if a < b { (a, b) } else { (b, a) };
            if !rot_set.contains(&key) {
                rigid_adj[a].push(b);
                rigid_adj[b].push(a);
            }
        }

        // Connected components = rigid fragments
        let mut frag_of_atom = vec![usize::MAX; n_atoms];
        let mut frag_atoms: Vec<Vec<usize>> = Vec::new();
        for start in 0..n_atoms {
            if frag_of_atom[start] != usize::MAX {
                continue;
            }
            let fid = frag_atoms.len();
            let mut comp = Vec::new();
            let mut q = VecDeque::new();
            frag_of_atom[start] = fid;
            q.push_back(start);
            while let Some(u) = q.pop_front() {
                comp.push(u);
                for &v in &rigid_adj[u] {
                    if frag_of_atom[v] == usize::MAX {
                        frag_of_atom[v] = fid;
                        q.push_back(v);
                    }
                }
            }
            comp.sort_unstable();
            frag_atoms.push(comp);
        }
        let n_frags = frag_atoms.len();

        // Build undirected fragment graph from rotatable bonds (must be acyclic!)
        let mut frag_adj: Vec<Vec<(usize, usize, usize)>> = vec![Vec::new(); n_frags];
        for &(a, b) in &rot_set {
            let fa = frag_of_atom[a];
            let fb = frag_of_atom[b];
            if fa == fb {
                return Err(format!(
                    "rotatable bond ({a}, {b}) lies inside a rigid ring/component"
                ));
            }
            frag_adj[fa].push((fb, a, b));
            frag_adj[fb].push((fa, b, a));
        }
        for edges in &mut frag_adj {
            edges.sort_unstable();
        }

        // Select root fragment: maximize heavy atom count, tie-break minimize max tree depth, then min atom index
        let frag_heavy: Vec<usize> = frag_atoms
            .iter()
            .map(|atoms| atoms.iter().filter(|&&i| heavy_mask[i]).count())
            .collect();

        let compute_max_depth = |start_f: usize| -> usize {
            let mut dist = vec![usize::MAX; n_frags];
            let mut q = VecDeque::new();
            dist[start_f] = 0;
            q.push_back(start_f);
            let mut max_d = 0usize;
            while let Some(u) = q.pop_front() {
                let d = dist[u];
                if d > max_d {
                    max_d = d;
                }
                for &(v, _, _) in &frag_adj[u] {
                    if dist[v] == usize::MAX {
                        dist[v] = d + 1;
                        q.push_back(v);
                    }
                }
            }
            max_d
        };

        let mut root_frag = 0usize;
        let mut best_key = (0usize, usize::MAX, usize::MAX);
        for f in 0..n_frags {
            let h_cnt = frag_heavy[f];
            let depth = compute_max_depth(f);
            let min_atom = frag_atoms[f][0];
            // Maximize h_cnt, minimize depth, minimize min_atom
            let better = if f == 0 {
                true
            } else if h_cnt != best_key.0 {
                h_cnt > best_key.0
            } else if depth != best_key.1 {
                depth < best_key.1
            } else {
                min_atom < best_key.2
            };
            if better {
                root_frag = f;
                best_key = (h_cnt, depth, min_atom);
            }
        }

        // DFS preorder traversal from root_frag (verifying acyclicity)
        let mut nodes: Vec<TorsionNode> = Vec::with_capacity(n_frags);
        let mut visited_frag = vec![false; n_frags];

        // Iterative DFS preorder preserving deterministic edge order
        struct Frame {
            frag: usize,
            parent_node: Option<usize>,
            axis_a: usize,
            axis_b: usize,
        }
        let mut stack = vec![Frame {
            frag: root_frag,
            parent_node: None,
            axis_a: 0,
            axis_b: 0,
        }];
        let mut parent_frag_of: Vec<Option<usize>> = vec![None; n_frags];

        while let Some(fr) = stack.pop() {
            if visited_frag[fr.frag] {
                return Err("cycle detected in rotatable bond tree".to_owned());
            }
            visited_frag[fr.frag] = true;
            let node_idx = nodes.len();
            let own_atoms = frag_atoms[fr.frag].clone();
            let own_heavy_atoms: Vec<usize> = own_atoms
                .iter()
                .copied()
                .filter(|&idx| heavy_mask[idx])
                .collect();
            nodes.push(TorsionNode {
                parent: fr.parent_node,
                axis_a: fr.axis_a,
                axis_b: fr.axis_b,
                own_atoms,
                own_heavy_atoms,
            });
            // Push children in reverse order so smallest child index is popped first
            let p_frag = parent_frag_of[fr.frag];
            for &(child_f, a_atom, b_atom) in frag_adj[fr.frag].iter().rev() {
                if Some(child_f) == p_frag {
                    continue;
                }
                if visited_frag[child_f] {
                    return Err("cycle detected in rotatable bond tree".to_owned());
                }
                parent_frag_of[child_f] = Some(fr.frag);
                stack.push(Frame {
                    frag: child_f,
                    parent_node: Some(node_idx),
                    axis_a: a_atom,
                    axis_b: b_atom,
                });
            }
        }

        // Merge any disconnected components (not linked by rotatable bonds) rigidly into root node 0
        for f in 0..n_frags {
            if !visited_frag[f] {
                for &idx in &frag_atoms[f] {
                    nodes[0].own_atoms.push(idx);
                    if heavy_mask[idx] {
                        nodes[0].own_heavy_atoms.push(idx);
                    }
                }
            }
        }
        nodes[0].own_atoms.sort_unstable();
        nodes[0].own_heavy_atoms.sort_unstable();

        // Validate every non-root torsion axis has non-zero reference bond length
        for u in 1..nodes.len() {
            let a = nodes[u].axis_a;
            let b = nodes[u].axis_b;
            let diff = sub3(ref_local[b], ref_local[a]);
            if dot3(diff, diff) <= 1.0e-12 {
                return Err(format!("degenerate zero-length rotatable bond ({a}, {b})"));
            }
        }

        let n_rot = nodes.len().saturating_sub(1);
        Ok(Self {
            n_atoms,
            root_origin,
            ref_local,
            gyration_radius,
            nodes,
            n_rot,
            heavy_indices,
        })
    }

    /// Fast heavy-atom-only forward kinematics for inner MC-grid loop (skips H atoms; axis atoms are always heavy).
    pub fn forward_kinematics_heavy(&self, state: &TorsionState, scratch: &mut TorsionScratch) {
        let r0 = quat_to_mat3(state.quaternion);
        let o0 = state.translation;
        scratch.r_nodes[0] = r0;
        scratch.o_nodes[0] = o0;
        for &i in &self.nodes[0].own_heavy_atoms {
            scratch.coords[i] = add3(mat3_mul_vec(&r0, self.ref_local[i]), o0);
        }
        for u in 1..self.nodes.len() {
            let node = &self.nodes[u];
            let p = node.parent.unwrap();
            let rp = scratch.r_nodes[p];
            let op = scratch.o_nodes[p];

            let pa = add3(mat3_mul_vec(&rp, self.ref_local[node.axis_a]), op);
            let pb = add3(mat3_mul_vec(&rp, self.ref_local[node.axis_b]), op);
            let dv = sub3(pb, pa);
            let inv_len = 1.0 / dot3(dv, dv).sqrt();
            let u_hat = [dv[0] * inv_len, dv[1] * inv_len, dv[2] * inv_len];
            scratch.u_axes[u] = u_hat;

            let r_rel = rodrigues_mat3(u_hat, state.torsions[u - 1]);
            let ru = mat3_mul_mat(&r_rel, &rp);
            let ou = add3(pa, mat3_mul_vec(&r_rel, sub3(op, pa)));
            scratch.r_nodes[u] = ru;
            scratch.o_nodes[u] = ou;

            for &i in &node.own_heavy_atoms {
                scratch.coords[i] = add3(mat3_mul_vec(&ru, self.ref_local[i]), ou);
            }
        }
    }

    /// Fast heavy-atom-only torque projection for inner MC-grid loop.
    pub fn project_gradient_heavy(
        &self,
        state: &TorsionState,
        cartesian_grad: &[[f64; 3]],
        scratch: &mut TorsionScratch,
        out_grad: &mut [f64],
    ) {
        for u in 0..self.nodes.len() {
            let mut f = [0.0; 3];
            let mut m = [0.0; 3];
            for &i in &self.nodes[u].own_heavy_atoms {
                let g = cartesian_grad[i];
                let x = scratch.coords[i];
                let c = cross3(x, g);
                f[0] += g[0];
                f[1] += g[1];
                f[2] += g[2];
                m[0] += c[0];
                m[1] += c[1];
                m[2] += c[2];
            }
            scratch.forces[u] = f;
            scratch.torques[u] = m;
        }
        for u in (1..self.nodes.len()).rev() {
            let node = &self.nodes[u];
            let fu = scratch.forces[u];
            let mu = scratch.torques[u];
            let pa = scratch.coords[node.axis_a];
            let t_pivot = sub3(mu, cross3(pa, fu));
            out_grad[6 + (u - 1)] = dot3(scratch.u_axes[u], t_pivot);

            let p = node.parent.unwrap();
            scratch.forces[p][0] += fu[0];
            scratch.forces[p][1] += fu[1];
            scratch.forces[p][2] += fu[2];
            scratch.torques[p][0] += mu[0];
            scratch.torques[p][1] += mu[1];
            scratch.torques[p][2] += mu[2];
        }
        let f0 = scratch.forces[0];
        let m0 = scratch.torques[0];
        let t_root = sub3(m0, cross3(state.translation, f0));
        out_grad[0] = f0[0];
        out_grad[1] = f0[1];
        out_grad[2] = f0[2];
        out_grad[3] = t_root[0];
        out_grad[4] = t_root[1];
        out_grad[5] = t_root[2];
    }

    /// Forward kinematics: compute world coordinates for all atoms in O(N_atoms + N_rot).
    pub fn forward_kinematics(&self, state: &TorsionState, scratch: &mut TorsionScratch) {
        debug_assert_eq!(state.torsions.len(), self.n_rot);
        debug_assert_eq!(scratch.coords.len(), self.n_atoms);
        debug_assert_eq!(scratch.r_nodes.len(), self.nodes.len());

        // Root node 0
        let r0 = quat_to_mat3(state.quaternion);
        let o0 = state.translation;
        scratch.r_nodes[0] = r0;
        scratch.o_nodes[0] = o0;
        for &i in &self.nodes[0].own_atoms {
            scratch.coords[i] = add3(mat3_mul_vec(&r0, self.ref_local[i]), o0);
        }

        // Preorder child nodes 1..n_nodes
        for u in 1..self.nodes.len() {
            let node = &self.nodes[u];
            let p = node.parent.unwrap();
            let rp = scratch.r_nodes[p];
            let op = scratch.o_nodes[p];

            let pa = add3(mat3_mul_vec(&rp, self.ref_local[node.axis_a]), op);
            let pb = add3(mat3_mul_vec(&rp, self.ref_local[node.axis_b]), op);
            let dv = sub3(pb, pa);
            let inv_len = 1.0 / dot3(dv, dv).sqrt();
            let u_hat = [dv[0] * inv_len, dv[1] * inv_len, dv[2] * inv_len];
            scratch.u_axes[u] = u_hat;

            let r_rel = rodrigues_mat3(u_hat, state.torsions[u - 1]);
            let ru = mat3_mul_mat(&r_rel, &rp);
            let ou = add3(pa, mat3_mul_vec(&r_rel, sub3(op, pa)));
            scratch.r_nodes[u] = ru;
            scratch.o_nodes[u] = ou;

            for &i in &node.own_atoms {
                scratch.coords[i] = add3(mat3_mul_vec(&ru, self.ref_local[i]), ou);
            }
        }
    }

    /// O(N_atoms + N_rot) reverse-preorder torque projection from Cartesian gradients to
    /// generalized gradient [grad_t (3), grad_omega (3), grad_phi (n_rot)].
    pub fn project_gradient(
        &self,
        state: &TorsionState,
        cartesian_grad: &[[f64; 3]],
        scratch: &mut TorsionScratch,
        out_grad: &mut [f64],
    ) {
        debug_assert_eq!(cartesian_grad.len(), self.n_atoms);
        debug_assert_eq!(out_grad.len(), 6 + self.n_rot);

        // 1. Accumulate local force F[u] and world-origin torque M[u] per rigid fragment
        for u in 0..self.nodes.len() {
            let mut f = [0.0; 3];
            let mut m = [0.0; 3];
            for &i in &self.nodes[u].own_atoms {
                let g = cartesian_grad[i];
                let x = scratch.coords[i];
                let c = cross3(x, g);
                f[0] += g[0];
                f[1] += g[1];
                f[2] += g[2];
                m[0] += c[0];
                m[1] += c[1];
                m[2] += c[2];
            }
            scratch.forces[u] = f;
            scratch.torques[u] = m;
        }

        // 2. Bottom-up postorder accumulation (reverse preorder guarantees children precede parent)
        for u in (1..self.nodes.len()).rev() {
            let node = &self.nodes[u];
            let fu = scratch.forces[u];
            let mu = scratch.torques[u];
            let pa = scratch.coords[node.axis_a];
            let t_pivot = sub3(mu, cross3(pa, fu));
            out_grad[6 + (u - 1)] = dot3(scratch.u_axes[u], t_pivot);

            let p = node.parent.unwrap();
            scratch.forces[p][0] += fu[0];
            scratch.forces[p][1] += fu[1];
            scratch.forces[p][2] += fu[2];
            scratch.torques[p][0] += mu[0];
            scratch.torques[p][1] += mu[1];
            scratch.torques[p][2] += mu[2];
        }

        // 3. Root translation & world-tangent rotation gradient about state.translation
        let f0 = scratch.forces[0];
        let m0 = scratch.torques[0];
        let t_root = sub3(m0, cross3(state.translation, f0));
        out_grad[0] = f0[0];
        out_grad[1] = f0[1];
        out_grad[2] = f0[2];
        out_grad[3] = t_root[0];
        out_grad[4] = t_root[1];
        out_grad[5] = t_root[2];
    }
}

#[pyclass(frozen)]
pub struct NativeTorsionTree {
    pub(crate) inner: TorsionTree,
}

#[pymethods]
impl NativeTorsionTree {
    #[new]
    fn new(
        ref_coords: PyReadonlyArray2<f64>,
        heavy_mask: Vec<bool>,
        bonds: Vec<(usize, usize)>,
        rotatable_bonds: Vec<(usize, usize)>,
    ) -> PyResult<Self> {
        let arr = ref_coords.as_array();
        if arr.ndim() != 2 || arr.shape()[1] != 3 {
            return Err(PyValueError::new_err("ref_coords must have shape (N, 3)"));
        }
        let n = arr.shape()[0];
        let mut pts = Vec::with_capacity(n);
        for i in 0..n {
            pts.push([arr[[i, 0]], arr[[i, 1]], arr[[i, 2]]]);
        }
        let inner = TorsionTree::build(&pts, &heavy_mask, &bonds, &rotatable_bonds)
            .map_err(PyValueError::new_err)?;
        Ok(Self { inner })
    }

    #[getter]
    fn n_atoms(&self) -> usize {
        self.inner.n_atoms
    }

    #[getter]
    fn n_rot(&self) -> usize {
        self.inner.n_rot
    }

    #[getter]
    fn root_origin(&self) -> [f64; 3] {
        self.inner.root_origin
    }

    #[getter]
    fn gyration_radius(&self) -> f64 {
        self.inner.gyration_radius
    }

    fn forward_kinematics<'py>(
        &self,
        py: Python<'py>,
        translation: [f64; 3],
        quaternion: [f64; 4],
        torsions: PyReadonlyArray1<f64>,
    ) -> PyResult<&'py PyArray2<f64>> {
        let phi = torsions.as_slice()?.to_vec();
        if phi.len() != self.inner.n_rot {
            return Err(PyValueError::new_err("torsions length mismatch"));
        }
        let state = TorsionState {
            translation,
            quaternion: quat_normalize(quaternion),
            torsions: phi,
        };
        let mut scratch = TorsionScratch::new(self.inner.n_atoms, self.inner.nodes.len());
        self.inner.forward_kinematics(&state, &mut scratch);
        let mut flat = Vec::with_capacity(self.inner.n_atoms * 3);
        for p in &scratch.coords {
            flat.push(p[0]);
            flat.push(p[1]);
            flat.push(p[2]);
        }
        let arr2 = PyArray1::from_vec(py, flat).reshape([self.inner.n_atoms, 3])?;
        Ok(arr2)
    }

    fn forward_and_project_grad<'py>(
        &self,
        py: Python<'py>,
        translation: [f64; 3],
        quaternion: [f64; 4],
        torsions: PyReadonlyArray1<f64>,
        cartesian_grad: PyReadonlyArray2<f64>,
    ) -> PyResult<(&'py PyArray2<f64>, &'py PyArray1<f64>)> {
        let phi = torsions.as_slice()?.to_vec();
        if phi.len() != self.inner.n_rot {
            return Err(PyValueError::new_err("torsions length mismatch"));
        }
        let g_arr = cartesian_grad.as_array();
        if g_arr.ndim() != 2 || g_arr.shape()[0] != self.inner.n_atoms || g_arr.shape()[1] != 3 {
            return Err(PyValueError::new_err("cartesian_grad shape mismatch"));
        }
        let mut cgrad = Vec::with_capacity(self.inner.n_atoms);
        for i in 0..self.inner.n_atoms {
            cgrad.push([g_arr[[i, 0]], g_arr[[i, 1]], g_arr[[i, 2]]]);
        }
        let state = TorsionState {
            translation,
            quaternion: quat_normalize(quaternion),
            torsions: phi,
        };
        let mut scratch = TorsionScratch::new(self.inner.n_atoms, self.inner.nodes.len());
        self.inner.forward_kinematics(&state, &mut scratch);
        let mut q_grad = vec![0.0; 6 + self.inner.n_rot];
        self.inner
            .project_gradient(&state, &cgrad, &mut scratch, &mut q_grad);
        let mut flat = Vec::with_capacity(self.inner.n_atoms * 3);
        for p in &scratch.coords {
            flat.push(p[0]);
            flat.push(p[1]);
            flat.push(p[2]);
        }
        let coords_py = PyArray1::from_vec(py, flat).reshape([self.inner.n_atoms, 3])?;
        let qgrad_py = PyArray1::from_vec(py, q_grad);
        Ok((coords_py, qgrad_py))
    }

    fn apply_tangent_step(
        &self,
        translation: [f64; 3],
        quaternion: [f64; 4],
        torsions: PyReadonlyArray1<f64>,
        delta: PyReadonlyArray1<f64>,
        alpha: f64,
    ) -> PyResult<([f64; 3], [f64; 4], Vec<f64>)> {
        let phi = torsions.as_slice()?.to_vec();
        let d = delta.as_slice()?;
        if phi.len() != self.inner.n_rot || d.len() != 6 + self.inner.n_rot {
            return Err(PyValueError::new_err("dimension mismatch"));
        }
        let st = TorsionState {
            translation,
            quaternion: quat_normalize(quaternion),
            torsions: phi,
        };
        let next = st.apply_tangent_step(d, alpha);
        Ok((next.translation, next.quaternion, next.torsions))
    }
}

pub fn register(module: &PyModule) -> PyResult<()> {
    module.add_class::<NativeTorsionTree>()?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn nested_branched_tree_preserves_bond_lengths_and_matches_fd_gradient() {
        // Synthetic 10-atom branched nested chain with 4 nested rotatable bonds
        let ref_coords = vec![
            [0.0, 0.0, 0.0],    // 0 (root)
            [1.5, 0.0, 0.0],    // 1 (root)
            [2.3, 1.2, 0.1],    // 2 (frag A)
            [3.7, 1.4, -0.3],   // 3 (frag B, nested under A)
            [4.5, 2.6, 0.2],    // 4 (frag C, nested under B)
            [5.8, 2.4, 0.8],    // 5 (frag C)
            [2.1, 2.5, 0.7],    // 6 (frag D, branched from A)
            [3.0, 3.6, 1.1],    // 7 (frag D)
            [0.4, -1.3, 0.5],   // 8 (root)
            [-0.8, 0.7, -0.9],  // 9 (root)
        ];
        let heavy = vec![true; 10];
        let bonds = vec![
            (0, 1), (0, 8), (0, 9), (1, 2), (2, 3), (3, 4), (4, 5), (2, 6), (6, 7),
        ];
        let rot_bonds = vec![(1, 2), (2, 3), (3, 4), (2, 6)];
        let tree = TorsionTree::build(&ref_coords, &heavy, &bonds, &rot_bonds)
            .expect("valid nested branched tree");
        assert_eq!(tree.n_rot, 4);

        let state = TorsionState {
            translation: [5.2, -3.1, 7.4],
            quaternion: quat_normalize([0.7, -0.3, 0.5, 0.4]),
            torsions: vec![0.8, -1.2, 2.1, -0.6],
        };
        let mut scratch = TorsionScratch::new(tree.n_atoms, tree.nodes.len());
        tree.forward_kinematics(&state, &mut scratch);

        // 1. Verify EVERY covalent bond length is preserved to < 1e-13 A
        for &(a, b) in &bonds {
            let d0 = dot3(sub3(ref_coords[a], ref_coords[b]), sub3(ref_coords[a], ref_coords[b])).sqrt();
            let d1 = dot3(sub3(scratch.coords[a], scratch.coords[b]), sub3(scratch.coords[a], scratch.coords[b])).sqrt();
            assert!((d0 - d1).abs() < 1.0e-13, "bond ({a},{b}) drift={}", (d0 - d1).abs());
        }

        // 2. Verify analytic torque-projected gradient against central FD on a smooth nonlinear scalar objective
        let anchor = [4.0, -2.0, 6.5];
        let eval_fn = |st: &TorsionState| -> (f64, Vec<[f64; 3]>) {
            let mut sc = TorsionScratch::new(tree.n_atoms, tree.nodes.len());
            tree.forward_kinematics(st, &mut sc);
            let mut e = 0.0;
            let mut g = vec![[0.0; 3]; tree.n_atoms];
            for (i, &p) in sc.coords.iter().enumerate() {
                let w = 0.5 + 0.3 * (i as f64);
                let d = sub3(p, anchor);
                let r2 = dot3(d, d) + 1.0;
                e += w * r2.sqrt() + 0.1 * (p[0] * p[1] - 0.5 * p[2] * p[2]);
                let inv_r = w / r2.sqrt();
                g[i] = [
                    inv_r * d[0] + 0.1 * p[1],
                    inv_r * d[1] + 0.1 * p[0],
                    inv_r * d[2] - 0.1 * p[2],
                ];
            }
            (e, g)
        };

        let (_, cgrad) = eval_fn(&state);
        let mut q_grad = vec![0.0; 6 + tree.n_rot];
        tree.project_gradient(&state, &cgrad, &mut scratch, &mut q_grad);

        let eps = 1.0e-6;
        let mut max_err = 0.0f64;
        for k in 0..(6 + tree.n_rot) {
            let mut unit = vec![0.0; 6 + tree.n_rot];
            unit[k] = 1.0;
            let st_p = state.apply_tangent_step(&unit, eps);
            let st_m = state.apply_tangent_step(&unit, -eps);
            let (ep, _) = eval_fn(&st_p);
            let (em, _) = eval_fn(&st_m);
            let fd = (ep - em) / (2.0 * eps);
            let err = (q_grad[k] - fd).abs();
            if err > max_err {
                max_err = err;
            }
        }
        assert!(max_err < 1.0e-7, "max_err={max_err}");
    }
}
