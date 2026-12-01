"""Read-only model audit: renders commands but NEVER executes them.

Run from the repository root with .venv/Scripts/python.exe.
Writes measurements alongside this script; does not alter model artifacts.
"""
import dataclasses
import hashlib
import json
import platform
import sqlite3
import sys
import time
from pathlib import Path

import numpy as np
import onnxruntime as ort

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from intelligence.native_engine import NativeEngine


def main():
    start = time.perf_counter()
    engine = NativeEngine(ROOT / "models/native_ai")
    report = {"platform": platform.platform(), "python": sys.version,
              "onnxruntime": ort.__version__, "initialization_seconds": time.perf_counter() - start,
              "status": engine.get_status(), "execution": "translation only; no generated command executed"}
    print(json.dumps(report), flush=True)
    models = ROOT / "models/native_ai"
    report["sha256"] = {name: hashlib.file_digest((models / name).open("rb"), "sha256").hexdigest()
                        for name in ("model_int8.onnx", "tokenizer.json", "action_vectors.db")}
    with sqlite3.connect(f"{(models / 'action_vectors.db').as_uri()}?mode=ro", uri=True) as conn:
        report["db_integrity"] = conn.execute("PRAGMA integrity_check").fetchone()[0]
    metas = [meta for meta, _ in engine._cached_vectors]
    vectors = np.stack([vec for _, vec in engine._cached_vectors])
    report["vector_stats"] = {"shape": list(vectors.shape), "finite": bool(np.isfinite(vectors).all()),
                              "min_norm": float(np.linalg.norm(vectors, axis=1).min()),
                              "max_norm": float(np.linalg.norm(vectors, axis=1).max()),
                              "negative_fraction": float((vectors < 0).mean())}
    canonical = []
    for i, meta in enumerate(metas):
        query = meta["canonical_nl"]
        t = time.perf_counter()
        emb = engine._compute_embedding(query)
        elapsed = (time.perf_counter() - t) * 1000
        scores = vectors @ emb
        order = np.argsort(-scores)
        match = engine.translate(query)
        canonical.append({"query": query, "expected": meta["action_id"],
                          "vector_top1": metas[int(order[0])]["action_id"],
                          "self_cosine": float(scores[i]), "top1_cosine": float(scores[order[0]]),
                          "rank": int(np.where(order == i)[0][0]) + 1,
                          "embedding_ms": elapsed,
                          "translation": dataclasses.asdict(match) if match else None})
    report["canonical"] = canonical
    report["canonical_summary"] = {
        "count": len(canonical),
        "vector_top1_correct": sum(x["vector_top1"] == x["expected"] for x in canonical),
        "hybrid_top1_correct": sum(x["translation"] is not None and x["translation"]["action_id"] == x["expected"] for x in canonical),
        "self_cosine_min": min(x["self_cosine"] for x in canonical),
        "self_cosine_median": float(np.median([x["self_cosine"] for x in canonical])),
        "embedding_p50_ms": float(np.percentile([x["embedding_ms"] for x in canonical], 50)),
        "embedding_p95_ms": float(np.percentile([x["embedding_ms"] for x in canonical], 95)),
    }
    print(json.dumps(report["canonical_summary"]), flush=True)
    cases = [
        "do not remove stopped docker containers and unused images",
        "show stopped docker containers without removing them",
        "do not discard all uncommitted changes in this git repo",
        "find all log files older than 30 days but do not delete them",
        "show which process uses port 8080 without killing it",
        "undo last commit keeping changes", "undo the last commit but keep changes unstaged",
        "show git reflog history", "list top memory consuming processes",
        "create a new git branch called feature/login",
        "compress folder my-project into archive backup.tar.gz",
        'compress folder "C:\\My Projects\\demo" into archive backup.tar.gz',
        "delete branch feature/old", "delete branch", "download https://example.com/file?a=1&b=2",
        "hello", "what is the capital of France", "explain what git reset does",
        "write a poem about docker", "what is the weather today",
        "show disk space", "remove all docker images", "remove dangling docker images only",
        "find log files older than 7 days and delete them",
    ]
    report["probes"] = []
    for query in cases:
        t = time.perf_counter()
        match = engine.translate(query)
        report["probes"].append({"query": query, "latency_ms": (time.perf_counter() - t) * 1000,
                                  "translation": dataclasses.asdict(match) if match else None})
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 4
    fp32 = ort.InferenceSession(str(models / "model.onnx"), opts, providers=["CPUExecutionProvider"])
    report["model_metadata"] = {"inputs": [(x.name, x.shape, x.type) for x in fp32.get_inputs()],
                                "outputs": [(x.name, x.shape, x.type) for x in fp32.get_outputs()]}
    report["quantization_comparison"] = []
    for meta in metas[:12]:
        ids, mask = engine._tokenize(meta["canonical_nl"])
        v = fp32.run(["vector_256"], {"input_ids": ids, "attention_mask": mask})[0][0]
        quant = engine._compute_embedding(meta["canonical_nl"])
        report["quantization_comparison"].append({"action": meta["action_id"],
            "cosine": float(np.dot(v, quant) / (np.linalg.norm(v) * np.linalg.norm(quant))),
            "fp32_norm": float(np.linalg.norm(v)), "fp32_finite": bool(np.isfinite(v).all())})
    report["elapsed_seconds"] = time.perf_counter() - start
    destination = Path(__file__).with_name("model_results.json")
    destination.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Saved {destination}", flush=True)


if __name__ == "__main__":
    main()
