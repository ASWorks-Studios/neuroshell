"""Compatibility import; shared safety is owned by core, not retired tooling."""
from core.scope_guard import EngagementScope, ScopeGuard

__all__ = ["EngagementScope", "ScopeGuard"]
