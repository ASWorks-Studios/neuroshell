# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Tests for multi-path model discovery, background preload, and IPC model hot-reload."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from core.ipc_server import NamedPipeServer
from intelligence.local_slm import LocalSLMEngine, _resolve_default_models_dir
from intelligence.model_artifacts import REQUIRED, SLM_FILES, write_manifest
from intelligence.native_engine import get_native_engine, reload_native_engine


def test_local_slm_discovers_user_home_models_when_repo_dir_missing(tmp_path, monkeypatch):
    fake_root = tmp_path / "app_root"
    fake_root.mkdir()
    fake_home = tmp_path / "user_home"
    user_models = fake_home / ".neuroshell" / "models" / "native_ai"
    user_models.mkdir(parents=True)
    for name in REQUIRED | SLM_FILES:
        (user_models / name).write_bytes(name.encode("utf-8"))
    write_manifest(user_models, provenance="test-home")

    monkeypatch.delenv("NEUROSHELL_MODEL_DIR", raising=False)
    monkeypatch.setattr(Path, "home", lambda: fake_home)

    resolved = _resolve_default_models_dir(fake_root)
    assert resolved == user_models

    eng = LocalSLMEngine(models_dir=user_models)
    assert eng.models_dir == user_models
    assert eng.base_gguf == user_models / "neuroshell-coder-0.5b-q4_k_m.gguf"


def test_reload_native_engine_picks_up_newly_installed_models(tmp_path, monkeypatch):
    models_dir = tmp_path / "models" / "native_ai"
    models_dir.mkdir(parents=True)
    monkeypatch.setenv("NEUROSHELL_MODEL_DIR", str(models_dir))

    get_native_engine.cache_clear()
    eng_missing = get_native_engine()
    assert eng_missing.get_status()["ready"] is False

    # Place minimal verified files (vocab + manifest + canonical_recipes + action_vectors placeholder)
    (models_dir / "vocab.txt").write_text("[CLS]\n[SEP]\n[UNK]\n", encoding="utf-8")
    (models_dir / "canonical_recipes.json").write_text("[]", encoding="utf-8")
    (models_dir / "bge_small_int8.onnx").write_bytes(b"not-real-onnx")
    (models_dir / "action_vectors.db").write_bytes(b"")
    write_manifest(models_dir, provenance="test-reload")

    eng_reloaded = reload_native_engine()
    assert eng_reloaded is not eng_missing
    assert eng_reloaded.models_dir == models_dir
    assert eng_reloaded.get_status()["artifacts_verified"] is True
    get_native_engine.cache_clear()


def test_ipc_status_and_reload_models_contract(tmp_path, monkeypatch):
    models_dir = tmp_path / "models" / "native_ai"
    models_dir.mkdir(parents=True)
    monkeypatch.setenv("NEUROSHELL_MODEL_DIR", str(models_dir))
    get_native_engine.cache_clear()

    shell = SimpleNamespace(
        config=SimpleNamespace(llm=SimpleNamespace(provider="local", model="Dual-Engine v2")),
        edition="standard",
        translator=SimpleNamespace(_native_engine=None),
    )
    server = NamedPipeServer(shell, max_workers=2)

    server._models_loading = True
    loading_status = server._dispatch_method("status", {})
    assert loading_status["status"] == "ready"
    assert loading_status["model_state"] == "loading"
    assert loading_status["model"] == "Model Loading..."

    server._models_loading = False
    idle_status = server._dispatch_method("status", {})
    assert idle_status["status"] == "ready"
    assert idle_status["tier1_ready"] is False
    assert idle_status["model_state"] == "missing"

    reloaded = server._dispatch_method("reload_models", {})
    assert reloaded["status"] == "ready"
    assert "tier1_ready" in reloaded and "tier2_ready" in reloaded and "model_state" in reloaded
    get_native_engine.cache_clear()
