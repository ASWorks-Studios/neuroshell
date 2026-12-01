# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Build local 384-d SQLite action_vectors.db from BGE-Small INT8 ONNX embeddings."""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from intelligence.native_engine import NativeEngine


def _resolve_output_path(output: Path) -> Path:
    return output


def build_index(engine, catalog: list[dict], output: Path) -> int:
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=output.parent, suffix=".tmp", delete=False) as tf:
        tmp_path = Path(tf.name)
    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(tmp_path)
        conn.execute(
            """
            CREATE TABLE action_registry (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                action_id TEXT UNIQUE NOT NULL,
                category TEXT NOT NULL,
                canonical_nl TEXT NOT NULL,
                default_cmd TEXT NOT NULL,
                powershell_cmd TEXT,
                cmd_exe TEXT,
                macos_cmd TEXT,
                is_destructive BOOLEAN NOT NULL DEFAULT 0,
                explanation TEXT,
                vector_384 BLOB NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE action_prototypes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                action_id TEXT NOT NULL,
                phrase TEXT NOT NULL,
                vector_384 BLOB NOT NULL
            )
            """
        )
        conn.execute("CREATE INDEX idx_prototypes_action ON action_prototypes(action_id)")

        count = 0
        for r in catalog:
            canon = r.get("canonical_nl", "")
            norm_canon = engine._normalize_query_for_embedding(canon)
            vec = engine._compute_embedding(norm_canon)
            if vec is None:
                raise ValueError(f"Encoding failed for {r.get('action_id')}")
            blob = vec.astype("<f4").tobytes()
            conn.execute(
                """
                INSERT INTO action_registry
                (action_id, category, canonical_nl, default_cmd, powershell_cmd, cmd_exe, macos_cmd, is_destructive, explanation, vector_384)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    r["action_id"],
                    r.get("category", "SYSTEM"),
                    canon,
                    r.get("default_cmd", ""),
                    r.get("powershell_cmd", ""),
                    r.get("cmd_exe", ""),
                    r.get("macos_cmd", ""),
                    1 if r.get("is_destructive") else 0,
                    r.get("explanation", ""),
                    blob,
                ),
            )
            count += 1

            phrases = list(dict.fromkeys([canon] + list(r.get("nl_templates", []))))
            for phrase in phrases:
                norm_p = engine._normalize_query_for_embedding(phrase)
                pvec = vec if norm_p == norm_canon else engine._compute_embedding(norm_p)
                if pvec is None:
                    raise ValueError(f"Encoding failed for prototype {phrase!r} ({r.get('action_id')})")
                conn.execute(
                    "INSERT INTO action_prototypes (action_id, phrase, vector_384) VALUES (?, ?, ?)",
                    (r["action_id"], norm_p, pvec.astype("<f4").tobytes()),
                )

        conn.commit()
        conn.close()
        conn = None
        tmp_path.replace(output)
        return count
    except Exception:
        if conn is not None:
            conn.close()
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-dir", type=Path, default=Path("models/native_ai"))
    parser.add_argument("--catalog", type=Path, default=Path("scripts/train/action_catalog.json"))
    parser.add_argument("--output", type=Path, default=Path("models/native_ai/action_vectors.db"))
    args = parser.parse_args()

    engine = NativeEngine(models_dir=args.model_dir, verify_artifacts=False)
    if engine._session is None or engine._tokenizer is None:
        raise RuntimeError(f"ONNX/tokenizer failed to load for indexing: {engine._load_errors}")
    catalog = json.loads(args.catalog.read_text(encoding="utf-8"))
    built = build_index(engine, catalog, args.output)
    print(f"Built {built} 384-d BGE action vectors at {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
