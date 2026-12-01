"""Production-path diagnostics; canonical checks are not held-out model accuracy."""
import argparse
import json
import statistics
import time
from pathlib import Path

import numpy as np

from intelligence.native_engine import NativeEngine

CASES = [
    ('undo last commit and keep my changes staged', 'git_undo_last_commit_keep_staged', 'git reset --soft HEAD~1'),
    ('find what process is using port 8080 and kill it', 'proc_kill_port', '8080'),
    ('show my public ip address', 'net_get_public_ip', 'https://'),
    ('create directory logs', None, None),
    ('do not delete stopped docker containers and unused images', None, None),
    ('show which process uses port 8080 without killing it', None, None),
    ('explain how docker system prune works', None, None),
    ('delete branch', None, None),
    ('delete log files older than 7 days', None, None),
    ('clean only dangling docker images and stopped containers', None, None),
    ('please write a poem about the ocean', None, None),
]


def benchmark(model_dir: Path) -> dict:
    start = time.perf_counter()
    engine = NativeEngine(model_dir)
    load_ms = (time.perf_counter() - start) * 1000
    if not engine.get_status()['ready'] or not engine.get_status()['artifacts_verified']:
        raise RuntimeError(engine.get_status())
    canonical = []
    timings = []
    for meta, _ in engine._cached_vectors:
        start = time.perf_counter()
        vector = engine._compute_embedding(engine._normalize_query_for_embedding(meta['canonical_nl']))
        if vector is None:
            raise RuntimeError(f"Cannot encode {meta['action_id']}")
        best = engine._cached_vectors[int(np.argmax(engine._vector_matrix @ vector))][0]
        timings.append((time.perf_counter() - start) * 1000)
        canonical.append(best['action_id'] == meta['action_id'])
    diagnostics = []
    for query, action, fragment in CASES:
        result = engine.translate(query)
        passed = result is None if action is None else bool(result and result.action_id == action and fragment is not None and fragment in result.command)
        diagnostics.append({'query': query, 'expected_action': action, 'actual_action': result.action_id if result else None,
                            'command': result.command if result else None, 'passed': passed})
    return {'scope': 'Catalog consistency and curated regressions; not independent held-out accuracy',
            'status': engine.get_status(), 'load_ms': load_ms,
            'canonical_correct': sum(canonical), 'canonical_total': len(canonical),
            'encoder_search_median_ms': statistics.median(timings),
            'encoder_search_p95_ms': float(np.percentile(timings, 95)), 'diagnostics': diagnostics,
            'passed': all(canonical) and all(row['passed'] for row in diagnostics)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model-dir', type=Path, default=Path('models/native_ai'))
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    result = benchmark(args.model_dir)
    text = json.dumps(result, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text + '\n', encoding='utf-8')
    print(text)
    raise SystemExit(0 if result['passed'] else 1)


if __name__ == '__main__':
    main()
