"""
NeuroShell Developer Edition Patterns — Backward Compatibility Module.
Maps 'editions.developer.dev_patterns' to 'editions.standard.dev_patterns'.
"""

from editions.standard.dev_patterns import DEV_PATTERNS, translate_dev_intent

__all__ = ["DEV_PATTERNS", "translate_dev_intent"]
