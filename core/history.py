# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""
NeuroShell History Store — Production Grade
SQLite-backed storage with FTS5 full-text search, analytics, auto-cleanup,
export/import, and comprehensive session management.
"""

import csv
import io
import json
import math
import sqlite3
import threading
import time
import weakref
from dataclasses import asdict, dataclass
from pathlib import Path

from config import DB_FILE


class _ThreadConnHandle:
    """Thread-local wrapper that closes its SQLite connection when its thread exits
    or when HistoryStore.close() runs, preventing FD/memory leaks for ephemeral threads."""

    __slots__ = ("conn", "generation", "__weakref__")

    def __init__(self, conn: sqlite3.Connection, generation: int):
        self.conn: sqlite3.Connection | None = conn
        self.generation = generation

    def close(self) -> None:
        conn = self.conn
        if conn is not None:
            self.conn = None
            try:
                conn.close()
            except Exception:
                pass

    def __del__(self):
        self.close()

# ═══════════════════════════════════════════════════════════
# Data Models
# ═══════════════════════════════════════════════════════════

@dataclass
class CommandRecord:
    """A stored command in history."""
    id: int = 0
    command: str = ""
    exit_code: int = 0
    stdout_preview: str = ""
    stderr_preview: str = ""
    cwd: str = ""
    shell: str = ""
    duration_ms: float = 0
    timestamp: float = 0
    session_id: str = ""
    intent: str = ""
    source: str = ""
    context_hash: str = ""
    was_ai_translated: bool = False
    original_nl: str = ""
    tags: str = ""             # comma-separated user tags
    resources_json: str = ""   # ResourceUsage serialized
    pid: int = 0

    @property
    def success(self) -> bool:
        return self.exit_code == 0

    @property
    def age_hours(self) -> float:
        return (time.time() - self.timestamp) / 3600 if self.timestamp else 0

    def to_dict(self) -> dict:
        return asdict(self)


# ═══════════════════════════════════════════════════════════
# History Store — Production Engine
# ═══════════════════════════════════════════════════════════

class HistoryStore:
    """
    Production-grade SQLite storage for NeuroShell.

    Features:
    - FTS5 full-text search for instant history queries
    - Analytics: failure patterns, productivity metrics, usage trends
    - Auto-cleanup with configurable retention
    - JSON/CSV export and import
    - Session lifecycle management
    - Error fix caching with confidence scoring
    - Feedback loop storage and statistics
    - Thread-safe with WAL mode
    """

    DEFAULT_RETENTION_DAYS = 90
    MAX_PREVIEW_LENGTH = 1000
    MAX_EXPORT_RECORDS = 100_000
    MAX_IMPORT_BYTES = 50 * 1024 * 1024  # 50 MiB import_json cap

    def __init__(self, db_path: Path | None = None):
        self.db_path = db_path or DB_FILE
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        self._all_conns: weakref.WeakSet[_ThreadConnHandle] = weakref.WeakSet()
        self._conns_lock = threading.Lock()
        self._close_gen = 0
        self._write_lock = threading.RLock()
        self._init_db()

    @property
    def _conn(self) -> sqlite3.Connection:
        return self._get_conn()

    @_conn.setter
    def _conn(self, val: sqlite3.Connection | None):
        if val is None:
            handle = getattr(self._local, "handle", None)
            if handle is not None:
                handle.conn = None
            self._local.handle = None
        else:
            with self._conns_lock:
                gen = self._close_gen
                handle = _ThreadConnHandle(val, gen)
                self._all_conns.add(handle)
            self._local.handle = handle

    def _get_conn(self) -> sqlite3.Connection:
        handle = getattr(self._local, "handle", None)
        if handle is None or handle.conn is None or handle.generation != self._close_gen:
            # Queries remain thread-local. Permit the shutdown thread to close
            # connections after workers have stopped, including on Windows.
            conn = sqlite3.connect(str(self.db_path), timeout=30.0, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute("PRAGMA cache_size=-8000")    # 8MB cache
            conn.execute("PRAGMA temp_store=MEMORY")
            conn.execute("PRAGMA mmap_size=16777216")   # 16MB bounded mmap per connection
            with self._conns_lock:
                handle = _ThreadConnHandle(conn, self._close_gen)
                self._all_conns.add(handle)
            self._local.handle = handle
        return handle.conn

    def _init_db(self):
        """Create tables, indexes, and FTS5 virtual table."""
        conn = self._get_conn()
        conn.executescript("""
            -- Main commands table
            CREATE TABLE IF NOT EXISTS commands (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                command TEXT NOT NULL,
                exit_code INTEGER DEFAULT 0,
                stdout_preview TEXT DEFAULT '',
                stderr_preview TEXT DEFAULT '',
                cwd TEXT DEFAULT '',
                shell TEXT DEFAULT '',
                duration_ms REAL DEFAULT 0,
                timestamp REAL NOT NULL,
                session_id TEXT DEFAULT '',
                intent TEXT DEFAULT '',
                source TEXT DEFAULT '',
                context_hash TEXT DEFAULT '',
                was_ai_translated INTEGER DEFAULT 0,
                original_nl TEXT DEFAULT '',
                tags TEXT DEFAULT '',
                resources_json TEXT DEFAULT '',
                pid INTEGER DEFAULT 0
            );

            -- Error fixes with confidence
            CREATE TABLE IF NOT EXISTS error_fixes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                error_pattern TEXT NOT NULL,
                error_message TEXT NOT NULL,
                fix_command TEXT NOT NULL,
                success_count INTEGER DEFAULT 1,
                failure_count INTEGER DEFAULT 0,
                last_used REAL,
                source TEXT DEFAULT 'llm',
                context_hash TEXT DEFAULT '',
                confidence REAL DEFAULT 0.5
            );

            -- Learned patterns
            CREATE TABLE IF NOT EXISTS patterns (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                pattern_type TEXT NOT NULL,
                pattern_data TEXT NOT NULL,
                frequency INTEGER DEFAULT 1,
                last_seen REAL,
                confidence REAL DEFAULT 0.5
            );

            -- Sessions
            CREATE TABLE IF NOT EXISTS sessions (
                id TEXT PRIMARY KEY,
                start_time REAL NOT NULL,
                end_time REAL,
                command_count INTEGER DEFAULT 0,
                cwd TEXT DEFAULT '',
                workspace_type TEXT DEFAULT '',
                error_count INTEGER DEFAULT 0,
                avg_duration_ms REAL DEFAULT 0
            );

            -- Feedback loop
            CREATE TABLE IF NOT EXISTS feedback (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp REAL NOT NULL,
                suggestion_type TEXT NOT NULL,
                original_input TEXT NOT NULL,
                suggested_output TEXT NOT NULL,
                user_correction TEXT,
                signal TEXT NOT NULL,
                context_hash TEXT DEFAULT '',
                source TEXT DEFAULT '',
                confidence REAL DEFAULT 0
            );

            -- Undo snapshots
            CREATE TABLE IF NOT EXISTS undo_snapshots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                snapshot_id TEXT NOT NULL,
                command TEXT NOT NULL,
                timestamp REAL NOT NULL,
                file_path TEXT NOT NULL,
                file_content BLOB,
                cwd TEXT DEFAULT ''
            );

            -- Command aliases (user-defined)
            CREATE TABLE IF NOT EXISTS aliases (
                name TEXT PRIMARY KEY,
                expansion TEXT NOT NULL,
                created REAL NOT NULL,
                use_count INTEGER DEFAULT 0
            );

            -- Performance indexes
            CREATE INDEX IF NOT EXISTS idx_commands_timestamp ON commands(timestamp DESC);
            CREATE INDEX IF NOT EXISTS idx_commands_command ON commands(command);
            CREATE INDEX IF NOT EXISTS idx_commands_session ON commands(session_id);
            CREATE INDEX IF NOT EXISTS idx_commands_exit ON commands(exit_code);
            CREATE INDEX IF NOT EXISTS idx_commands_cwd ON commands(cwd);
            CREATE INDEX IF NOT EXISTS idx_error_fixes_pattern ON error_fixes(error_pattern);
            CREATE INDEX IF NOT EXISTS idx_feedback_type ON feedback(suggestion_type);
            CREATE INDEX IF NOT EXISTS idx_feedback_signal ON feedback(signal);
        """)

        # ── Schema migration: add columns that may be missing in older DBs ──
        _migrations = [
            ("commands", "tags", "TEXT DEFAULT ''"),
            ("commands", "resources_json", "TEXT DEFAULT ''"),
            ("commands", "pid", "INTEGER DEFAULT 0"),
            ("commands", "context_hash", "TEXT DEFAULT ''"),
            ("commands", "was_ai_translated", "INTEGER DEFAULT 0"),
            ("commands", "original_nl", "TEXT DEFAULT ''"),
            ("commands", "intent", "TEXT DEFAULT ''"),
            ("commands", "source", "TEXT DEFAULT ''"),
        ]
        for table, col, col_type in _migrations:
            try:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {col_type}")
            except sqlite3.OperationalError:
                pass  # Column already exists

        # Create FTS5 table for full-text search (if not exists)
        try:
            conn.execute("""
                CREATE VIRTUAL TABLE IF NOT EXISTS commands_fts USING fts5(
                    command, original_nl, cwd, tags,
                    content='commands',
                    content_rowid='id'
                )
            """)
        except sqlite3.OperationalError:
            pass  # FTS5 not available, degrade gracefully

        conn.commit()

    # ═══════════════════════════════════════════════════════
    # Commands
    # ═══════════════════════════════════════════════════════

    @staticmethod
    def _scrub_secret_text(text: str) -> str:
        """Best-effort DLP scrubbing so raw secrets are not persisted in SQLite history."""
        if not text:
            return text
        try:
            from intelligence.pii_scrubber import scrub
            return scrub(text)
        except Exception:
            return text

    def add_command(self, record: CommandRecord) -> int:
        """Store a command execution record with FTS indexing."""
        conn = self._get_conn()
        with self._write_lock, conn:
            return self._insert_command(conn, record)

    def _insert_command(self, conn: sqlite3.Connection, record: CommandRecord) -> int:
        """Insert within the caller's transaction, including full-text indexing."""
        safe_cmd = self._scrub_secret_text(record.command)
        safe_stdout = self._scrub_secret_text(record.stdout_preview[:self.MAX_PREVIEW_LENGTH])[:self.MAX_PREVIEW_LENGTH]
        safe_stderr = self._scrub_secret_text(record.stderr_preview[:self.MAX_PREVIEW_LENGTH])[:self.MAX_PREVIEW_LENGTH]
        safe_nl = self._scrub_secret_text(record.original_nl)
        cursor = conn.execute("""
            INSERT INTO commands (
                command, exit_code, stdout_preview, stderr_preview,
                cwd, shell, duration_ms, timestamp, session_id,
                intent, source, context_hash, was_ai_translated,
                original_nl, tags, resources_json, pid
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            safe_cmd, record.exit_code,
            safe_stdout,
            safe_stderr,
            record.cwd, record.shell, record.duration_ms,
            record.timestamp or time.time(), record.session_id,
            record.intent, record.source, record.context_hash,
            int(record.was_ai_translated), safe_nl,
            record.tags, record.resources_json, record.pid,
        ))

        # Index in FTS5
        row_id = cursor.lastrowid
        try:
            conn.execute("""
                INSERT INTO commands_fts(rowid, command, original_nl, cwd, tags)
                VALUES (?, ?, ?, ?, ?)
            """, (row_id, safe_cmd, safe_nl, record.cwd, record.tags))
        except sqlite3.OperationalError:
            pass  # FTS5 not available

        return row_id

    @staticmethod
    def _sanitize_fts_query(query: str) -> str:
        """Quote user tokens so FTS5 operators (NEAR, *, NOT, quotes, column filters) cannot inject syntax."""
        tokens = [t.strip() for t in query.split() if t.strip()]
        if not tokens:
            return ""
        return " ".join('"' + t.replace('"', '""') + '"' for t in tokens)

    def search_commands(self, query: str, limit: int = 20) -> list[CommandRecord]:
        """Full-text search with sanitized FTS5, falling back to escaped LIKE."""
        if not isinstance(query, str) or not query.strip():
            return []
        conn = self._get_conn()

        # Try FTS5 first with quoted literal tokens
        fts_query = self._sanitize_fts_query(query)
        if fts_query:
            try:
                rows = conn.execute("""
                    SELECT c.* FROM commands c
                    JOIN commands_fts f ON c.id = f.rowid
                    WHERE commands_fts MATCH ?
                    ORDER BY rank
                    LIMIT ?
                """, (fts_query, limit)).fetchall()
                if rows:
                    return [self._row_to_record(r) for r in rows]
            except sqlite3.OperationalError:
                pass

        # Fallback to LIKE search with wildcard escaping
        pattern = f"%{self._escape_like(query)}%"
        rows = conn.execute("""
            SELECT * FROM commands
            WHERE command LIKE ? ESCAPE '\\'
               OR original_nl LIKE ? ESCAPE '\\'
               OR tags LIKE ? ESCAPE '\\'
            ORDER BY timestamp DESC LIMIT ?
        """, (pattern, pattern, pattern, limit)).fetchall()

        return [self._row_to_record(r) for r in rows]

    def get_recent(self, limit: int = 20) -> list[CommandRecord]:
        """Get most recent commands."""
        conn = self._get_conn()
        rows = conn.execute(
            "SELECT * FROM commands ORDER BY timestamp DESC LIMIT ?",
            (limit,)
        ).fetchall()
        return [self._row_to_record(r) for r in rows]

    def get_frequent(self, limit: int = 10) -> list[tuple[str, int]]:
        """Get most frequently used commands."""
        conn = self._get_conn()
        rows = conn.execute("""
            SELECT command, COUNT(*) as cnt
            FROM commands GROUP BY command
            ORDER BY cnt DESC LIMIT ?
        """, (limit,)).fetchall()
        return [(r["command"], r["cnt"]) for r in rows]

    def get_by_directory(self, cwd: str, limit: int = 20) -> list[CommandRecord]:
        """Get commands executed in a specific directory."""
        conn = self._get_conn()
        rows = conn.execute(
            "SELECT * FROM commands WHERE cwd = ? ORDER BY timestamp DESC LIMIT ?",
            (cwd, limit)
        ).fetchall()
        return [self._row_to_record(r) for r in rows]

    def tag_command(self, command_id: int, tag: str):
        """Add a tag to a command atomically with FTS5 synchronization."""
        conn = self._get_conn()
        with self._write_lock, conn:
            row = conn.execute("SELECT * FROM commands WHERE id = ?", (command_id,)).fetchone()
            if row:
                existing = row["tags"]
                tags = set(existing.split(",")) if existing else set()
                tags.add(tag)
                updated = ",".join(sorted(tags))
                # External-content FTS tables do not observe SQL UPDATEs.
                try:
                    conn.execute("INSERT INTO commands_fts(commands_fts, rowid, command, original_nl, cwd, tags) VALUES('delete', ?, ?, ?, ?, ?)",
                                 (command_id, row['command'], row['original_nl'], row['cwd'], existing))
                    conn.execute("INSERT INTO commands_fts(rowid, command, original_nl, cwd, tags) VALUES(?, ?, ?, ?, ?)",
                                 (command_id, row['command'], row['original_nl'], row['cwd'], updated))
                except sqlite3.OperationalError:
                    pass  # FTS5 unavailable: LIKE search still uses the updated tags.
                conn.execute("UPDATE commands SET tags = ? WHERE id = ?", (updated, command_id))

    # ═══════════════════════════════════════════════════════
    # Analytics
    # ═══════════════════════════════════════════════════════

    def get_analytics(self) -> dict:
        """Comprehensive analytics dashboard data."""
        conn = self._get_conn()

        total = conn.execute("SELECT COUNT(*) as c FROM commands").fetchone()["c"]
        errors = conn.execute("SELECT COUNT(*) as c FROM commands WHERE exit_code != 0").fetchone()["c"]

        # Time-based analytics
        last_24h = conn.execute(
            "SELECT COUNT(*) as c FROM commands WHERE timestamp > ?",
            (time.time() - 86400,)
        ).fetchone()["c"]

        last_7d = conn.execute(
            "SELECT COUNT(*) as c FROM commands WHERE timestamp > ?",
            (time.time() - 604800,)
        ).fetchone()["c"]

        # Duration stats
        duration_stats = conn.execute("""
            SELECT
                AVG(duration_ms) as avg_ms,
                MAX(duration_ms) as max_ms,
                MIN(duration_ms) as min_ms,
                SUM(duration_ms) as total_ms
            FROM commands WHERE duration_ms > 0
        """).fetchone()

        # Top error commands
        top_errors = conn.execute("""
            SELECT command, COUNT(*) as cnt, stderr_preview
            FROM commands WHERE exit_code != 0
            GROUP BY command ORDER BY cnt DESC LIMIT 5
        """).fetchall()

        # Most used directories
        top_dirs = conn.execute("""
            SELECT cwd, COUNT(*) as cnt
            FROM commands WHERE cwd != ''
            GROUP BY cwd ORDER BY cnt DESC LIMIT 5
        """).fetchall()

        # AI translation accuracy
        ai_translated = conn.execute(
            "SELECT COUNT(*) as c FROM commands WHERE was_ai_translated = 1"
        ).fetchone()["c"]
        ai_success = conn.execute(
            "SELECT COUNT(*) as c FROM commands WHERE was_ai_translated = 1 AND exit_code = 0"
        ).fetchone()["c"]

        # Hourly distribution
        hourly = conn.execute("""
            SELECT CAST(strftime('%H', timestamp, 'unixepoch', 'localtime') AS INTEGER) as hour,
                   COUNT(*) as cnt
            FROM commands GROUP BY hour ORDER BY hour
        """).fetchall()

        return {
            "total_commands": total,
            "error_count": errors,
            "success_rate": round((total - errors) / max(total, 1) * 100, 1),
            "last_24h": last_24h,
            "last_7d": last_7d,
            "duration": {
                "avg_ms": round(duration_stats["avg_ms"] or 0, 1),
                "max_ms": round(duration_stats["max_ms"] or 0, 1),
                "min_ms": round(duration_stats["min_ms"] or 0, 1),
                "total_s": round((duration_stats["total_ms"] or 0) / 1000, 1),
            },
            "top_errors": [
                {"command": r["command"], "count": r["cnt"], "error": r["stderr_preview"][:100]}
                for r in top_errors
            ],
            "top_directories": [
                {"cwd": r["cwd"], "count": r["cnt"]}
                for r in top_dirs
            ],
            "ai_translation": {
                "total": ai_translated,
                "success": ai_success,
                "accuracy": round(ai_success / max(ai_translated, 1) * 100, 1),
            },
            "hourly_distribution": {r["hour"]: r["cnt"] for r in hourly},
        }

    def get_failure_patterns(self, limit: int = 10) -> list[dict]:
        """Analyze common failure patterns."""
        conn = self._get_conn()
        rows = conn.execute("""
            SELECT
                SUBSTR(stderr_preview, 1, 100) as error_fragment,
                COUNT(*) as occurrence,
                GROUP_CONCAT(DISTINCT command) as commands,
                MAX(timestamp) as last_seen
            FROM commands
            WHERE exit_code != 0 AND stderr_preview != ''
            GROUP BY error_fragment
            ORDER BY occurrence DESC LIMIT ?
        """, (limit,)).fetchall()

        return [
            {
                "error": r["error_fragment"],
                "occurrences": r["occurrence"],
                "commands": r["commands"][:200],
                "last_seen": r["last_seen"],
            }
            for r in rows
        ]

    def get_productivity_metrics(self, days: int = 7) -> dict:
        """Productivity metrics over a time period."""
        conn = self._get_conn()
        cutoff = time.time() - (days * 86400)

        daily = conn.execute("""
            SELECT
                date(timestamp, 'unixepoch', 'localtime') as day,
                COUNT(*) as commands,
                SUM(CASE WHEN exit_code = 0 THEN 1 ELSE 0 END) as successes,
                AVG(duration_ms) as avg_ms
            FROM commands WHERE timestamp > ?
            GROUP BY day ORDER BY day
        """, (cutoff,)).fetchall()

        return {
            "days": [
                {
                    "date": r["day"],
                    "commands": r["commands"],
                    "successes": r["successes"],
                    "avg_duration_ms": round(r["avg_ms"] or 0, 1),
                }
                for r in daily
            ],
            "period_days": days,
        }

    # ═══════════════════════════════════════════════════════
    # Error Fixes
    # ═══════════════════════════════════════════════════════

    def find_fix(self, error_pattern: str) -> dict | None:
        """Find a cached fix with confidence scoring."""
        conn = self._get_conn()
        row = conn.execute("""
            SELECT *,
                   CAST(success_count AS REAL) / (success_count + failure_count) as computed_confidence
            FROM error_fixes
            WHERE error_pattern = ? AND success_count > failure_count
            ORDER BY computed_confidence DESC, success_count DESC LIMIT 1
        """, (error_pattern,)).fetchone()

        return dict(row) if row else None

    @staticmethod
    def _escape_like(term: str) -> str:
        return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")

    def find_fix_fuzzy(self, error_message: str, limit: int = 3) -> list[dict]:
        """Find similar error fixes using substring matching."""
        conn = self._get_conn()
        words = [w for w in error_message.split()[:5] if len(w) > 3]
        if not words:
            return []
        conditions = " AND ".join("error_message LIKE ? ESCAPE '\\'" for _ in words)
        params = [f"%{self._escape_like(w)}%" for w in words] + [limit]

        # S608 false positive: `conditions` is built exclusively from `?`
        # placeholders; user data only flows through bound parameters.
        query = (
            "SELECT *, "  # noqa: S608
            "CAST(success_count AS REAL) / (success_count + failure_count) as computed_confidence "
            "FROM error_fixes "
            f"WHERE {conditions} AND success_count > failure_count "
            "ORDER BY success_count DESC LIMIT ?"
        )
        rows = conn.execute(query, tuple(params)).fetchall()

        return [dict(r) for r in rows]

    def store_fix(self, error_pattern: str, error_message: str,
                  fix_command: str, source: str = "llm"):
        """Store a successful error fix atomically."""
        conn = self._get_conn()
        with self._write_lock, conn:
            existing = conn.execute(
                "SELECT id FROM error_fixes WHERE error_pattern = ? AND fix_command = ?",
                (error_pattern, fix_command)
            ).fetchone()

            if existing:
                conn.execute(
                    "UPDATE error_fixes SET success_count = success_count + 1, last_used = ? WHERE id = ?",
                    (time.time(), existing["id"])
                )
            else:
                conn.execute("""
                    INSERT INTO error_fixes (error_pattern, error_message, fix_command, last_used, source)
                    VALUES (?, ?, ?, ?, ?)
                """, (error_pattern, self._scrub_secret_text(error_message), self._scrub_secret_text(fix_command), time.time(), source))

    def mark_fix_failed(self, error_pattern: str, fix_command: str):
        """Mark a fix as failed."""
        conn = self._get_conn()
        with self._write_lock, conn:
            conn.execute("""
                UPDATE error_fixes SET failure_count = failure_count + 1
                WHERE error_pattern = ? AND fix_command = ?
            """, (error_pattern, fix_command))

    # ═══════════════════════════════════════════════════════
    # Aliases
    # ═══════════════════════════════════════════════════════

    def set_alias(self, name: str, expansion: str):
        """Set a command alias."""
        conn = self._get_conn()
        with self._write_lock, conn:
            conn.execute("""
                INSERT OR REPLACE INTO aliases (name, expansion, created, use_count)
                VALUES (?, ?, ?, COALESCE((SELECT use_count FROM aliases WHERE name = ?), 0))
            """, (name, expansion, time.time(), name))

    def get_alias(self, name: str) -> str | None:
        """Get alias expansion."""
        conn = self._get_conn()
        with self._write_lock, conn:
            row = conn.execute("SELECT expansion FROM aliases WHERE name = ?", (name,)).fetchone()
            if row:
                conn.execute("UPDATE aliases SET use_count = use_count + 1 WHERE name = ?", (name,))
                return row["expansion"]
        return None

    def list_aliases(self) -> list[dict]:
        """List all aliases."""
        conn = self._get_conn()
        rows = conn.execute("SELECT * FROM aliases ORDER BY name").fetchall()
        return [dict(r) for r in rows]

    def remove_alias(self, name: str) -> bool:
        """Remove an alias."""
        conn = self._get_conn()
        with self._write_lock, conn:
            cursor = conn.execute("DELETE FROM aliases WHERE name = ?", (name,))
            return cursor.rowcount > 0

    # ═══════════════════════════════════════════════════════
    # Feedback
    # ═══════════════════════════════════════════════════════

    def store_feedback(self, suggestion_type: str, original_input: str,
                       suggested_output: str, signal: str,
                       user_correction: str | None = None,
                       source: str = "", confidence: float = 0):
        """Store user feedback on a suggestion."""
        conn = self._get_conn()
        with self._write_lock, conn:
            conn.execute("""
                INSERT INTO feedback (
                    timestamp, suggestion_type, original_input,
                    suggested_output, user_correction, signal, source, confidence
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (time.time(), suggestion_type, original_input,
                  suggested_output, user_correction, signal, source, confidence))

    def get_feedback_stats(self) -> dict:
        """Get comprehensive feedback statistics."""
        conn = self._get_conn()
        total = conn.execute("SELECT COUNT(*) as c FROM feedback").fetchone()["c"]
        if total == 0:
            return {"total": 0, "accept_rate": 0, "edit_rate": 0, "reject_rate": 0}

        accepts = conn.execute("SELECT COUNT(*) as c FROM feedback WHERE signal = 'accept'").fetchone()["c"]
        edits = conn.execute("SELECT COUNT(*) as c FROM feedback WHERE signal = 'edit'").fetchone()["c"]
        rejects = conn.execute("SELECT COUNT(*) as c FROM feedback WHERE signal = 'reject'").fetchone()["c"]

        # By source breakdown
        by_source = conn.execute("""
            SELECT source, signal, COUNT(*) as cnt
            FROM feedback GROUP BY source, signal
        """).fetchall()

        source_stats = {}
        for r in by_source:
            src = r["source"] or "unknown"
            if src not in source_stats:
                source_stats[src] = {}
            source_stats[src][r["signal"]] = r["cnt"]

        return {
            "total": total,
            "accept_rate": round(accepts / total * 100, 1),
            "edit_rate": round(edits / total * 100, 1),
            "reject_rate": round(rejects / total * 100, 1),
            "by_source": source_stats,
        }

    # ═══════════════════════════════════════════════════════
    # Sessions
    # ═══════════════════════════════════════════════════════

    def start_session(self, session_id: str, cwd: str, workspace_type: str = ""):
        """Start a new session."""
        conn = self._get_conn()
        with self._write_lock, conn:
            conn.execute("""
                INSERT INTO sessions (id, start_time, cwd, workspace_type)
                VALUES (?, ?, ?, ?)
            """, (session_id, time.time(), cwd, workspace_type))

    def end_session(self, session_id: str):
        """End a session with computed statistics."""
        conn = self._get_conn()
        with self._write_lock, conn:
            stats = conn.execute("""
                SELECT
                    COUNT(*) as cnt,
                    SUM(CASE WHEN exit_code != 0 THEN 1 ELSE 0 END) as errors,
                    AVG(duration_ms) as avg_ms
                FROM commands WHERE session_id = ?
            """, (session_id,)).fetchone()

            conn.execute("""
                UPDATE sessions SET end_time = ?, command_count = ?,
                       error_count = ?, avg_duration_ms = ?
                WHERE id = ?
            """, (time.time(), stats["cnt"], stats["errors"], stats["avg_ms"] or 0, session_id))

    def get_session_history(self, limit: int = 10) -> list[dict]:
        """Get recent session summaries."""
        conn = self._get_conn()
        rows = conn.execute("""
            SELECT * FROM sessions ORDER BY start_time DESC LIMIT ?
        """, (limit,)).fetchall()
        return [dict(r) for r in rows]

    # ═══════════════════════════════════════════════════════
    # Export / Import
    # ═══════════════════════════════════════════════════════

    def export_json(self, filepath: Path | None = None, limit: int = None) -> str:
        """Export command history as JSON."""
        conn = self._get_conn()
        effective_limit = min(limit or self.MAX_EXPORT_RECORDS, self.MAX_EXPORT_RECORDS)
        rows = conn.execute(
            "SELECT * FROM commands ORDER BY timestamp DESC LIMIT ?",
            (effective_limit,)
        ).fetchall()

        records = [dict(r) for r in rows]
        json_str = json.dumps(records, indent=2, default=str)

        if filepath:
            Path(filepath).write_text(json_str, encoding="utf-8")

        return json_str

    def export_csv(self, filepath: Path) -> int:
        """Export command history as CSV. Returns number of records exported."""
        conn = self._get_conn()
        rows = conn.execute(
            "SELECT * FROM commands ORDER BY timestamp DESC LIMIT ?",
            (self.MAX_EXPORT_RECORDS,)
        ).fetchall()

        if not rows:
            return 0

        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(rows[0].keys())
        for row in rows:
            sanitized_row = tuple(
                ("'" + val) if isinstance(val, str) and val and val[0] in ("=", "+", "-", "@", "\t", "\r") else val
                for val in row
            )
            writer.writerow(sanitized_row)

        Path(filepath).write_text(output.getvalue(), encoding="utf-8")
        return len(rows)

    def import_json(self, filepath: Path) -> int:
        """Validate and import a whole history file atomically, retaining metadata."""
        path = Path(filepath)
        if path.stat().st_size > self.MAX_IMPORT_BYTES:
            raise ValueError(
                f"History import file exceeds {self.MAX_IMPORT_BYTES // (1024 * 1024)} MiB limit"
            )
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, list) or len(data) > self.MAX_EXPORT_RECORDS:
            raise ValueError(f"History must be an array of at most {self.MAX_EXPORT_RECORDS} records")
        records = []
        defaults = CommandRecord(source="imported").to_dict()
        defaults.pop('id')
        for index, item in enumerate(data):
            if not isinstance(item, dict) or not isinstance(item.get('command'), str) or not item['command'].strip():
                raise ValueError(f"History record {index + 1} needs a nonempty command string")
            values = {key: item.get(key, default) for key, default in defaults.items()}
            for key, default in defaults.items():
                value = values[key]
                if isinstance(default, str):
                    valid = isinstance(value, str)
                elif key == 'was_ai_translated':
                    valid = isinstance(value, (bool, int)) and value in (False, True)
                elif key in {'duration_ms', 'timestamp'}:
                    valid = type(value) in (int, float) and math.isfinite(value) and value >= 0
                else:
                    valid = type(value) is int
                if not valid:
                    raise ValueError(f"Invalid {key} in history record {index + 1}")
            records.append(CommandRecord(**values))
        conn = self._get_conn()
        with self._write_lock, conn:
            for record in records:
                self._insert_command(conn, record)
        return len(records)

    def export_text(self, filepath: Path, limit: int = None) -> int:
        """Export command history as plain text (one command per line). Returns count."""
        conn = self._get_conn()
        effective_limit = min(limit or self.MAX_EXPORT_RECORDS, self.MAX_EXPORT_RECORDS)
        rows = conn.execute(
            "SELECT command, timestamp, exit_code, cwd FROM commands ORDER BY timestamp DESC LIMIT ?",
            (effective_limit,)
        ).fetchall()

        lines = []
        for r in rows:
            ts = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(r["timestamp"]))
            status = "✓" if r["exit_code"] == 0 else "✗"
            lines.append(f"[{ts}] {status} {r['command']}")

        Path(filepath).write_text("\n".join(lines), encoding="utf-8")
        return len(rows)

    def get_all_fixes(self, limit: int = 30) -> list[dict]:
        """Get all cached error fixes for playbook generation."""
        conn = self._get_conn()
        rows = conn.execute("""
            SELECT error_pattern, error_message, fix_command, source,
                   success_count, failure_count, last_used
            FROM error_fixes
            ORDER BY success_count DESC LIMIT ?
        """, (limit,)).fetchall()

        return [
            {
                "error_preview": r["error_message"][:200],
                "fix_command": r["fix_command"],
                "source": r["source"],
                "success_count": r["success_count"],
                "failure_count": r["failure_count"],
            }
            for r in rows
        ]

    # ═══════════════════════════════════════════════════════
    # Maintenance
    # ═══════════════════════════════════════════════════════

    def cleanup(self, retention_days: int = None) -> int:
        """Auto-cleanup old records. Returns number of records removed."""
        days = retention_days or self.DEFAULT_RETENTION_DAYS
        cutoff = time.time() - (days * 86400)
        conn = self._get_conn()

        with self._write_lock:
            with conn:
                # Delete old commands
                cursor = conn.execute("DELETE FROM commands WHERE timestamp < ?", (cutoff,))
                deleted = cursor.rowcount

                # Delete old feedback
                conn.execute("DELETE FROM feedback WHERE timestamp < ?", (cutoff,))

                # Delete old snapshots (shorter retention)
                snap_cutoff = time.time() - (7 * 86400)  # 7 days for snapshots
                conn.execute("DELETE FROM undo_snapshots WHERE timestamp < ?", (snap_cutoff,))

                # Rebuild FTS index
                try:
                    conn.execute("INSERT INTO commands_fts(commands_fts) VALUES('rebuild')")
                except sqlite3.OperationalError:
                    pass

            # Vacuum to reclaim space outside explicit transaction
            try:
                conn.execute("VACUUM")
            except sqlite3.OperationalError:
                pass

        return deleted

    def get_db_stats(self) -> dict:
        """Get database size and table statistics."""
        conn = self._get_conn()
        tables = ["commands", "error_fixes", "patterns", "sessions", "feedback", "aliases"]
        stats = {}
        for table in tables:
            try:
                # S608 false positive: `table` iterates a hard-coded list above
                row = conn.execute(f"SELECT COUNT(*) as c FROM {table}").fetchone()  # noqa: S608
                stats[table] = row["c"]
            except sqlite3.OperationalError:
                stats[table] = 0

        db_size = self.db_path.stat().st_size if self.db_path.exists() else 0
        return {
            "tables": stats,
            "db_size_mb": round(db_size / (1024 * 1024), 2),
            "db_path": str(self.db_path),
        }

    # ═══════════════════════════════════════════════════════
    # Helpers
    # ═══════════════════════════════════════════════════════

    def _row_to_record(self, row) -> CommandRecord:
        return CommandRecord(
            id=row["id"],
            command=row["command"],
            exit_code=row["exit_code"],
            stdout_preview=row["stdout_preview"],
            stderr_preview=row["stderr_preview"],
            cwd=row["cwd"],
            shell=row["shell"],
            duration_ms=row["duration_ms"],
            timestamp=row["timestamp"],
            session_id=row["session_id"],
            intent=row["intent"],
            source=row["source"],
            context_hash=row["context_hash"],
            was_ai_translated=bool(row["was_ai_translated"]),
            original_nl=row["original_nl"],
            # sqlite3.Row supports .keys() but NOT .get() — do not "simplify"
            tags=row["tags"] if "tags" in row.keys() else "",  # noqa: SIM118
            resources_json=row["resources_json"] if "resources_json" in row.keys() else "",  # noqa: SIM118
            pid=row["pid"] if "pid" in row.keys() else 0,  # noqa: SIM118
        )

    def get_stats(self) -> dict:
        """Get overall history statistics."""
        conn = self._get_conn()
        total = conn.execute("SELECT COUNT(*) as c FROM commands").fetchone()["c"]
        errors = conn.execute("SELECT COUNT(*) as c FROM commands WHERE exit_code != 0").fetchone()["c"]
        fixes = conn.execute("SELECT COUNT(*) as c FROM error_fixes").fetchone()["c"]

        return {
            "total_commands": total,
            "error_count": errors,
            "success_rate": round((total - errors) / max(total, 1) * 100, 1),
            "cached_fixes": fixes,
        }

    def close(self):
        """Close all thread-local connections after the owner stops its workers."""
        with self._conns_lock:
            self._close_gen += 1
            handles = list(self._all_conns)
            self._all_conns.clear()
        for handle in handles:
            handle.close()
        if hasattr(self._local, "handle"):
            self._local.handle = None
