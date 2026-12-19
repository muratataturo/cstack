"""cstack kernel: policy, contracts, math, ledger, bus, delivery, engine, backup."""

from cstack.kernel.backup import backup_and_verify, backup_capabilities, decrypt_backup, encrypted_backup_and_verify
from cstack.kernel.bus import Bus, Flow
from cstack.kernel.connections import ConnectionSpec, DEFAULT_CONNECTIONS, check_connections
from cstack.kernel.consent import check_contract_and_consent, validate_handoff_contract
from cstack.kernel.contracts import (
    AUTHORITY_TIERS,
    DEFAULT_EVENT_GROUPS,
    EVENT_SCHEMA_VERSION,
    AuditEnvelope,
    ContractError,
    EventEnvelope,
    PermissionDeniedError,
    build_audit_envelope,
    validate_event,
)
from cstack.kernel.delivery import OutboxDispatcher, verify_hmac_webhook
from cstack.kernel.engine import KernelEngine
from cstack.kernel.ledger import DecisionLedger, verify_hash_chain
from cstack.kernel.math import (
    MathIntegrityError,
    gross_margin,
    ltv_cac_ratio,
    safe_sum_decimal,
    to_decimal,
)
from cstack.kernel.policy import POLICY_SCOPES, Policy, PolicyError, init_workspace

__all__ = [
    "AUTHORITY_TIERS",
    "AuditEnvelope",
    "Bus",
    "ConnectionSpec",
    "ContractError",
    "DEFAULT_CONNECTIONS",
    "DEFAULT_EVENT_GROUPS",
    "DecisionLedger",
    "EVENT_SCHEMA_VERSION",
    "EventEnvelope",
    "Flow",
    "KernelEngine",
    "MathIntegrityError",
    "OutboxDispatcher",
    "POLICY_SCOPES",
    "PermissionDeniedError",
    "Policy",
    "PolicyError",
    "backup_and_verify",
    "backup_capabilities",
    "build_audit_envelope",
    "check_connections",
    "check_contract_and_consent",
    "decrypt_backup",
    "encrypted_backup_and_verify",
    "gross_margin",
    "init_workspace",
    "ltv_cac_ratio",
    "safe_sum_decimal",
    "to_decimal",
    "validate_event",
    "validate_handoff_contract",
    "verify_hash_chain",
    "verify_hmac_webhook",
]
