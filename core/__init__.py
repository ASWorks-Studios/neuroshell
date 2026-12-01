"""Lazy core exports: migration/diagnostic imports must not load execution services."""
from importlib import import_module

_EXPORTS = {
    "ShellExecutor": ("core.executor", "ShellExecutor"),
    "ContextManager": ("core.context", "ContextManager"),
    "HistoryStore": ("core.history", "HistoryStore"),
    "CommandRecord": ("core.history", "CommandRecord"),
    "OutputParser": ("core.output_parser", "OutputParser"),
}
__all__ = list(_EXPORTS)


def __getattr__(name):
    if name not in _EXPORTS:
        raise AttributeError(name)
    module, attribute = _EXPORTS[name]
    value = getattr(import_module(module), attribute)
    globals()[name] = value
    return value
