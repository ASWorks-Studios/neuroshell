# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""
NeuroShell installed local model inventory.
Publish validated model changes through the shared runtime settings service.
"""

from dataclasses import dataclass


@dataclass
class ModelInfo:
    """Information about an available model."""
    name: str
    size_gb: float = 0
    modified: str = ""
    family: str = ""
    parameters: str = ""
    quantization: str = ""
    is_active: bool = False


class ModelManager:
    """
    Manages the supported local embedding model.

    Features:
    - Report the configured local embedding model
    - Switch active model at runtime
    - Model information display
    - Persisted native-only switching
    """

    def __init__(self, config, llm_client=None, runtime_settings=None):
        self.config = config
        self.llm = llm_client
        self.settings = runtime_settings
        self._last_models: list[ModelInfo] = []
        self._last_check: float = 0

    def list_models(self, force_refresh: bool = False) -> list[ModelInfo]:
        active = self.config.llm.model
        return [
            ModelInfo(
                name="neuroshell-coder-0.5b",
                size_gb=0.36,
                family="qwen2.5-coder",
                parameters="0.5B + BGE-Small RAG",
                quantization="Q4_K_M + INT8",
                is_active=(active == "neuroshell-coder-0.5b"),
            ),
            ModelInfo(
                name="neuroshell-bge-small",
                size_gb=0.03,
                family="bge-small-en-v1.5",
                parameters="33M Fast Router",
                quantization="INT8 ONNX",
                is_active=(active == "neuroshell-bge-small"),
            ),
        ]

    def switch_model(self, model_name: str) -> tuple[bool, str]:
        """
        Switch to a supported local model profile.
        Returns (success, message).
        """
        if not isinstance(model_name, str) or not model_name.strip():
            return False, 'Model name is required'
        model_name = model_name.strip()
        native_names = {'neuroshell-coder-0.5b', 'neuroshell-bge-small', 'neuroshell-native'}
        if model_name not in native_names:
            matches = [m.name for m in self.list_models(force_refresh=True)
                       if m.name in native_names and model_name.lower() in m.name.lower()]
            if len(matches) != 1:
                return False, f"Model '{model_name}' not found. Only bundled native models are supported."
            model_name = matches[0]
        if model_name == 'neuroshell-native':
            model_name = 'neuroshell-coder-0.5b'
        provider = 'native'

        old_model = self.config.llm.model
        if self.settings is None:
            return False, 'Runtime settings service unavailable; restart the application'
        try:
            self.settings.update({'provider': provider, 'model': model_name})
        except (ValueError, RuntimeError) as exc:
            return False, str(exc)
        self._last_models = []
        return True, f"Configured: {old_model} → {model_name} ({provider})"

    def current_model(self) -> str:
        """Get the current active model name."""
        return self.config.llm.model

    def get_active_model(self) -> str:
        """Alias for current_model."""
        return self.current_model()

    def list_available_models(self) -> list[dict]:
        """Return list of models as dicts for UI select menu."""
        models = self.list_models()
        return [
            {
                "name": m.name,
                "description": f"{m.size_gb}GB {m.parameters}".strip(),
                "is_active": m.is_active,
            }
            for m in models
        ]

    def get_model_info(self, model_name: str = "") -> ModelInfo | None:
        """Get info about a specific model."""
        target = model_name or self.config.llm.model
        models = self.list_models()
        for m in models:
            if m.name == target:
                return m
        return None

    def get_formatted_list(self) -> str:
        """Get formatted list of available models."""
        models = self.list_models(force_refresh=True)

        lines = ["\n🧠 NeuroShell Local Embedding Model:\n"]

        for m in models:
            active = " ◀ active" if m.is_active else ""
            size = f"{m.size_gb}GB" if m.size_gb else ""
            params = f" | {m.parameters}" if m.parameters else ""
            quant = f" | {m.quantization}" if m.quantization else ""
            lines.append(f"  {'→' if m.is_active else ' '} {m.name:<32} {size}{params}{quant}{active}")

        lines.append("\n  Bundled native model retrieves supported actions locally.")
        lines.append(f"  🎯 Active Model: {self.config.llm.model} (Provider: {self.config.llm.provider})")
        lines.append("  Switch: model <name>")
        return "\n".join(lines)
