"""Retirement shim: network-dependent AI provider switching has been removed."""


def check_internet(timeout: float = 2.0) -> bool:
    return False


def check_ollama(host: str = "127.0.0.1", port: int = 11434, timeout: float = 1.0) -> bool:
    return False


def check_provider(provider: str, timeout: float = 2.0) -> bool:
    return False


class OfflineFallbackManager:
    def __init__(self, config):
        self._config = config

    def get_active_provider(self) -> tuple[str, str]:
        return "native", "Local-only; hosted inference and fallback are retired."

    @property
    def status(self) -> dict:
        return {"configured_provider": "native", "local_only": True}
