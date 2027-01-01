# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""NeuroShell Tier-1 Native AI Router (BGE-Small INT8 ONNX, 384-d + WordPiece).

Zero cloud dependencies, < 15 ms CPU latency, ~134 MB RAM, strict fail-closed
SHA-256 manifest verification, and multi-prototype similarity matching + RAG export.
"""
from __future__ import annotations

import json
import logging
import os
import platform
import re
import sqlite3
import sys
import threading
import unicodedata
from collections import OrderedDict
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

from core.shell_syntax import chain_commands, shell_name
from intelligence.action_contract import (
    clarification_reason,
    constraint_numbers,
    destructive_command,
    destructive_intent,
    render_slots,
    request_constraint_reason,
)
from intelligence.request_language import normalize_request

try:
    import numpy as _np
except ImportError:
    _np = None  # type: ignore[assignment]

_log = logging.getLogger("neuroshell.native_ai")

_EMBEDDING_DIM = 384
_MAX_SEQ_LEN = 128

_CONJ_SPLIT_RE = re.compile(r"\s+(?:and\s+then|then|and|,)\s+", re.IGNORECASE)
_EMBEDDING_CACHE_MAXSIZE = 1024
_WORD_RE = re.compile(r"\w+")
_DISCARD_RE = re.compile(r"\b(discard|reset|wipe|nuke|delete|remove|kill|terminate|force)\b", re.IGNORECASE)
_URL_RE = re.compile(r"(https?://\S+)", re.IGNORECASE)
_SUBNET_RE = re.compile(r"\b(\d{1,3}(?:\.\d{1,3}){3}/\d{1,2})\b")
_IP_RE = re.compile(r"\b(\d{1,3}(?:\.\d{1,3}){3})\b")
_DOMAIN_RE = re.compile(r"\b([a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)+)\b")
_NUMERIC_PREFIX_RE = re.compile(r"^\d+\.\d+")
_PORT_RE = re.compile(
    r"(?:\bport\s+|:)(\d{1,5})\b",
    re.IGNORECASE,
)
_BRANCH_RE = re.compile(r"(?:branch\s+(?:called\s+|named\s+)?)([a-zA-Z0-9_\-\./]+)", re.IGNORECASE)
_EXT_RE = re.compile(r"\b([a-zA-Z0-9]+)\s+files\b", re.IGNORECASE)
_VALUE_PATTERN = r'(?:"([^"\r\n]+)"|\'([^\'\r\n]+)\'|([^\s]+))'
_DIR_RE = re.compile(r"(?:folder|directory)\s+" + _VALUE_PATTERN, re.IGNORECASE)
_OUT_RE = re.compile(r"(?:into\s+(?:archive\s+)?|archive\s+(?:(?:named|called)\s+)?)" + _VALUE_PATTERN, re.IGNORECASE)
_ARCHIVE_EXT_RE = re.compile(r"\.(?:tar\.gz|tgz|zip)$", re.IGNORECASE)
_FILE_RE = re.compile(r"(?:file|script)\s+" + _VALUE_PATTERN, re.IGNORECASE)
_CONTAINER_RE = re.compile(r"(?:container\s+)([a-zA-Z0-9_\-\.]+)", re.IGNORECASE)
_HOST_RE = re.compile(r"\b(?:host|ping|ssh\s+(?:to\s+)?|connect\s+(?:to\s+)?)([a-zA-Z0-9_\-\.]+)\b", re.IGNORECASE)
_USER_RE = re.compile(r"\b(user(?:name)?|login|as)\s+([a-zA-Z0-9_\-]+)", re.IGNORECASE)
_NS_RE = re.compile(r"\bnamespace\s+([a-zA-Z0-9][a-zA-Z0-9_\-]*)", re.IGNORECASE)
_DEPLOY_RE = re.compile(r"\bdeployment\s+([a-zA-Z0-9][a-zA-Z0-9_\-]*)", re.IGNORECASE)
_POD_RE = re.compile(r"\bpod\s+([a-zA-Z0-9][a-zA-Z0-9_\-\.]*)", re.IGNORECASE)
_SERVICE_RE = re.compile(r"\bservice\s+([a-zA-Z0-9][a-zA-Z0-9_\-\.@]*)", re.IGNORECASE)
_MSG_RE = re.compile(r"\b(?:with\s+)?message\s+" + _VALUE_PATTERN, re.IGNORECASE)
_COUNT_RE = re.compile(r"\b(?:top|highest|first|last)\s+(\d+)\b", re.IGNORECASE)
_HASH_RE = re.compile(r"\b(?:commit|revert)\s+([a-f0-9]{7,40})\b", re.IGNORECASE)
_NAME_RE = re.compile(r"\b(?:named|called|name)\s+" + _VALUE_PATTERN, re.IGNORECASE)
_PASSWORD_RE = re.compile(r"\b(?:password|pass)\s+" + _VALUE_PATTERN, re.IGNORECASE)
_REPO_RE = re.compile(r"(?<![./\w])([a-zA-Z0-9][a-zA-Z0-9_.-]*/[a-zA-Z0-9][a-zA-Z0-9_.-]*)(?![/\w])")
_SIZE_RE = re.compile(r"\b(?:larger|bigger|over|above|greater)\s+(?:than\s+)?(\d+)\s*(kb|mb|gb|k|m|g)\b", re.IGNORECASE)
_PKG_RE = re.compile(
    r"\b(?:pip|npm|brew|winget|python\s+package|javascript\s+package)\s+(?:install|add|search)\s+([a-zA-Z0-9_.\-@/]+)"
    r"|\binstall\s+(?:python|javascript|node)?\s*(?:package|dependency|library)?\s*([a-zA-Z0-9_.\-@/]+)\s+(?:using|with|via)\s+(?:pip|npm|brew|winget)\b",
    re.IGNORECASE,
)
_PATTERN_RE = re.compile(r"\b(?:text|pattern|string|word|grep(?:\s+for)?)\s+" + _VALUE_PATTERN, re.IGNORECASE)
_LANG_EXT_MAP = {
    "python": "py",
    "javascript": "js",
    "typescript": "ts",
    "rust": "rs",
    "golang": "go",
    "markdown": "md",
    "yaml": "yml",
    "c++": "cpp",
    "csharp": "cs",
    "powershell": "ps1",
    "shell": "sh",
    "bash": "sh",
}

_NON_DOMAIN_EXTS = (
    ".py", ".pyw", ".cpp", ".cc", ".cxx", ".c", ".h", ".hpp", ".rs", ".go",
    ".java", ".kt", ".cs", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx",
    ".dart", ".rb", ".php", ".lua", ".swift", ".zig", ".tf", ".vue", ".svelte", ".gradle",
    ".json", ".jsonl", ".txt", ".md", ".markdown", ".rst", ".log", ".zip",
    ".tar", ".gz", ".tgz", ".bz2", ".xz", ".7z", ".rar", ".pdf", ".doc",
    ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".csv", ".tsv", ".xml",
    ".html", ".htm", ".css", ".scss", ".yaml", ".yml", ".toml", ".ini",
    ".cfg", ".conf", ".env", ".lock", ".sh", ".bash", ".zsh", ".ps1",
    ".bat", ".cmd", ".exe", ".dll", ".so", ".dylib", ".wasm", ".db",
    ".sqlite", ".sql", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".ico",
    ".mp3", ".mp4", ".wav", ".bak", ".tmp", ".swp", ".out", ".err",
    ".pem", ".key", ".crt", ".pub",
)

_SLOT_STOPWORDS = frozenset({
    "from", "to", "in", "on", "of", "the", "a", "an", "all", "local",
    "remote", "current", "this", "that", "for", "with", "into", "out",
    "up", "down", "and", "or", "by", "at", "off", "back", "now", "as",
    "is", "are", "was", "were", "be", "my", "our", "your", "using",
    "named", "called", "host", "server", "port", "latency", "packet",
})

_AS_NON_USER_WORDS = frozenset({
    "table", "json", "csv", "yaml", "yml", "xml", "html", "text", "plain",
    "markdown", "md", "list", "tree", "graph", "chart", "compact", "oneline",
    "summary", "wide", "raw", "pretty", "ascii", "utf8", "a", "an", "the",
    "well", "soon", "fast", "long", "much", "many", "default", "standard",
    "follows", "expected", "requested", "needed", "possible", "zip", "tar",
})


class WordPieceTokenizer:
    """Fast pure-Python BERT WordPiece tokenizer requiring only vocab.txt."""

    def __init__(self, vocab_path: Path, max_length: int = _MAX_SEQ_LEN) -> None:
        self.vocab: dict[str, int] = {}
        with vocab_path.open("r", encoding="utf-8") as f:
            for idx, line in enumerate(f):
                tok = line.rstrip("\r\n")
                if tok:
                    self.vocab[tok] = idx
        if "[CLS]" not in self.vocab or "[SEP]" not in self.vocab or "[UNK]" not in self.vocab:
            raise ValueError("Invalid WordPiece vocab.txt: missing [CLS]/[SEP]/[UNK]")
        self.cls_id = self.vocab["[CLS]"]
        self.sep_id = self.vocab["[SEP]"]
        self.unk_id = self.vocab["[UNK]"]
        self.max_length = max_length

    @staticmethod
    def _clean_and_basic_tokenize(text: str) -> list[str]:
        out: list[str] = []
        buf: list[str] = []
        for ch in unicodedata.normalize("NFD", text.lower()):
            if unicodedata.category(ch) == "Mn":
                continue
            if ch.isspace():
                if buf:
                    out.append("".join(buf))
                    buf.clear()
            elif unicodedata.category(ch).startswith(("P", "S")):
                if buf:
                    out.append("".join(buf))
                    buf.clear()
                out.append(ch)
            else:
                buf.append(ch)
        if buf:
            out.append("".join(buf))
        return out

    def encode_ids(self, text: str) -> tuple[list[int], bool]:
        if not text or not text.strip():
            return [], False
        tokens = self._clean_and_basic_tokenize(text)
        if not tokens:
            return [], False
        subword_ids: list[int] = [self.cls_id]
        overflow = False
        max_body = self.max_length - 1
        for word in tokens:
            if len(word) > 100:
                subword_ids.append(self.unk_id)
                continue
            start = 0
            word_ids: list[int] = []
            matched_all = True
            while start < len(word):
                end = len(word)
                hit: int | None = None
                while start < end:
                    piece = ("##" if start > 0 else "") + word[start:end]
                    if piece in self.vocab:
                        hit = self.vocab[piece]
                        break
                    end -= 1
                if hit is None:
                    matched_all = False
                    break
                word_ids.append(hit)
                start = end
            if not matched_all:
                word_ids = [self.unk_id]
            for tid in word_ids:
                if len(subword_ids) >= max_body:
                    overflow = True
                    break
                subword_ids.append(tid)
            if overflow:
                break
        subword_ids.append(self.sep_id)
        return subword_ids, overflow


@dataclass
class NativeMatch:
    """Result from on-device Neural Core."""
    action_id: str
    category: str
    canonical_nl: str
    command: str
    confidence: float
    is_destructive: bool
    explanation: str
    slots: dict[str, str] = field(default_factory=dict)


class NativeEngine:
    """
    NeuroShell Tier-1 Autonomous Neural Core.
    Powered by fine-tuned BGE-Small INT8 ONNX + SQLite 384-d Vector Registry.
    Zero network requests, ~6 ms latency, ~134 MB RAM.
    """

    def __init__(self, models_dir: str | Path | None = None, *, verify_artifacts: bool = True) -> None:
        if models_dir is None:
            base = Path(__file__).resolve().parent.parent
            override = os.environ.get("NEUROSHELL_MODEL_DIR")
            candidate_paths = ([Path(override).expanduser()] if override else []) + [
                base / "models" / "native_ai",
                Path(sys.prefix) / "share" / "neuroshell" / "models" / "native_ai",
                Path.home() / ".neuroshell" / "models" / "native_ai",
            ]
            self.models_dir = (Path(override).expanduser() if override else next(
                (
                    p for p in candidate_paths
                    if (
                        p.is_dir()
                        and (p / "vocab.txt").is_file()
                        and (p / "bge_small_int8.onnx").is_file()
                        and (p / "manifest.json").is_file()
                    )
                ),
                next(
                    (
                        p for p in candidate_paths
                        if p.is_dir() and (p / "vocab.txt").is_file() and (p / "bge_small_int8.onnx").is_file()
                    ),
                    base / "models" / "native_ai",
                ),
            ))
        else:
            self.models_dir = Path(models_dir)

        self.onnx_path = self.models_dir / "bge_small_int8.onnx"
        self.db_path = self.models_dir / "action_vectors.db"
        self.catalog_path = self.models_dir / "canonical_recipes.json"
        self.tokenizer_path = self.models_dir / "vocab.txt"

        self._session: Any = None
        self._tokenizer: WordPieceTokenizer | None = None
        self._recipes: list[dict] = []
        self._cached_vectors: list[tuple[dict, Any]] = []
        self._canonical_exact: dict[str, dict] = {}
        self._prototype_exact: dict[str, dict] = {}
        self._prototype_entries: list[dict] = []
        self._prototype_matrix: Any = None
        self._recipe_tokens: list[tuple[dict, frozenset[str], str]] = []
        self._embedding_cache: OrderedDict[str, Any] = OrderedDict()
        self._embedding_lock = threading.Lock()
        self._is_initialized = False
        self._load_errors: list[str] = []
        self._vector_matrix: Any = None
        self._artifacts_verified = False
        self._verify_artifacts = verify_artifacts
        self._os_name = platform.system()

        self._initialize()

    def _rebuild_recipe_caches(self) -> None:
        exact: dict[str, dict] = {}
        tokens: list[tuple[dict, frozenset[str], str]] = []
        for recipe in self._recipes:
            canon = " ".join(recipe.get("canonical_nl", "").lower().split())
            if canon and canon not in exact:
                exact[canon] = recipe
            tokens.append((recipe, frozenset(_WORD_RE.findall(canon)), canon))
        self._canonical_exact = exact
        self._recipe_tokens = tokens
        for canon, recipe in exact.items():
            self._prototype_exact.setdefault(canon, recipe)

    def _initialize(self) -> None:
        if self.onnx_path.exists() and self._verify_artifacts:
            try:
                from intelligence.model_artifacts import validate_manifest
                validate_manifest(self.models_dir)
                self._artifacts_verified = True
            except Exception as exc:
                self._load_errors.append(f"Artifacts: {exc}")
                self._recipes = self._get_fallback_catalog()
                self._rebuild_recipe_caches()
                self._is_initialized = True
                return

        if self.catalog_path.exists():
            try:
                self._recipes = json.loads(self.catalog_path.read_text(encoding="utf-8"))
            except Exception as e:
                _log.warning("Could not load canonical recipes from %s: %s", self.catalog_path, e)

        if not self._recipes:
            self._recipes = self._get_fallback_catalog()

        if self.onnx_path.exists():
            try:
                import onnxruntime as ort
                opts = ort.SessionOptions()
                opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
                opts.intra_op_num_threads = min(4, os.cpu_count() or 1)
                opts.inter_op_num_threads = 1
                opts.enable_mem_pattern = True
                opts.enable_cpu_mem_arena = True
                self._session = ort.InferenceSession(
                    str(self.onnx_path),
                    sess_options=opts,
                    providers=["CPUExecutionProvider"],
                )
            except Exception as e:
                self._load_errors.append(f"ONNX: {e}")
                _log.warning("ONNX initialization failed: %s", e)

        if self.tokenizer_path.is_file():
            try:
                self._tokenizer = WordPieceTokenizer(self.tokenizer_path, max_length=_MAX_SEQ_LEN)
            except Exception as e:
                self._load_errors.append(f"Tokenizer: {e}")
                _log.warning("Tokenizer initialization failed: %s", e)

        if self.db_path.is_file():
            try:
                np = _np
                if np is None:
                    import numpy as np
                conn = sqlite3.connect(self.db_path.resolve().as_uri() + "?mode=ro", uri=True)
                cursor = conn.cursor()
                cols = {row[1] for row in cursor.execute("PRAGMA table_info(action_registry)").fetchall()}
                mac_col = "macos_cmd" if "macos_cmd" in cols else "default_cmd"
                cursor.execute(
                    f"SELECT action_id, category, canonical_nl, default_cmd, powershell_cmd, cmd_exe, {mac_col}, "
                    "vector_384, is_destructive, explanation FROM action_registry"
                )
                existing_idx = {r.get("action_id"): i for i, r in enumerate(self._recipes)}
                for row in cursor.fetchall():
                    meta = {
                        "action_id": row[0],
                        "category": row[1] or "SYSTEM",
                        "canonical_nl": row[2],
                        "default_cmd": row[3],
                        "powershell_cmd": row[4],
                        "cmd_exe": row[5],
                        "macos_cmd": row[6] or row[3],
                        "is_destructive": bool(row[8]),
                        "explanation": row[9],
                    }
                    vec = np.frombuffer(row[7], dtype=np.float32)
                    if vec.shape != (_EMBEDDING_DIM,) or not np.isfinite(vec).all() or not np.isclose(np.linalg.norm(vec), 1.0, atol=1e-3):
                        raise ValueError(f"Invalid vector for {meta['action_id']}")
                    self._cached_vectors.append((meta, vec))
                    pos = existing_idx.get(meta["action_id"])
                    if pos is not None:
                        self._recipes[pos] = meta
                    else:
                        existing_idx[meta["action_id"]] = len(self._recipes)
                        self._recipes.append(meta)

                if self._cached_vectors:
                    self._vector_matrix = np.ascontiguousarray(
                        np.stack([vec for _, vec in self._cached_vectors]), dtype=np.float32
                    )

                proto_entries: list[dict] = []
                proto_vecs: list[Any] = []
                proto_exact: dict[str, dict] = {}
                has_proto = cursor.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='action_prototypes'"
                ).fetchone()
                if has_proto:
                    cursor.execute("SELECT action_id, phrase, vector_384 FROM action_prototypes")
                    for aid, phrase, blob in cursor.fetchall():
                        pos = existing_idx.get(aid)
                        if pos is None:
                            continue
                        rec = self._recipes[pos]
                        p_vec = np.frombuffer(blob, dtype=np.float32)
                        if p_vec.shape != (_EMBEDDING_DIM,) or not np.isfinite(p_vec).all():
                            continue
                        proto_entries.append(rec)
                        proto_vecs.append(p_vec)
                        if phrase:
                            p_folded = " ".join(str(phrase).lower().split())
                            proto_exact.setdefault(p_folded, rec)
                if proto_vecs:
                    self._prototype_entries = proto_entries
                    self._prototype_matrix = np.ascontiguousarray(np.stack(proto_vecs), dtype=np.float32)
                    self._prototype_exact = proto_exact
                elif self._cached_vectors:
                    self._prototype_entries = [rec for rec, _ in self._cached_vectors]
                    self._prototype_matrix = self._vector_matrix
            except Exception as e:
                self._cached_vectors.clear()
                self._vector_matrix = None
                self._prototype_entries.clear()
                self._prototype_matrix = None
                self._load_errors.append(f"Index: {e}")
                _log.warning("Vector index rejected: %s", e)
            finally:
                if "conn" in locals():
                    conn.close()

        self._rebuild_recipe_caches()

        if self._session is not None and self._tokenizer is not None and self._cached_vectors:
            try:
                inputs = {item.name: item.type for item in self._session.get_inputs()}
                expected_inputs = {
                    "input_ids": "tensor(int64)",
                    "attention_mask": "tensor(int64)",
                    "token_type_ids": "tensor(int64)",
                }
                if inputs != expected_inputs:
                    raise ValueError(f"Unsupported ONNX input contract: {inputs}")
                recipe, expected = self._cached_vectors[0]
                probe = self._compute_embedding(
                    self._normalize_query_for_embedding(recipe["canonical_nl"]),
                    use_cache=False,
                )
                if probe is None or float(probe @ expected) < 0.99:
                    raise ValueError("Encoder/index readiness probe failed")
            except Exception as exc:
                self._load_errors.append(f"Readiness: {exc}")
                self._session = None
        self._is_initialized = True

    def _template_column(self, dialect: str) -> str:
        if dialect in {"powershell", "pwsh"}:
            return "powershell_cmd"
        if dialect == "cmd":
            return "cmd_exe"
        if dialect == "zsh" or (self._os_name == "Darwin" and dialect in {"zsh", "bash", "sh"}):
            return "macos_cmd"
        return "default_cmd"

    def _template_for(self, recipe: dict, column: str) -> str:
        return str(recipe.get(column) or recipe.get("default_cmd") or "")

    # ══════════════════════════════════════════════════════════════════════════
    # PRIMARY TRANSLATION & RAG RETRIEVAL API
    # ══════════════════════════════════════════════════════════════════════════

    def translate(self, user_input: str, *, shell: str | None = None) -> NativeMatch | None:
        user_input_clean = normalize_request(user_input)
        if not user_input_clean or clarification_reason(user_input_clean):
            return None
        if len(user_input_clean) > 1000:
            return None

        slots = self._extract_slots(user_input_clean)
        match = self._match_single_action(user_input_clean, slots, shell=shell)
        if match:
            return match

        parts = _CONJ_SPLIT_RE.split(user_input_clean)
        if len(parts) > 1 and all(len(p.strip().split()) >= 2 for p in parts):
            sub_matches: list[NativeMatch] = []
            for p in parts:
                p_clean = p.strip()
                if not p_clean or clarification_reason(p_clean):
                    return None
                sub_slots = self._extract_slots(p_clean)
                sub_m = self._match_single_action(p_clean, sub_slots, shell=shell)
                if not sub_m or sub_m.confidence < 0.85:
                    return None
                sub_matches.append(sub_m)

            if len(sub_matches) > 1:
                dialect = shell_name(shell, self._os_name)
                try:
                    chained_cmd = chain_commands([m.command for m in sub_matches], dialect)
                except ValueError:
                    return None
                avg_conf = sum(m.confidence for m in sub_matches) / len(sub_matches)
                any_destructive = any(m.is_destructive for m in sub_matches)
                combined_expl = " -> ".join(m.explanation for m in sub_matches)
                combined_ids = "+".join(m.action_id for m in sub_matches)
                merged_slots: dict[str, str] = {}
                for m in sub_matches:
                    merged_slots.update(m.slots)
                return NativeMatch(
                    action_id=combined_ids,
                    category=sub_matches[0].category,
                    canonical_nl=user_input_clean,
                    command=chained_cmd,
                    confidence=avg_conf,
                    is_destructive=any_destructive,
                    explanation=combined_expl,
                    slots=merged_slots,
                )
        return None

    def retrieve_top_k(self, query: str, *, k: int = 3, shell: str | None = None) -> list[tuple[str, str]]:
        """Retrieve top-k (canonical_nl, command) pairs in ~6 ms for Tier-2 RAG prompting."""
        dialect = shell_name(shell, self._os_name)
        column = self._template_column(dialect)
        matrix = self._prototype_matrix if self._prototype_matrix is not None else self._vector_matrix
        entries = self._prototype_entries if self._prototype_entries else [r for r, _ in self._cached_vectors]
        def _is_clean_rag_cmd(cmd_text: str) -> bool:
            return bool(cmd_text) and len(cmd_text) <= 190 and not re.search(r"\{[a-z][a-z0-9_]*\}", cmd_text)

        if self._session is None or self._tokenizer is None or matrix is None or not entries:
            # Lexical fallback so RAG still provides relevant hints when ONNX is unloaded
            query_folded = " ".join(query.lower().split())
            q_tokens = frozenset(_WORD_RE.findall(query_folded))
            scored: list[tuple[float, dict]] = []
            for rec, c_tokens, c_folded in self._recipe_tokens:
                sc = self._compute_keyword_score_fast(query_folded, q_tokens, rec, c_tokens, c_folded)
                if sc > 0.0:
                    scored.append((sc, rec))
            scored.sort(key=lambda item: item[0], reverse=True)
            lex_results: list[tuple[str, str]] = []
            fallback_lex: list[tuple[str, str]] = []
            for _, rec in scored:
                tpl = self._template_for(rec, column)
                if not tpl:
                    continue
                pair = (rec.get("canonical_nl", ""), tpl)
                if _is_clean_rag_cmd(tpl):
                    lex_results.append(pair)
                    if len(lex_results) >= k:
                        break
                elif len(fallback_lex) < k:
                    fallback_lex.append(pair)
            return (lex_results + fallback_lex)[:k]
        emb = self._compute_embedding(self._normalize_query_for_embedding(query))
        if emb is None:
            return []
        np = _np or __import__("numpy")
        scores = matrix @ emb
        order = np.argsort(-scores)
        seen_ids: set[str] = set()
        results: list[tuple[str, str]] = []
        fallback_results: list[tuple[str, str]] = []
        for idx in order:
            rec = entries[int(idx)]
            aid = rec.get("action_id", "")
            if aid in seen_ids:
                continue
            tpl = self._template_for(rec, column)
            if not tpl:
                continue
            seen_ids.add(aid)
            pair = (rec.get("canonical_nl", ""), tpl)
            if _is_clean_rag_cmd(tpl):
                results.append(pair)
                if len(results) >= k:
                    break
            elif len(fallback_results) < k:
                fallback_results.append(pair)
        return (results + fallback_results)[:k]

    def _normalize_query_for_embedding(self, text: str) -> str:
        text = re.sub(r"https?://\S+", "{url}", text, flags=re.IGNORECASE)
        text = re.sub(r"\b\d{1,3}(?:\.\d{1,3}){3}/\d{1,2}\b", "{subnet}", text)
        text = re.sub(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", "{target}", text)
        text = re.sub(r"(?:port\s+|:)(\d{1,5})\b", "port {port}", text, flags=re.IGNORECASE)
        text = re.sub(r"\b(?:container|pod|deployment|namespace)\s+([a-zA-Z0-9_\-\.]+)\b", lambda m: f"{m.group(0).split()[0]} {{{m.group(0).split()[0] if m.group(0).split()[0] != 'namespace' else 'ns'}}}", text, flags=re.I)
        text = re.sub(r"\bservice\s+(?!\{)([a-zA-Z0-9][a-zA-Z0-9_\-\.@]*)\b", "service {svc}", text, flags=re.I)
        text = re.sub(r"\bbranch\s+(?!\{)(?:(?:called|named)\s+)?([a-zA-Z0-9_\-\./]+)\b", "branch {branch}", text, flags=re.I)

        def _replace_file_token(m: re.Match[str]) -> str:
            tok = m.group(0)
            if tok.lower().endswith(_NON_DOMAIN_EXTS):
                return "{file}"
            return tok

        return re.sub(r"(?<![{/\w])\"?[A-Za-z0-9_\-]+(?:\.[A-Za-z0-9]{1,8})+\"?(?![}/\w])", _replace_file_token, text)

    def _match_single_action(self, query: str, slots: dict[str, str], *, shell: str | None = None) -> NativeMatch | None:
        dialect = shell_name(shell, self._os_name)
        column = self._template_column(dialect)
        query_folded = " ".join(query.lower().split())
        norm_folded = " ".join(self._normalize_query_for_embedding(query).lower().split())

        exact_recipe = (
            self._canonical_exact.get(query_folded)
            or self._prototype_exact.get(query_folded)
            or self._canonical_exact.get(norm_folded)
            or self._prototype_exact.get(norm_folded)
        )
        if exact_recipe is not None:
            score, recipe, runner, exact = 1.0, exact_recipe, 0.0, True
        else:
            score = 0.0
            recipe = None
            runner = 0.0
            exact = False
            normalized = self._normalize_query_for_embedding(query)
            matrix = self._prototype_matrix if self._prototype_matrix is not None else self._vector_matrix
            entries = self._prototype_entries if self._prototype_entries else [r for r, _ in self._cached_vectors]
            if self._session is not None and self._tokenizer is not None and matrix is not None and entries:
                emb = self._compute_embedding(normalized)
                if emb is None:
                    _, overflow = self._tokenizer.encode_ids(query)
                    if overflow:
                        return None
                if emb is not None:
                    np = _np or __import__("numpy")
                    scores = matrix @ emb
                    order = np.argsort(-scores)
                    top_idx = int(order[0])
                    score = float(scores[top_idx])
                    recipe = entries[top_idx]
                    signature = self._template_for(recipe, column)
                    for idx in order[1:]:
                        other = entries[int(idx)]
                        if self._template_for(other, column) != signature:
                            runner = float(scores[int(idx)])
                            break
            elif self._tokenizer is not None:
                _, overflow = self._tokenizer.encode_ids(query)
                if overflow:
                    return None

            if recipe is None or score < 0.72:
                q_tokens = frozenset(_WORD_RE.findall(query_folded))
                ranked = sorted(
                    ((self._compute_keyword_score_fast(query_folded, q_tokens, r, c_tokens, canon), r)
                     for r, c_tokens, canon in self._recipe_tokens),
                    key=lambda item: item[0],
                    reverse=True,
                )
                if not ranked or ranked[0][0] < 0.88:
                    return None
                score, recipe = ranked[0]
                signature = self._template_for(recipe, column)
                runner = next((value for value, other in ranked[1:] if self._template_for(other, column) != signature), 0.0)

            if recipe is None:
                return None
            exact = query_folded == " ".join(recipe.get("canonical_nl", "").lower().split())

        if recipe is None:
            return None
        # BGE-Small trained with hard-negative MNRL produces healthy margins (~0.10-0.25)
        # while still accepting exact/high-confidence hits safely.
        min_margin = 0.04 if not recipe.get("is_destructive") else 0.08
        if score < 0.72 or (not exact and score - runner < min_margin):
            return None
        if recipe.get("is_destructive") and not destructive_intent(query):
            return None
        action = recipe.get("action_id", "")
        if "discard" in action and not _DISCARD_RE.search(query):
            return None

        query_numbers = constraint_numbers(query)
        canonical_numbers = constraint_numbers(recipe.get("canonical_nl", ""))
        slot_numbers = {v for v in slots.values() if v.isdecimal()}
        if query_numbers - slot_numbers - canonical_numbers:
            return None
        if "dangling" in query_folded and "only" in query_folded and "-a" in recipe.get("default_cmd", ""):
            return None

        template = self._template_for(recipe, column)
        if not template or request_constraint_reason(query, recipe.get("canonical_nl", ""), template, slots):
            return None
        try:
            command = self._inject_slots(template, slots, shell=dialect)
        except ValueError as exc:
            _log.debug("Action %s needs clarification: %s", action, exc)
            return None

        return NativeMatch(
            action_id=action,
            category=recipe.get("category", "SYSTEM"),
            canonical_nl=recipe.get("canonical_nl", ""),
            command=command,
            confidence=max(0.0, min(1.0, score)),
            is_destructive=bool(recipe.get("is_destructive", False)) or destructive_command(command),
            explanation=recipe.get("explanation", ""),
            slots=slots,
        )

    def _compute_embedding(self, text: str, *, use_cache: bool = True) -> Any:
        if self._session is None or self._tokenizer is None:
            return None
        if use_cache:
            with self._embedding_lock:
                cached = self._embedding_cache.get(text)
                if cached is not None:
                    self._embedding_cache.move_to_end(text)
                    return cached
        try:
            np = _np or __import__("numpy")
            input_ids, attention_mask, token_type_ids = self._tokenize(text)
            ort_inputs = {
                "input_ids": input_ids,
                "attention_mask": attention_mask,
                "token_type_ids": token_type_ids,
            }
            out_name = self._session.get_outputs()[0].name
            outputs = self._session.run([out_name], ort_inputs)
            vec = outputs[0][0]
            norm = np.linalg.norm(vec)
            if vec.shape != (_EMBEDDING_DIM,) or not np.isfinite(vec).all() or norm <= 1e-9:
                raise ValueError("Invalid model output")
            normalized_vec = vec / norm
            if use_cache:
                with self._embedding_lock:
                    self._embedding_cache[text] = normalized_vec
                    self._embedding_cache.move_to_end(text)
                    while len(self._embedding_cache) > _EMBEDDING_CACHE_MAXSIZE:
                        self._embedding_cache.popitem(last=False)
            return normalized_vec
        except Exception as e:
            _log.debug("ONNX inference note: %s", e)
            return None

    def _tokenize(self, text: str) -> tuple[Any, Any, Any]:
        np = _np or __import__("numpy")
        if self._tokenizer is None:
            raise RuntimeError("Native tokenizer unavailable")
        ids, overflow = self._tokenizer.encode_ids(text)
        if not ids or overflow:
            raise ValueError("Input is empty or exceeds the model context window")
        arr = np.array([ids], dtype=np.int64)
        mask = np.ones_like(arr, dtype=np.int64)
        tt = np.zeros_like(arr, dtype=np.int64)
        return arr, mask, tt

    def _compute_keyword_score_fast(
        self,
        query_folded: str,
        q_tokens: frozenset[str],
        recipe: dict,
        c_tokens: frozenset[str],
        canon_folded: str,
    ) -> float:
        if query_folded == canon_folded:
            return 1.0
        if not q_tokens or not c_tokens:
            return 0.0
        overlap = q_tokens & c_tokens
        domain_boost = 0.0
        category = recipe.get("category", "")
        if category == "DOCKER" and ({"docker", "container", "containers", "image", "images", "compose"} & q_tokens):
            domain_boost = 0.2
        elif category == "GIT" and ({"git", "gh", "github", "branch", "commit", "stash", "reflog", "pr", "issue", "repo"} & q_tokens):
            domain_boost = 0.2
        elif category == "PROCESS" and ({"port", "process", "processes", "kill", "cpu", "memory"} & q_tokens):
            domain_boost = 0.2
        elif category == "FILESYSTEM" and ({"file", "files", "folder", "directory", "tar", "zip", "archive"} & q_tokens):
            domain_boost = 0.2
        elif category == "K8S" and ({"kubernetes", "k8s", "kubectl", "pod", "pods", "deployment", "namespace"} & q_tokens):
            domain_boost = 0.2
        elif category == "NETWORK" and ({"dns", "ip", "port", "host", "network", "http", "arp", "ping", "wifi"} & q_tokens):
            domain_boost = 0.2
        elif category in ("SYSTEM", "SYSADMIN_CORE") and ({"disk", "ram", "memory", "uptime", "service", "battery", "gpu", "socket", "sockets"} & q_tokens):
            domain_boost = 0.2
        elif category == "POLYGLOT_DEV" and ({"compile", "build", "python", "pytest", "ruff", "venv", "rust", "cargo", "golang", "java", "npm", "pip", "winget"} & q_tokens):
            domain_boost = 0.2
        return min(1.0, (2 * len(overlap) / (len(c_tokens) + len(q_tokens))) * 0.8 + domain_boost)

    def _compute_keyword_score(self, query: str, recipe: dict) -> float:
        query_folded = " ".join(query.lower().split())
        canon_folded = " ".join(recipe.get("canonical_nl", "").lower().split())
        return self._compute_keyword_score_fast(
            query_folded,
            frozenset(_WORD_RE.findall(query_folded)),
            recipe,
            frozenset(_WORD_RE.findall(canon_folded)),
            canon_folded,
        )

    def _extract_slots(self, text: str) -> dict[str, str]:
        slots: dict[str, str] = {}

        url_match = _URL_RE.search(text)
        if url_match:
            slots["url"] = url_match.group(1).rstrip(".,;)")

        subnet_match = _SUBNET_RE.search(text)
        if subnet_match:
            slots["subnet"] = subnet_match.group(1)
            slots["target"] = subnet_match.group(1)

        ip_match = _IP_RE.search(text)
        if ip_match and "target" not in slots:
            slots["target"] = ip_match.group(1)
            slots["host"] = ip_match.group(1)
            slots["ip"] = ip_match.group(1)
            if "url" not in slots:
                slots["url"] = f"http://{ip_match.group(1)}"

        dom_match = _DOMAIN_RE.search(text)
        if dom_match:
            candidate = dom_match.group(1)
            if not _NUMERIC_PREFIX_RE.match(candidate) and not candidate.lower().endswith(_NON_DOMAIN_EXTS):
                slots.setdefault("domain", candidate)
                slots.setdefault("target", candidate)
                slots.setdefault("host", candidate)
                slots.setdefault("url", f"http://{candidate}")

        port_match = _PORT_RE.search(text)
        if port_match:
            before = text[:port_match.start()]
            # Do not treat HH:MM timestamps (e.g. "at 12:30") as TCP ports
            if not re.search(r"(?:^|\s)\d{1,2}$", before):
                slots["port"] = port_match.group(1)
                slots["lport"] = port_match.group(1)
                slots["sport"] = port_match.group(1)

        branch_match = _BRANCH_RE.search(text)
        if branch_match:
            branch_val = branch_match.group(1)
            if branch_val.lower() not in _SLOT_STOPWORDS:
                slots["branch"] = branch_val

        ext_match = _EXT_RE.search(text)
        if ext_match:
            ext_val = ext_match.group(1).lower()
            if ext_val not in _SLOT_STOPWORDS and ext_val not in {
                "large", "big", "huge", "giant", "old", "recent", "modified", "new", "changed", "empty", "hidden",
            }:
                slots["ext"] = _LANG_EXT_MAP.get(ext_val, ext_val)

        dir_match = _DIR_RE.search(text)
        if dir_match:
            dir_val = next(v for v in dir_match.groups() if v is not None)
            if dir_match.group(3) is None or dir_val.lower() not in _SLOT_STOPWORDS:
                slots["dir"] = dir_val
        out_match = _OUT_RE.search(text)
        if out_match:
            out_val = _ARCHIVE_EXT_RE.sub("", next(v for v in out_match.groups() if v is not None))
            if out_match.group(3) is None or out_val.lower() not in _SLOT_STOPWORDS:
                slots["out"] = out_val
        file_match = _FILE_RE.search(text)
        if file_match:
            file_val = next(v for v in file_match.groups() if v is not None)
            if file_match.group(3) is None or file_val.lower() not in _SLOT_STOPWORDS:
                slots["file"] = file_val
        if "file" not in slots:
            # Capture multi-word filenames containing spaces (e.g. "count lines in my file.txt" -> "my file.txt")
            multi_m = re.search(
                r"\b(?:in|of|read|open|view|show|display|delete|remove|cat|type|head|tail|count\s+lines?\s+in)\s+"
                r"(?:the\s+)?(?:file\s+)?([A-Za-z0-9_.\- ]+\.[A-Za-z0-9]{1,8})(?=$|[\s,;:?])",
                text,
                re.I,
            )
            if multi_m:
                cand = multi_m.group(1).strip()
                # Drop leading filler words like "my " only when the token isn't itself a multi-word path phrase
                # Wait: preserve "my file.txt" cleanly while trimming preposition residue like "the report.pdf" -> "report.pdf"
                cand = re.sub(r"^(?:the|this|a|an)\s+", "", cand, flags=re.I).strip()
                if cand.lower().endswith(_NON_DOMAIN_EXTS):
                    slots["file"] = cand
        if "file" not in slots:
            for raw_tok in text.split():
                tok = raw_tok.strip("\"'()[]{},;:")
                if not tok or tok.lower().startswith(("http://", "https://")):
                    continue
                if tok.lower().endswith(_NON_DOMAIN_EXTS):
                    slots["file"] = tok
                    break

        cont_match = _CONTAINER_RE.search(text)
        if cont_match and cont_match.group(1).lower() not in _SLOT_STOPWORDS:
            slots["container"] = cont_match.group(1)

        host_match = _HOST_RE.search(text)
        if host_match:
            host_val = host_match.group(1)
            if host_val.lower() not in _SLOT_STOPWORDS:
                slots.setdefault("host", host_val)

        user_match = _USER_RE.search(text)
        if user_match:
            trigger = user_match.group(1).lower()
            user_val = user_match.group(2)
            user_lower = user_val.lower()
            if user_lower not in _SLOT_STOPWORDS and not (trigger == "as" and user_lower in _AS_NON_USER_WORDS):
                slots["user"] = user_val

        ns_match = _NS_RE.search(text)
        if ns_match and ns_match.group(1).lower() not in _SLOT_STOPWORDS:
            slots["ns"] = ns_match.group(1)

        deploy_match = _DEPLOY_RE.search(text)
        if deploy_match and deploy_match.group(1).lower() not in _SLOT_STOPWORDS:
            slots["deploy"] = deploy_match.group(1)

        pod_match = _POD_RE.search(text)
        if pod_match and pod_match.group(1).lower() not in _SLOT_STOPWORDS:
            slots["pod"] = pod_match.group(1)

        svc_match = _SERVICE_RE.search(text)
        if svc_match and svc_match.group(1).lower() not in _SLOT_STOPWORDS:
            slots["service"] = svc_match.group(1)
            slots["svc"] = svc_match.group(1)

        msg_match = _MSG_RE.search(text)
        if msg_match:
            msg_val = next(v for v in msg_match.groups() if v is not None)
            if msg_match.group(3) is None or msg_val.lower() not in _SLOT_STOPWORDS:
                slots["msg"] = msg_val

        count_match = _COUNT_RE.search(text)
        if count_match:
            slots["count"] = count_match.group(1)

        hash_match = _HASH_RE.search(text)
        if hash_match:
            slots["hash"] = hash_match.group(1)

        name_match = _NAME_RE.search(text)
        if name_match and "name" not in slots:
            name_val = next(v for v in name_match.groups() if v is not None)
            if name_match.group(3) is None or name_val.lower() not in _SLOT_STOPWORDS:
                slots["name"] = name_val

        pass_match = _PASSWORD_RE.search(text)
        if pass_match:
            pass_val = next(v for v in pass_match.groups() if v is not None)
            if pass_match.group(3) is None or pass_val.lower() not in _SLOT_STOPWORDS:
                slots["password"] = pass_val

        repo_match = _REPO_RE.search(text)
        if repo_match:
            repo_val = repo_match.group(1)
            if not repo_val.lower().endswith(_NON_DOMAIN_EXTS):
                slots["repo"] = repo_val

        size_match = _SIZE_RE.search(text)
        if size_match:
            num, unit = size_match.group(1), size_match.group(2).upper()
            ps_unit = unit if unit.endswith("B") else f"{unit}B"
            slots["size"] = f"{num}{ps_unit}" if self._os_name == "Windows" else f"{num}{ps_unit[0]}"

        pkg_match = _PKG_RE.search(text)
        if pkg_match:
            pkg_val = next(v for v in pkg_match.groups() if v is not None)
            if pkg_val.lower() not in _SLOT_STOPWORDS:
                slots["pkg"] = pkg_val

        pat_match = _PATTERN_RE.search(text)
        if pat_match:
            pat_val = next(v for v in pat_match.groups() if v is not None)
            if pat_match.group(3) is None or pat_val.lower() not in _SLOT_STOPWORDS:
                slots["pattern"] = pat_val

        return slots

    def _inject_slots(self, template: str, slots: dict[str, str], *, shell: str | None = None) -> str:
        return render_slots(template, slots, windows=self._os_name == "Windows", shell=shell)

    def embed_text(self, text: str) -> Any | None:
        """Return normalized 384-d float32 BGE-Small embedding or None if unavailable."""
        return self._compute_embedding(self._normalize_query_for_embedding(text))

    def _get_fallback_catalog(self) -> list[dict]:
        from importlib.resources import files
        try:
            return json.loads(files("scripts.train").joinpath("action_catalog.json").read_text(encoding="utf-8"))
        except (OSError, ValueError, ModuleNotFoundError):
            return []

    def get_status(self) -> dict[str, Any]:
        return {
            "is_initialized": self._is_initialized,
            "artifacts_verified": self._artifacts_verified,
            "ready": self._session is not None and self._tokenizer is not None and bool(self._cached_vectors),
            "backend": "onnx" if self._session is not None and self._tokenizer is not None and self._cached_vectors else "keyword_only",
            "load_errors": list(self._load_errors),
            "onnx_available": self._session is not None,
            "onnx_model_path": str(self.onnx_path) if self.onnx_path.exists() else "",
            "canonical_actions_count": len(self._recipes),
            "cached_vectors_count": len(self._cached_vectors),
            "tokenizer_available": self._tokenizer is not None,
            "models_dir": str(self.models_dir),
            "os_name": self._os_name,
        }


@lru_cache(maxsize=2)
def get_native_engine(models_dir: str | None = None) -> NativeEngine:
    return NativeEngine(models_dir=models_dir)


def reload_native_engine(models_dir: str | None = None) -> NativeEngine:
    """Clear cached NativeEngine instance and reload models from disk."""
    get_native_engine.cache_clear()
    return get_native_engine(models_dir=models_dir)
