//! Selection-slot view of the fixed64 allocation.
//!
//! O24 emits a 64-slot selection snapshot over `CandidateIndex` with a strict
//! permutation contract. Engine V2's allocation is also 64 slots, but the slot
//! binds a *source* (a V7 control source or a retained pool index) rather than a
//! compacted candidate ordinal. This module records that correspondence and
//! fails closed if the allocation stops being a complete 0..63 permutation.
//!
//! The mapping is structural only: it does not re-order candidates, choose
//! slots, or touch the evaluator. See `docs/o24/r53e-engine-v2-64slot-mapping.md`.

use crate::fixed64::{
    Fixed64Allocation, Fixed64Lane, FIXED64_CANDIDATE_COUNT, FIXED64_LANE_RANGES,
};
use crate::{SearchError, SearchErrorCode};

/// How a selection slot is bound to its candidate source.
///
/// The classes are the allocation's own lane classes: control lanes carry a V7
/// control index, so3 lanes carry a sequence index (and, for true-conformer
/// lanes, a rank), feature lanes are bound by lane offset and generation parent,
/// and paired retained lanes carry a retained pool index.
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord)]
pub enum SelectionSlotSource {
    /// A V7 control source index (`Fixed64Slot::v7_control_source_index`).
    V7Control(u32),
    /// An so3 sequence index (`Fixed64Slot::so3_sequence_index`) with an
    /// optional true-conformer rank.
    So3 {
        sequence_index: u8,
        true_conformer_rank: Option<u8>,
    },
    /// A retained source index (`Fixed64Slot::retained_source_index`).
    Retained(u32),
    /// A feature lane bound by lane offset and the exact generation parent.
    FeaturePair,
}

/// One slot of the 64-slot selection table.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct SelectionSlot {
    slot_index: usize,
    lane: Fixed64Lane,
    source: SelectionSlotSource,
}

impl SelectionSlot {
    #[must_use]
    pub const fn slot_index(&self) -> usize {
        self.slot_index
    }

    #[must_use]
    pub const fn lane(&self) -> Fixed64Lane {
        self.lane
    }

    #[must_use]
    pub const fn source(&self) -> SelectionSlotSource {
        self.source
    }

    /// The bound source index when the lane class carries one.
    #[must_use]
    pub const fn source_index(&self) -> Option<u32> {
        match self.source {
            SelectionSlotSource::V7Control(index) | SelectionSlotSource::Retained(index) => {
                Some(index)
            }
            SelectionSlotSource::So3 { .. } | SelectionSlotSource::FeaturePair => None,
        }
    }
}

/// The 64-slot selection table in slot order.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct SelectionSlotTable {
    slots: [SelectionSlot; FIXED64_CANDIDATE_COUNT],
}

impl SelectionSlotTable {
    #[must_use]
    pub fn slots(&self) -> &[SelectionSlot; FIXED64_CANDIDATE_COUNT] {
        &self.slots
    }

    #[must_use]
    pub fn slot(&self, index: usize) -> Option<&SelectionSlot> {
        self.slots.get(index)
    }

    /// True when every slot 0..63 appears exactly once (defensive check).
    #[must_use]
    pub fn is_complete_permutation(&self) -> bool {
        let mut seen = [false; FIXED64_CANDIDATE_COUNT];
        for slot in &self.slots {
            let index = slot.slot_index;
            if index >= FIXED64_CANDIDATE_COUNT || seen[index] {
                return false;
            }
            seen[index] = true;
        }
        seen.iter().all(|seen| *seen)
    }
}

/// Build the selection-slot table from an allocation.
///
/// Fails closed with `InternalInvariant` when the allocation is not a complete
/// 0..63 permutation, when a slot sits outside its lane range, or when a slot
/// does not bind exactly one source. Those states are unreachable through the
/// public allocation builder; the checks guard the mapping boundary.
pub fn selection_slots_from_fixed64(
    allocation: &Fixed64Allocation,
) -> Result<SelectionSlotTable, SearchError> {
    let mut slots: Vec<SelectionSlot> = Vec::with_capacity(FIXED64_CANDIDATE_COUNT);
    let mut seen = [false; FIXED64_CANDIDATE_COUNT];
    for slot in allocation.slots() {
        let index = slot.slot_index();
        if index >= FIXED64_CANDIDATE_COUNT || seen[index] {
            return Err(invariant(format!(
                "selection slot {index} is out of range or repeated"
            )));
        }
        seen[index] = true;

        let Some((_, start, end)) = FIXED64_LANE_RANGES
            .iter()
            .find(|(lane, _, _)| *lane == slot.lane())
        else {
            return Err(invariant(format!(
                "selection slot {index} has no lane range"
            )));
        };
        if index < *start || index > *end {
            return Err(invariant(format!(
                "selection slot {index} is outside its lane range {start}..={end}"
            )));
        }
        if slot.lane_offset() != index - start {
            return Err(invariant(format!(
                "selection slot {index} reports lane offset {} for lane start {start}",
                slot.lane_offset()
            )));
        }

        let source = slot_source(slot).ok_or_else(|| {
            invariant(format!(
                "selection slot {index} does not bind its lane's source"
            ))
        })?;

        slots.push(SelectionSlot {
            slot_index: index,
            lane: slot.lane(),
            source,
        });
    }

    if slots.len() != FIXED64_CANDIDATE_COUNT || !seen.iter().all(|seen| *seen) {
        return Err(invariant(
            "selection slots are not a complete 0..63 permutation",
        ));
    }

    Ok(SelectionSlotTable {
        slots: slots
            .try_into()
            .expect("selection slot table has exactly 64 entries"),
    })
}

fn slot_source(slot: &crate::fixed64::Fixed64Slot) -> Option<SelectionSlotSource> {
    use Fixed64Lane::{
        ComplementaryCharge, DeterministicIndependentSo3, LigandAcceptorToReceptorDonor,
        LigandDonorToReceptorAcceptor, PairedRetainedControls, PocketCenteredControls,
        PrincipalAxisShape, TrueConformerIndependentSo3, UniformSourceControls,
    };
    match slot.lane() {
        PocketCenteredControls | UniformSourceControls => slot
            .v7_control_source_index()
            .filter(|_| slot.retained_source_index().is_none())
            .map(SelectionSlotSource::V7Control),
        DeterministicIndependentSo3 => {
            slot.so3_sequence_index()
                .map(|sequence_index| SelectionSlotSource::So3 {
                    sequence_index,
                    true_conformer_rank: None,
                })
        }
        TrueConformerIndependentSo3 => {
            let sequence_index = slot.so3_sequence_index()?;
            let rank = slot.true_conformer_rank()?;
            Some(SelectionSlotSource::So3 {
                sequence_index,
                true_conformer_rank: Some(rank),
            })
        }
        PairedRetainedControls => slot
            .retained_source_index()
            .filter(|_| slot.v7_control_source_index().is_none())
            .map(SelectionSlotSource::Retained),
        LigandDonorToReceptorAcceptor
        | LigandAcceptorToReceptorDonor
        | ComplementaryCharge
        | Fixed64Lane::AromaticPlane
        | PrincipalAxisShape => Some(SelectionSlotSource::FeaturePair),
    }
}

fn invariant(detail: impl Into<String>) -> SearchError {
    SearchError::new(SearchErrorCode::InternalInvariant, detail)
}
