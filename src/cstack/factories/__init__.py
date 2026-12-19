"""cstack factories F2-F5: Corporate Ops, Executive Resilience, Sales Core, and Trust Pack."""

from cstack.factories.corporate_ops import audit_corporate_ops
from cstack.factories.resilience import audit_resilience, compute_dilution
from cstack.factories.sales_core import bridge_losses_to_steering, verify_proposal_bundle
from cstack.factories.trust_pack import build_trust_pack

__all__ = [
    "audit_corporate_ops",
    "audit_resilience",
    "bridge_losses_to_steering",
    "build_trust_pack",
    "compute_dilution",
    "verify_proposal_bundle",
]
