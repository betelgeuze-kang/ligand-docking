use betelgeuze_docking_search::allocation::enumerate_pose_geometry_export;
use betelgeuze_docking_search::{
    AnchorKind, LigandAnchor, LigandAtom, SearchConfig, SearchInput, SurfaceSample, Vec3,
};
use std::fs;
use std::io::{BufWriter, Write};

fn read_u32(b: &[u8], p: &mut usize) -> u32 {
    let v = u32::from_le_bytes(b[*p..*p + 4].try_into().unwrap());
    *p += 4;
    v
}
fn read_f64(b: &[u8], p: &mut usize) -> f64 {
    let v = f64::from_le_bytes(b[*p..*p + 8].try_into().unwrap());
    *p += 8;
    v
}
fn kind(v: u8) -> AnchorKind {
    match v {
        0 => AnchorKind::HydrogenBondDonor,
        1 => AnchorKind::HydrogenBondAcceptor,
        2 => AnchorKind::Hydrophobe,
        3 => AnchorKind::Aromatic,
        4 => AnchorKind::Positive,
        _ => AnchorKind::Negative,
    }
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let args: Vec<String> = std::env::args().collect();
    if args.len() < 3 {
        eprintln!("usage: c1_geometry_export <input.bin> <output.jsonl> [limit]");
        std::process::exit(2);
    }
    let b = fs::read(&args[1])?;
    let mut p = 0usize;
    assert_eq!(&b[p..p + 5], b"C0IN1");
    p += 5;
    let n_atoms = read_u32(&b, &mut p) as usize;
    let n_anchors = read_u32(&b, &mut p) as usize;
    let n_surfaces = read_u32(&b, &mut p) as usize;
    let mut seed = [0u8; 32];
    seed.copy_from_slice(&b[p..p + 32]);
    p += 32;
    let mut ligand_atoms = Vec::with_capacity(n_atoms);
    let mut atomic_numbers = Vec::with_capacity(n_atoms);
    for _ in 0..n_atoms {
        ligand_atoms.push(LigandAtom {
            position_angstrom: Vec3::new(read_f64(&b, &mut p), read_f64(&b, &mut p), read_f64(&b, &mut p)),
            vdw_radius_angstrom: read_f64(&b, &mut p),
            epsilon_kcal_per_mol: read_f64(&b, &mut p),
            charge_elementary: read_f64(&b, &mut p),
        });
        atomic_numbers.push(b[p]);
        p += 1;
    }
    let mask_count = read_u32(&b, &mut p) as usize;
    let mut mask = Vec::with_capacity(mask_count);
    for _ in 0..mask_count {
        mask.push(read_u32(&b, &mut p) as usize);
    }
    let mut ligand_anchors = Vec::with_capacity(n_anchors);
    for _ in 0..n_anchors {
        let atom_index = read_u32(&b, &mut p) as usize;
        let id = read_u32(&b, &mut p);
        let k = b[p];
        p += 1;
        ligand_anchors.push(LigandAnchor {
            id: betelgeuze_docking_search::AnchorId(id),
            atom_index,
            direction: Vec3::new(0.0, 0.0, 1.0),
            kind: kind(k),
        });
    }
    let mut surface_samples = Vec::with_capacity(n_surfaces);
    for _ in 0..n_surfaces {
        let id = read_u32(&b, &mut p);
        let position_angstrom = Vec3::new(read_f64(&b, &mut p), read_f64(&b, &mut p), read_f64(&b, &mut p));
        let normal = Vec3::new(read_f64(&b, &mut p), read_f64(&b, &mut p), read_f64(&b, &mut p));
        let k = b[p];
        p += 1;
        surface_samples.push(SurfaceSample {
            id: betelgeuze_docking_search::SurfaceId(id),
            position_angstrom,
            outward_normal: normal,
            anchor_kind: kind(k),
        });
    }
    let orientation_count = read_u32(&b, &mut p) as usize;
    let generated_candidate_limit = read_u32(&b, &mut p) as usize;
    let clearance = read_f64(&b, &mut p);
    let tolerance = read_f64(&b, &mut p);
    let input = SearchInput {
        source_seed: seed,
        ligand_atomic_numbers: atomic_numbers,
        centroid_atom_indices: Some(mask),
        legacy_all_atom_centroid: false,
        ligand_atoms,
        ligand_anchors,
        receptor_atoms: Vec::new(),
        surface_samples,
    };
    let config = SearchConfig {
        orientation_count,
        generated_candidate_limit,
        placement_clearance_angstrom: clearance,
        dual_anchor_distance_tolerance_angstrom: tolerance,
        ..SearchConfig::default()
    };
    let rows = enumerate_pose_geometry_export(&input, &config)?;
    let limit = args.get(3).map(|v| v.parse::<usize>()).transpose().map_err(|_| "limit must be an integer")?.unwrap_or(rows.len());
    let rows = rows.into_iter().take(limit).collect::<Vec<_>>();
    let mut out = BufWriter::new(fs::File::create(&args[2])?);
    for row in rows {
        let coords = row
            .coordinates_angstrom
            .iter()
            .map(|p| format!("[{:.17e},{:.17e},{:.17e}]", p.x, p.y, p.z))
            .collect::<Vec<_>>()
            .join(",");
        writeln!(
            out,
            "{{\"orientation_index\":{},\"combination_index\":{},\"candidate_key\":\"{}\",\"heavy_centroid\":[{:.17e},{:.17e},{:.17e}],\"coordinates_angstrom\":[{}],\"geometry_sha256\":\"{}\",\"atom_count\":{}}}",
            row.orientation_index,
            row.combination_index,
            row.candidate_key,
            row.heavy_centroid.x,
            row.heavy_centroid.y,
            row.heavy_centroid.z,
            coords,
            row.geometry_sha256,
            row.coordinates_angstrom.len()
        )?;
    }
    Ok(())
}
