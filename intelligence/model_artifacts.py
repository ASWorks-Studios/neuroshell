"""Versioned model/index integrity contract. Checksums detect mixing and corruption.

An artifact manifest is not a signature: obtain bundles from a trusted publisher.
"""
import hashlib
import json
import re
from pathlib import Path

CONTRACT = {
    "dimension": 384,
    "max_tokens": 128,
    "output": "sentence_embedding",
    "normalization": "l2",
    "encoder": "bge-small-en-v1.5-int8",
    "query_normalization": "slots-v2",
}
REQUIRED = {"bge_small_int8.onnx", "vocab.txt", "canonical_recipes.json", "action_vectors.db"}
SLM_FILES = {"neuroshell-coder-0.5b-q4_k_m.gguf", "neuroshell-fixer-lora.gguf", "neuroshell-explain-lora.gguf"}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_manifest(directory: Path, *, provenance: str) -> dict:
    slm_present = {name: sha256(directory / name) for name in sorted(SLM_FILES) if (directory / name).is_file()}
    manifest: dict = {
        "schema_version": 2,
        "encoding": CONTRACT,
        "provenance": provenance,
        "files": {name: sha256(directory / name) for name in sorted(REQUIRED)},
    }
    if slm_present:
        manifest["slm_files"] = slm_present
    temporary = directory / "manifest.json.tmp"
    temporary.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    temporary.replace(directory / "manifest.json")
    return manifest


def validate_manifest(directory: Path, *, require_slm: bool = False) -> dict:
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("schema_version") != 2 or manifest.get("encoding") != CONTRACT:
        raise ValueError("Unsupported model encoding contract")
    files = manifest.get("files", {})
    if set(files) != REQUIRED:
        raise ValueError("Manifest must contain exactly the runtime bundle files")
    for name, expected in files.items():
        path = directory / name
        if path.is_symlink() or not path.is_file() or sha256(path) != expected:
            raise ValueError(f"Artifact integrity check failed: {name}")
    slm_files = manifest.get("slm_files", {})
    if not isinstance(slm_files, dict) or set(slm_files) - SLM_FILES:
        raise ValueError("Manifest contains unexpected SLM files")
    if require_slm and set(slm_files) != SLM_FILES:
        raise ValueError("Manifest is missing required SLM files")
    for name, expected in slm_files.items():
        path = directory / name
        if path.is_symlink() or not path.is_file() or sha256(path) != expected:
            raise ValueError(f"SLM artifact integrity check failed: {name}")
    return manifest


def normalize_query(query: str) -> str:
    text = re.sub(r"https?://\S+", "{url}", query.strip(), flags=re.I)
    text = re.sub(r"\b\d{1,3}(?:\.\d{1,3}){3}/\d{1,2}\b", "{subnet}", text)
    return re.sub(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", "{target}", text)
