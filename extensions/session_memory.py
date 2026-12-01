# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""
NeuroShell Session Memory + Command History Timeline
Tier 2: Persistent learning across sessions with similarity search.
"""

import hashlib
import json
import logging
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

logger = logging.getLogger("neuroshell.memory")


@dataclass
class MemoryEntry:
    """Single command memory record."""
    input_text: str
    command: str
    success: bool
    timestamp: float
    duration_ms: float = 0
    context: str = ""  # cwd, git branch, project type
    frequency: int = 1
    tags: list[str] = field(default_factory=list)

    @property
    def entry_hash(self) -> str:
        # SHA-256 (truncated) — used as a dedup key; avoids weak-hash flags
        return hashlib.sha256(f"{self.input_text}:{self.command}".encode()).hexdigest()[:12]


import os
import tempfile
import threading


class SessionMemory:
    """
    Production-grade session memory with cross-session persistence.

    Features:
    - SQLite-free (JSON file) for zero-dependency portability
    - Frequency-based suggestion ranking
    - Context-aware recall (cwd, project type)
    - Automatic deduplication
    - Configurable max history size
    """

    MAX_ENTRIES = 5000
    SIMILARITY_THRESHOLD = 0.6

    def __init__(self, memory_dir: Path | None = None):
        self.memory_dir = memory_dir or Path.home() / ".neuroshell" / "memory"
        self.memory_dir.mkdir(parents=True, exist_ok=True)
        self._db_path = self.memory_dir / "session_memory.json"
        self._entries: dict[str, MemoryEntry] = {}
        self._lock = threading.Lock()
        self._load()

    def _load(self):
        """Load memory from disk."""
        with self._lock:
            if self._db_path.exists():
                try:
                    data = json.loads(self._db_path.read_text(encoding="utf-8"))
                    for key, entry_data in data.items():
                        self._entries[key] = MemoryEntry(**entry_data)
                    logger.info("Loaded %d memory entries", len(self._entries))
                except Exception as e:
                    logger.warning("Memory load failed: %s", e)
                    self._entries = {}

    def _save_locked(self):
        """Persist memory to disk atomically (caller MUST hold self._lock)."""
        temp_path = None
        try:
            data = {k: asdict(v) for k, v in self._entries.items()}
            content = json.dumps(data, separators=(",", ":"))
            temp_fd, temp_path = tempfile.mkstemp(dir=str(self.memory_dir), prefix="mem_", suffix=".tmp")
            try:
                os.chmod(temp_path, 0o600)
            except OSError:
                pass
            with os.fdopen(temp_fd, "w", encoding="utf-8") as f:
                f.write(content)
                f.flush()
                os.fsync(f.fileno())
            os.replace(temp_path, str(self._db_path))
            temp_path = None
        except Exception as e:
            logger.warning("Memory save failed: %s", e)
        finally:
            if temp_path:
                try:
                    os.unlink(temp_path)
                except OSError:
                    pass

    def _save(self):
        """Persist memory to disk atomically."""
        with self._lock:
            self._save_locked()

    def record(self, input_text: str, command: str, success: bool,
               duration_ms: float = 0, context: str = ""):
        """Record a command execution (thread-safe, secrets scrubbed)."""
        try:
            from intelligence.pii_scrubber import scrub
            safe_input = scrub(input_text)
            safe_cmd = scrub(command)
        except Exception:
            safe_input = input_text
            safe_cmd = command

        now = time.time()
        entry = MemoryEntry(
            input_text=safe_input, command=safe_cmd, success=success,
            timestamp=now, duration_ms=duration_ms, context=context,
        )
        key = entry.entry_hash
        with self._lock:
            if key in self._entries:
                self._entries[key].frequency += 1
                self._entries[key].timestamp = now
                self._entries[key].success = success
            else:
                self._entries[key] = entry

            # Evict oldest if over limit
            if len(self._entries) > self.MAX_ENTRIES:
                oldest = sorted(self._entries.items(), key=lambda x: x[1].timestamp)
                for k, _ in oldest[:len(self._entries) - self.MAX_ENTRIES]:
                    del self._entries[k]

            self._save_locked()

    def suggest(self, partial_input: str, context: str = "", limit: int = 5) -> list[MemoryEntry]:
        """Suggest commands based on partial input and context."""
        partial_lower = partial_input.lower().strip()
        if not partial_lower:
            return []

        with self._lock:
            snapshot = list(self._entries.values())

        scored: list[tuple[float, MemoryEntry]] = []
        now = time.time()
        for entry in snapshot:
            score = 0.0
            input_lower = entry.input_text.lower()

            # Exact prefix match
            if input_lower.startswith(partial_lower):
                score += 0.5
            # Substring match
            elif partial_lower in input_lower:
                score += 0.3
            # Word overlap
            else:
                words_input = set(partial_lower.split())
                words_entry = set(input_lower.split())
                overlap = len(words_input & words_entry) / max(len(words_input), 1)
                if overlap > 0.3:
                    score += overlap * 0.4

            if score <= 0:
                continue

            # Boost by frequency and recency
            score += min(entry.frequency * 0.05, 0.3)
            age_hours = (now - entry.timestamp) / 3600
            if age_hours < 24:
                score += 0.1
            # Context match bonus
            if context and entry.context == context:
                score += 0.15
            # Success bonus
            if entry.success:
                score += 0.05

            scored.append((score, entry))

        scored.sort(key=lambda x: x[0], reverse=True)
        return [entry for _, entry in scored[:limit]]

    def get_timeline(self, limit: int = 50) -> list[MemoryEntry]:
        """Get recent command history as a timeline."""
        with self._lock:
            entries = sorted(self._entries.values(), key=lambda e: e.timestamp, reverse=True)
        return entries[:limit]

    def get_frequent(self, limit: int = 20) -> list[MemoryEntry]:
        """Get most frequently used commands."""
        with self._lock:
            entries = sorted(self._entries.values(), key=lambda e: e.frequency, reverse=True)
        return entries[:limit]

    def get_stats(self) -> dict:
        """Get memory statistics."""
        with self._lock:
            entries = list(self._entries.values())
        total = len(entries)
        successes = sum(1 for e in entries if e.success)
        return {
            "total_entries": total,
            "success_rate": f"{successes/max(total,1)*100:.1f}%",
            "unique_commands": len({e.command for e in entries}),
            "db_size_kb": round(self._db_path.stat().st_size / 1024, 1) if self._db_path.exists() else 0,
        }

    def clear(self):
        """Clear all memory."""
        with self._lock:
            self._entries.clear()
            self._save_locked()
