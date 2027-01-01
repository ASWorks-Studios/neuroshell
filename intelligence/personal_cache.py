# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Personal SQLite semantic cache for verified successful NL translations."""
from __future__ import annotations

import os
import re
import sqlite3
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from intelligence.action_contract import (
    clarification_reason,
    constraint_numbers,
    destructive_command,
)
from intelligence.request_language import normalize_request

try:
    import numpy as _np
except ImportError:
    _np = None  # type: ignore[assignment]

_EXT_OR_FILE_RE = re.compile(
    r"(?:\b([a-zA-Z0-9_\-]+\.[a-zA-Z0-9]{1,6})\b|\*\.([a-zA-Z0-9]{2,5})\b|"
    r"\b(pdf|png|jpg|jpeg|webp|mp3|mp4|csv|json|xml|yaml|zip)s?\s+(?:files?|images?|videos?|archives?|audio)\b)",
    re.I,
)
_QUOTED_LITERAL_RE = re.compile(r"""'([^']+)'|"([^"]+)"|`([^`]+)`""")
_URL_RE = re.compile(r"https?://\S+", re.I)
_REPO_SLUG_RE = re.compile(r"\b[A-Za-z0-9][A-Za-z0-9_-]*/[A-Za-z0-9_.-]+\b")
_STOPWORDS = frozenset({
    "a", "an", "the", "my", "me", "to", "for", "of", "in", "on", "at", "by", "from", "with", "into",
    "onto", "and", "or", "is", "are", "all", "this", "that", "it", "please", "can", "you", "show",
    "list", "view", "display", "get", "find", "check", "run", "start", "stop", "restart", "reload",
    "inspect", "status", "logs", "log", "service", "services", "docker", "container", "containers",
    "pod", "pods", "kubectl", "branch", "branches", "git", "rebase", "checkout", "switch", "merge",
    "fetch", "curl", "open", "read", "delete", "remove", "copy", "move", "rename", "create", "make",
    "file", "files", "folder", "dir", "directory", "port", "ports", "process", "processes", "package",
    "install", "uninstall", "update", "upgrade", "top", "largest", "biggest", "recent", "last", "new",
    "current", "here", "local", "remote", "repo", "repos", "repository", "github", "org", "orgs",
})


def _constraint_tokens(query: str) -> frozenset[str]:
    """Extract strict target/entity identity tokens so semantic hits never cross-poison."""
    tokens: set[str] = set()
    for m in _URL_RE.finditer(query):
        tokens.add("url:" + m.group(0).rstrip(".,;:)").lower())
    for m in _REPO_SLUG_RE.finditer(query):
        tokens.add("repo:" + m.group(0).lower())
    for m in _QUOTED_LITERAL_RE.finditer(query):
        lit = next((g for g in m.groups() if g), "")
        if lit:
            tokens.add("lit:" + lit.lower())
    for m in _EXT_OR_FILE_RE.finditer(query):
        tok = next((g for g in m.groups() if g), "")
        if tok:
            tokens.add("file:" + tok.lower())
    # Distinct non-stopword identifier tokens (catches service names, containers, pods,
    # branches, packages, hostnames — e.g. nginx vs postgres, auth-api vs billing-db).
    stripped = _URL_RE.sub(" ", query.lower())
    for word in re.findall(r"[a-z0-9][a-z0-9_.\-:/]{1,48}", stripped):
        if word in _STOPWORDS or word.isdigit():
            continue
        tokens.add("id:" + word)
    return frozenset(tokens)


def default_cache_db_path() -> Path:
    data_dir = Path(os.environ.get("NEUROSHELL_DATA_DIR", str(Path.home() / ".neuroshell"))).expanduser()
    return data_dir / "history.db"


_UNSAFE_CACHE_WRITE_RE = re.compile(
    r">>\s*~?(?:/|\$HOME|%USERPROFILE%).*(?:\.bashrc|\.zshrc|\.profile|profile\.ps1)"
    r"|\b(?:taskkill|format-volume|clear-disk|remove-partition|clear-recyclebin|diskpart|reg\s+delete)\b"
    r"|\bgit\s+push\s+(?:-f|--force|\S+\s+\+)",
    re.I,
)


