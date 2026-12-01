"""Lazy public extension exports; importing the package starts no optional services."""
from importlib import import_module

_EXPORTS = {
    'AuditTrail': ('extensions.enterprise', 'AuditTrail'),
    'AutoDocsGenerator': ('extensions.auto_docs', 'AutoDocsGenerator'),
    'ClipboardManager': ('extensions.clipboard', 'ClipboardManager'),
    'CommandPalette': ('extensions.desktop_features', 'CommandPalette'),
    'DiffPreview': ('extensions.desktop_features', 'DiffPreview'),
    'MachineSync': ('extensions.config_transfer', 'MachineSync'),
    'NotebookMode': ('extensions.desktop_features', 'NotebookMode'),
    'ProjectInfo': ('extensions.smart_intel', 'ProjectInfo'),
    'RiskAssessment': ('extensions.smart_intel', 'RiskAssessment'),
    'SessionMemory': ('extensions.session_memory', 'SessionMemory'),
    'SessionRecorder': ('extensions.session_recorder', 'SessionRecorder'),
    'SmartAutocomplete': ('extensions.desktop_features', 'SmartAutocomplete'),
    'SmartErrorRecovery': ('extensions.error_recovery', 'SmartErrorRecovery'),
    'SmartNotifications': ('extensions.platform_features', 'SmartNotifications'),
    'SnippetManager': ('extensions.desktop_features', 'SnippetManager'),
    'ThemeEngine': ('extensions.desktop_features', 'ThemeEngine'),
    'UserRole': ('extensions.enterprise', 'UserRole'),
    'VulnerabilityScanner': ('extensions.enterprise', 'VulnerabilityScanner'),
    'WorkspaceProfileManager': ('extensions.workspace_profiles', 'WorkspaceProfileManager'),
    'detect_project': ('extensions.smart_intel', 'detect_project'),
    'explain_command': ('extensions.smart_intel', 'explain_command'),
    'score_risk': ('extensions.smart_intel', 'score_risk'),
}

__all__ = list(_EXPORTS)


def __getattr__(name):
    if name not in _EXPORTS:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module, attribute = _EXPORTS[name]
    value = getattr(import_module(module), attribute)
    globals()[name] = value
    return value


def __dir__():
    return sorted(set(globals()) | set(__all__))
