"""cstack external adapters (kept isolated from the zero-dependency kernel)."""

from cstack.adapters.github_pr import DraftPRPayload, DryRunGitHubAdapter, GhCliGitHubAdapter

__all__ = [
    "DraftPRPayload",
    "DryRunGitHubAdapter",
    "GhCliGitHubAdapter",
]
