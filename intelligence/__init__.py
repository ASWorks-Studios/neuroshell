# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
# NeuroShell Intelligence Layer (PEP 562 lazy re-exports to keep CLI/module startup fast)
from __future__ import annotations

import importlib

_EXPORTS: dict[str, tuple[str, str]] = {
    "AgentPlanner": ("intelligence.agent", "AgentPlanner"),
    "Autocomplete": ("intelligence.autocomplete", "Autocomplete"),
    "BookmarkManager": ("intelligence.bookmarks", "BookmarkManager"),
    "ChainBuilder": ("intelligence.chain_builder", "ChainBuilder"),
    "ErrorFixer": ("intelligence.error_fixer", "ErrorFixer"),
    "Explainer": ("intelligence.explainer", "Explainer"),
    "FuzzyCorrector": ("intelligence.fuzzy_corrector", "FuzzyCorrector"),
    "PipelineBuilder": ("intelligence.pipeline_builder", "PipelineBuilder"),
    "ProjectDetector": ("intelligence.project_detector", "ProjectDetector"),
    "CorrectionDelta": ("intelligence.recursive_learner", "CorrectionDelta"),
    "FailureCategory": ("intelligence.recursive_learner", "FailureCategory"),
    "RecursiveLearner": ("intelligence.recursive_learner", "RecursiveLearner"),
    "SafetyChecker": ("intelligence.safety", "SafetyChecker"),
    "ScriptGenerator": ("intelligence.script_generator", "ScriptGenerator"),
    "Translator": ("intelligence.translator", "Translator"),
}

__all__ = [
    "Translator", "SafetyChecker", "ErrorFixer",
    "Explainer", "Autocomplete", "PipelineBuilder",
    "FuzzyCorrector", "ChainBuilder", "ProjectDetector",
    "BookmarkManager", "AgentPlanner", "ScriptGenerator",
    "RecursiveLearner", "CorrectionDelta", "FailureCategory",
]


def __getattr__(name: str):
    if name in _EXPORTS:
        module_name, attr_name = _EXPORTS[name]
        module = importlib.import_module(module_name)
        value = getattr(module, attr_name)
        globals()[name] = value
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

