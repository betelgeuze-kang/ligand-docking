"""Synthetic fixtures for the R7-SF external scoring path tests.

Everything here is synthetic: six-atom methanol geometry, placeholder digests, and
the mock scorer.  No CASF input, receptor file, or real ``NativeScorerV1`` instance
is involved.
"""

from __future__ import annotations

from dataclasses import replace

from betelgeuze_engine_v2.docking.external_pose_adapter import (
    ANGSTROM,
    ORIGINAL_POSE,
    SUCCESSOR,
)
from betelgeuze_engine_v2.docking.external_scoring_batch import (
    MockExternalScorer,
    build_external_scoring_batch,
    make_external_pose_input,
    score_external_batch,
)
from betelgeuze_engine_v2.docking.external_scoring_context import (
    ExternalLigandTopology,
    ExternalReferenceBinding,
    ExternalScoringContext,
)

SHA_A = "a" * 64
SHA_B = "b" * 64
SHA_C = "c" * 64
SHA_D = "d" * 64
SHA_E = "e" * 64
SHA_F = "f" * 64

METHANOL_ELEMENTS = ("C", "O", "H", "H", "H", "H")
METHANOL_BONDS = ((0, 1), (0, 2), (0, 3), (0, 4), (1, 5))
METHANOL_CHARGES = (0, 0, 0, 0, 0, 0)
METHANOL_COORDINATES = (
    (0.0, 0.0, 0.0),
    (1.43, 0.0, 0.0),
    (-0.36, 1.03, 0.0),
    (-0.36, -0.51, 0.89),
    (-0.36, -0.51, -0.89),
    (2.39, 0.0, 0.0),
)


def ligand_topology(
    *,
    elements: tuple[str, ...] = METHANOL_ELEMENTS,
    bonds: tuple[tuple[int, int], ...] = METHANOL_BONDS,
    formal_charges: tuple[int, ...] = METHANOL_CHARGES,
    system_sha256: str = SHA_A,
) -> ExternalLigandTopology:
    return ExternalLigandTopology(
        elements=elements,
        bonds=bonds,
        formal_charges=formal_charges,
        system_sha256=system_sha256,
    )


def reference_binding(
    *,
    reference_ligand_sha256: str = SHA_B,
    reference_residue_sha256: str = SHA_C,
    mapping_sha256: str = SHA_D,
    coordinate_frame_id: str = "r7-fixture-frame",
) -> ExternalReferenceBinding:
    return ExternalReferenceBinding(
        reference_ligand_sha256=reference_ligand_sha256,
        reference_residue_sha256=reference_residue_sha256,
        mapping_sha256=mapping_sha256,
        coordinate_frame_id=coordinate_frame_id,
    )


def scoring_context(
    *,
    target_id: str = "1abc",
    receptor_system_sha256: str = SHA_E,
    receptor_atom_count: int = 100,
    topology: ExternalLigandTopology | None = None,
    ligand_partial_charges_sha256: str = SHA_F,
    charge_model: str = "gasteiger",
    reference: ExternalReferenceBinding | None = None,
    pocket_definition_sha256: str = SHA_A,
    scorer_id: str = "mock-external-scorer",
    scorer_version: str = "1.0.0",
    scorer_config_sha256: str = SHA_B,
    problem_fingerprint_sha256: str = SHA_C,
    search_space_fingerprint_sha256: str = SHA_D,
) -> ExternalScoringContext:
    return ExternalScoringContext(
        target_id=target_id,
        receptor_system_sha256=receptor_system_sha256,
        receptor_atom_count=receptor_atom_count,
        ligand_topology=ligand_topology() if topology is None else topology,
        ligand_partial_charges_sha256=ligand_partial_charges_sha256,
        charge_model=charge_model,
        reference=reference_binding() if reference is None else reference,
        pocket_definition_sha256=pocket_definition_sha256,
        scorer_id=scorer_id,
        scorer_version=scorer_version,
        scorer_config_sha256=scorer_config_sha256,
        problem_fingerprint_sha256=problem_fingerprint_sha256,
        search_space_fingerprint_sha256=search_space_fingerprint_sha256,
    )


def pose_input(
    context: ExternalScoringContext,
    *,
    candidate_id: str = "candidate-1",
    source_kind: str = ORIGINAL_POSE,
    source_receipt_sha256: str | None = None,
    coordinates: tuple[tuple[float, float, float], ...] = METHANOL_COORDINATES,
    elements: tuple[str, ...] = METHANOL_ELEMENTS,
    atom_mapping: tuple[int, ...] | None = None,
    coordinate_frame_id: str | None = None,
    proposal_index: int = 0,
    units: str = ANGSTROM,
):
    if source_kind == SUCCESSOR and source_receipt_sha256 is None:
        source_receipt_sha256 = SHA_F
    return make_external_pose_input(
        context=context,
        candidate_id=candidate_id,
        coordinates=coordinates,
        elements=elements,
        source_kind=source_kind,
        source_receipt_sha256=source_receipt_sha256,
        atom_mapping=atom_mapping,
        coordinate_frame_id=coordinate_frame_id,
        proposal_index=proposal_index,
        units=units,
    )


def mock_scorer(
    context: ExternalScoringContext,
    **kwargs,
) -> MockExternalScorer:
    return MockExternalScorer(
        scorer_id=context.scorer_id,
        scorer_version=context.scorer_version,
        config_fingerprint_sha256=context.scorer_config_sha256,
        **kwargs,
    )


def score_successor_row(
    context: ExternalScoringContext | None = None,
    *,
    candidate_id: str = "successor-1",
    source_receipt_sha256: str = SHA_F,
    nonfinite: bool = False,
):
    context = scoring_context() if context is None else context
    batch = build_external_scoring_batch(
        context,
        (
            pose_input(
                context,
                candidate_id=candidate_id,
                source_kind=SUCCESSOR,
                source_receipt_sha256=source_receipt_sha256,
            ),
        ),
    )
    indices = frozenset({0}) if nonfinite else frozenset()
    result = score_external_batch(
        batch,
        scorer=mock_scorer(context, nonfinite_proposal_indices=indices),
    )
    return result.rows[0]


def score_original_row(
    context: ExternalScoringContext | None = None,
    *,
    candidate_id: str = "original-1",
):
    context = scoring_context() if context is None else context
    batch = build_external_scoring_batch(
        context,
        (pose_input(context, candidate_id=candidate_id),),
    )
    return score_external_batch(batch, scorer=mock_scorer(context)).rows[0]


def score_failed_row(
    context: ExternalScoringContext | None = None,
    *,
    candidate_id: str = "successor-failed",
):
    context = scoring_context() if context is None else context
    batch = build_external_scoring_batch(
        context,
        (
            pose_input(
                context,
                candidate_id=candidate_id,
                source_kind=SUCCESSOR,
                source_receipt_sha256=SHA_F,
            ),
        ),
    )
    return score_external_batch(
        batch,
        scorer=mock_scorer(context, fail_proposal_indices=frozenset({0})),
    ).rows[0]


def context_with(**changes) -> ExternalScoringContext:
    """Return a context with fields replaced, recomputing no candidate bindings."""

    return replace(scoring_context(), **changes)
