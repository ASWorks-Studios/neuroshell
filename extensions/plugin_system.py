"""Inert compatibility types for retired Python plugins. No user files are read."""
from dataclasses import dataclass, field

from core.retired_python_plugins import reject


@dataclass
class PluginMeta:
    name: str
    version: str = "1.0.0"
    author: str = ""
    description: str = ""
    commands: list[str] = field(default_factory=list)
    capabilities: list[str] = field(default_factory=list)
    hooks: list[str] = field(default_factory=list)


@dataclass
class LoadedPlugin:
    name: str
    module: object
    meta: PluginMeta
    file_path: str
    loaded_at: float = 0.0
    modified_at: float = 0.0

    @property
    def stale(self) -> bool:
        reject()
        return False


class PluginSystem:
    """Compatibility tombstone; even stale instances cannot load or invoke code."""
    __init__ = reject
    _load_trusted_plugins = reject
    _save_trusted_plugins = reject
    _plugin_sha256 = reject
    _is_trusted_plugin = reject
    trust_plugin = reject
    untrust_plugin = reject
    list_trusted_plugins = reject
    discover = reject
    load = reject
    unload = reject
    reload = reject
    reload_stale = reject
    load_all = reject
    register_hook = reject
    trigger_hook = reject
    execute_command = reject
    get_all_commands = reject
    list_plugins = reject
    _plugin_name_from_callback = reject
    _can_register_hook = reject
    _belongs_to = reject
