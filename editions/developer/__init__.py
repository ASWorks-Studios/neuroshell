"""
NeuroShell Developer Edition — Backward Compatibility Package.
Maps 'editions.developer' imports to 'editions.standard'.
"""

from editions.standard import (
    DEV_PATTERNS,
    ExecutionResult,
    GitHubAccessManager,
    GitOps,
    UniversalCodeRunner,
    translate_dev_intent,
)

__all__ = ["DEV_PATTERNS", "ExecutionResult", "GitHubAccessManager", "GitOps", "UniversalCodeRunner", "translate_dev_intent"]
