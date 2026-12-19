"""cstack co-evolution engine: conformance suite, structural scanner, and drift reporter."""

from cstack.coevolve.conformance import run_conformance
from cstack.coevolve.drift import SUPPORTED_CAPABILITIES, compute_drift, render_pr_checklist
from cstack.coevolve.scanner import CAPABILITY_RULES, scan_repository_structure

__all__ = [
    "CAPABILITY_RULES",
    "SUPPORTED_CAPABILITIES",
    "compute_drift",
    "render_pr_checklist",
    "run_conformance",
    "scan_repository_structure",
]
