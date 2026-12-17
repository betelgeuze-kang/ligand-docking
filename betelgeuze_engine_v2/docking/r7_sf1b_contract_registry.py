"""Single source of truth for the SF-1B execution-control contracts.

The Wave 12 approval request repeated hand-written contract identifiers that
drifted from the implementation.  Every approval-package builder, readiness
check and conformance test must import the identifiers from this module instead
of restating the strings.
"""

from __future__ import annotations

from .r7_sf1b_prepared_context import (
    CONTEXT_CONTRACT,
    CONVERSION_CONTRACT,
    DRY_RUN_CONTRACT,
    PROPOSAL_BINDING_CONTRACT,
)
from .r7_sf1b_prepared_run import (
    NATIVE_WORKER_REQUEST_CONTRACT,
    PREPARED_RUN_CONTEXT_CONTRACT,
)

REENTRY_CLI_CONTRACT = "r7-sf1b-reentry/1.0.0"

# The exact mapping serialized into approval-request.json["contracts"].
SF1B_APPROVAL_CONTRACTS: dict[str, str] = {
    "sf1b_context": CONTEXT_CONTRACT,
    "context_conversion": CONVERSION_CONTRACT,
    "proposal_binding": PROPOSAL_BINDING_CONTRACT,
    "worker_serialization_dry_run": DRY_RUN_CONTRACT,
    "prepared_run_context": PREPARED_RUN_CONTEXT_CONTRACT,
    "reentry_cli": REENTRY_CLI_CONTRACT,
}

# Contract identifiers that the readiness report must prove against the source
# modules.  The values are object identities of the imported constants, not
# independent copies.
READINESS_CONTRACT_VALUES: dict[str, str] = {
    "CONTEXT_CONTRACT": CONTEXT_CONTRACT,
    "CONVERSION_CONTRACT": CONVERSION_CONTRACT,
    "PROPOSAL_BINDING_CONTRACT": PROPOSAL_BINDING_CONTRACT,
    "DRY_RUN_CONTRACT": DRY_RUN_CONTRACT,
    "PREPARED_RUN_CONTEXT_CONTRACT": PREPARED_RUN_CONTEXT_CONTRACT,
    "NATIVE_WORKER_REQUEST_CONTRACT": NATIVE_WORKER_REQUEST_CONTRACT,
}

__all__ = [
    "CONTEXT_CONTRACT",
    "CONVERSION_CONTRACT",
    "DRY_RUN_CONTRACT",
    "NATIVE_WORKER_REQUEST_CONTRACT",
    "PREPARED_RUN_CONTEXT_CONTRACT",
    "PROPOSAL_BINDING_CONTRACT",
    "READINESS_CONTRACT_VALUES",
    "REENTRY_CLI_CONTRACT",
    "SF1B_APPROVAL_CONTRACTS",
]