class PersonalSemanticCache:
    """Thread-safe persistent-WAL exact + 384-d cosine cache with strict entity guards."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        self.db_path = Path(db_path) if db_path else default_cache_db_path()
        self._lock = threading.Lock()
        self._conn: sqlite3.Connection | None = None
        self._mem_cache: dict[str, list[tuple[int, str, str, Any, frozenset[str], set[str]]]] = {}
        self._mem_dirty = True

    def _connect(self) -> sqlite3.Connection:
        if self._conn is not None:
            return self._conn
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), timeout=5.0, check_same_thread=False)
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
        except sqlite3.Error:
            pass
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS learned_translations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nl_norm TEXT NOT NULL,
                shell TEXT NOT NULL,
                command TEXT NOT NULL,
                vector_384 BLOB,
                hit_count INTEGER DEFAULT 1,
                last_used REAL NOT NULL,
                UNIQUE(nl_norm, shell)
            )
            """
        )
        conn.commit()
        self._conn = conn
        return conn

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                try:
                    self._conn.close()
                except Exception:
                    pass
                self._conn = None

    def record(
        self,
        nl_query: str,
        shell: str,
        command: str,
        *,
        embed_fn: Callable[[str], Any] | None = None,
        allow_destructive: bool = False,
    ) -> bool:
        nl_norm = normalize_request(nl_query or "").strip()
        cmd = (command or "").strip()
        target_shell = (shell or "").strip().lower()
        if not nl_norm or not cmd or not target_shell:
            return False
        if clarification_reason(nl_norm):
            return False
        if any(ord(c) < 32 and c != "\t" for c in cmd) or len(cmd) > 600:
            return False
        if not allow_destructive and (destructive_command(cmd) or _UNSAFE_CACHE_WRITE_RE.search(cmd)):
            return False

        vec_blob: bytes | None = None
        if embed_fn is not None and _np is not None:
            try:
                vec = embed_fn(nl_norm)
                if vec is not None:
                    arr = _np.asarray(vec, dtype=_np.float32).reshape(-1)
                    if arr.shape == (384,) and _np.isfinite(arr).all():
                        vec_blob = arr.tobytes()
            except Exception:
                vec_blob = None

        now = time.time()
        with self._lock:
            conn = self._connect()
            conn.execute(
                """
                INSERT INTO learned_translations (nl_norm, shell, command, vector_384, hit_count, last_used)
                VALUES (?, ?, ?, ?, 1, ?)
                ON CONFLICT(nl_norm, shell) DO UPDATE SET
                    command = excluded.command,
                    vector_384 = COALESCE(excluded.vector_384, learned_translations.vector_384),
                    hit_count = learned_translations.hit_count + 1,
                    last_used = excluded.last_used
                """,
                (nl_norm.casefold(), target_shell, cmd, vec_blob, now),
            )
            conn.commit()
            self._mem_dirty = True
            return True

    def lookup(
        self,
        nl_query: str,
        shell: str,
        *,
        embed_fn: Callable[[str], Any] | None = None,
        min_similarity: float = 0.92,
    ) -> tuple[str, float, str] | None:
        nl_norm = normalize_request(nl_query or "").strip()
        target_shell = (shell or "").strip().lower()
        if not nl_norm or not target_shell or clarification_reason(nl_norm):
            return None

        folded = nl_norm.casefold()
        with self._lock:
            if not self.db_path.is_file():
                return None
            conn = self._connect()
            exact_row = conn.execute(
                "SELECT id, command FROM learned_translations WHERE nl_norm = ? AND shell = ? LIMIT 1",
                (folded, target_shell),
            ).fetchone()
            if exact_row is not None:
                conn.execute(
                    "UPDATE learned_translations SET hit_count = hit_count + 1, last_used = ? WHERE id = ?",
                    (time.time(), exact_row[0]),
                )
                conn.commit()
                return str(exact_row[1]), 0.94, "exact_learned"

            if embed_fn is None or _np is None:
                return None
            q_vec = embed_fn(nl_norm)
            if q_vec is None:
                return None
            q_arr = _np.asarray(q_vec, dtype=_np.float32).reshape(-1)
            if q_arr.shape != (384,) or not _np.isfinite(q_arr).all():
                return None

            q_nums = constraint_numbers(nl_norm)
            q_toks = _constraint_tokens(nl_norm)
            if self._mem_dirty or target_shell not in self._mem_cache:
                rows = conn.execute(
                    "SELECT id, nl_norm, command, vector_384 FROM learned_translations "
                    "WHERE shell = ? AND vector_384 IS NOT NULL",
                    (target_shell,),
                ).fetchall()
                parsed = []
                for row_id, row_nl, row_cmd, blob in rows:
                    r_arr = _np.frombuffer(blob, dtype=_np.float32)
                    if r_arr.shape != (384,) or not _np.isfinite(r_arr).all():
                        continue
                    parsed.append((
                        int(row_id),
                        str(row_nl),
                        str(row_cmd),
                        r_arr.copy(),
                        _constraint_tokens(row_nl),
                        constraint_numbers(row_nl),
                    ))
                self._mem_cache[target_shell] = parsed
                self._mem_dirty = False

            best: tuple[float, int, str] | None = None
            for row_id, _row_nl, row_cmd, r_arr, r_toks, r_nums in self._mem_cache.get(target_shell, []):
                if r_nums != q_nums or r_toks != q_toks:
                    continue
                sim = float(_np.dot(q_arr, r_arr))
                if sim >= min_similarity and (best is None or sim > best[0]):
                    best = (sim, row_id, row_cmd)
            if best is None:
                return None
            conn.execute(
                "UPDATE learned_translations SET hit_count = hit_count + 1, last_used = ? WHERE id = ?",
                (time.time(), best[1]),
            )
            conn.commit()
            return best[2], float(min(0.93, best[0])), "semantic_learned"
