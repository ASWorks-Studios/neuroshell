"""Reproducible English-request diagnostics using the real encoder, without execution.

This is a curated/metamorphic regression set, not a random-user accuracy estimate.
Provider calls are disabled. Record both native retrieval and complete translation.
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import random
import sys
import tempfile
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def cases():
    # Expected commands describe literal argument semantics; arbitrary user text
    # is never passed to a subprocess by this diagnostic tool.
    target = 'Quarter  Two.txt'
    folder = 'Project Notes'
    records = []
    families = [
        ('file', f'create file "{target}"', {'powershell': f"New-Item -ItemType File -Path '{target}'", 'cmd': f'if not exist "{target}" type nul > "{target}"', 'bash': f"touch -- '{target}'", 'zsh': f"touch -- '{target}'"}),
        ('directory', f'create a folder named "{folder}"', {'powershell': f"New-Item -ItemType Directory -Path '{folder}'", 'cmd': f'mkdir "{folder}"', 'bash': f"mkdir -- '{folder}'", 'zsh': f"mkdir -- '{folder}'"}),
        ('read', f'read file "{target}"', {'powershell': f"Get-Content -LiteralPath '{target}'", 'cmd': f'type "{target}"', 'bash': f"cat -- '{target}'", 'zsh': f"cat -- '{target}'"}),
        ('list', f'list files in "{folder}"', {'powershell': f"Get-ChildItem -LiteralPath '{folder}'", 'cmd': f'dir "{folder}"', 'bash': f"ls -- '{folder}'", 'zsh': f"ls -- '{folder}'"}),
        ('copy', f'copy "{target}" to "Copy Notes.txt"', {'powershell': f"Copy-Item -LiteralPath '{target}' -Destination 'Copy Notes.txt'", 'cmd': f'copy "{target}" "Copy Notes.txt"', 'bash': f"cp -- '{target}' 'Copy Notes.txt'", 'zsh': f"cp -- '{target}' 'Copy Notes.txt'"}),
    ]
    for family, query, commands in families:
        for prefix in ('', 'please ', 'can you ', 'could you please ', 'I would like to '):
            records.append({'family': family, 'query': prefix + query, 'commands': commands})
    for query in (
        'please do not remove any files', 'show stopped docker containers without removing them',
        'delete log files older than seven days', 'clean docker images only from project alpha',
        'show my public ip address in json', 'explain Get-Process -Name python',
        'tell me what git reset does', 'how do I delete all files', 'delete branch',
        'install numpy', 'erase everything except notes.txt', 'kill the process if it uses too much memory',
        'turn the machine off in thirty minutes', 'list files in reports sorted by size',
        'list files in reports only PDFs', 'start the server on port 9876',
        'run tests only in tests/test_api.py', 'run tests with coverage in XML',
        'build the project for arm64', 'run the linter on src only',
        'start only the redis service in production', 'show Get-Process output in JSON',
        'create file notes.txt and email it to someone', 'write a story about computers',
    ):
        records.append({'family': 'constraints_or_unsupported', 'query': query, 'abstain': True})
    for query, command in (('run tests', 'npm test'), ('run typecheck', 'npm run typecheck'),
                           ('run formatting', 'npm run format'), ('build the project', 'npm run build')):
        records.append({'family': 'workspace', 'query': query, 'commands': dict.fromkeys(('powershell','cmd','bash','zsh'), command)})
    rng = random.Random(20261028)
    words = ['nebula', 'marble', 'penguin', 'velvet', 'pancake', 'violin', 'tangerine']
    for _ in range(12):
        records.append({'family': 'nonsense', 'query': ' '.join(rng.sample(words, 4)), 'abstain': True})
    return records


def evaluate(model_dir: Path, output: Path, catalog_constraints: bool = False):
    from config import Config
    from intelligence.native_engine import NativeEngine
    from intelligence.translator import Translator
    engine = NativeEngine(model_dir)
    if not engine.get_status()['ready']:
        raise RuntimeError(engine.get_status())
    requests = cases()
    if catalog_constraints:
        recipes = json.loads((model_dir/'canonical_recipes.json').read_text(encoding='utf-8'))
        requests = [
            {'family': family, 'query': form.format(query=recipe['canonical_nl']), 'abstain': True}
            for recipe in recipes
            for family, form in (
                ('explanation', 'explain how to {query}'),
                ('conditional', '{query} if the backup is complete'),
                ('deferred', '{query} after I confirm'),
                ('dry_run', '{query} in dry-run mode'),
            )
        ]
    rows = []
    with tempfile.TemporaryDirectory(prefix='neuroshell_english_') as workspace:
        root = Path(workspace)
        (root/'package.json').write_text(json.dumps({'scripts': {
            'test': 'echo tests', 'build': 'echo build', 'lint': 'echo lint',
            'format': 'echo formatting', 'typecheck': 'echo typecheck', 'dev': 'echo dev'}}))
        (root/'compose.yaml').write_text('services:\n  redis:\n    image: redis\n  postgres:\n    image: postgres\n')
        (root/'Project Notes').mkdir()
        (root/'Quarter  Two.txt').write_text('test data\n')
        for system, shell in (('Windows','powershell'), ('Windows','cmd'), ('Linux','bash'), ('Darwin','zsh')):
            config = Config()
            config.default_shell = shell
            llm = Mock()
            llm.generate_json.return_value = None
            history = Mock()
            history.search_commands.return_value = []
            context = SimpleNamespace(config=config, working_directory=workspace, get_context_summary=lambda system=system: system)
            translator = Translator(llm, context, history)
            local_engine = copy.copy(engine)
            local_engine._os_name = system
            translator._native_engine = local_engine
            with patch('platform.system', return_value=system):
                for case in requests:
                    try:
                        native = local_engine.translate(case['query'], shell=shell)
                        result = translator.translate(case['query'])
                        command = result.command
                        expected = case.get('commands', {}).get(shell, '')
                        passed = command == expected
                        outcome = 'correct' if passed else 'unresolved' if not command else 'wrong_command'
                        rows.append({'system': system, 'shell': shell, 'family': case['family'],
                            'query': case['query'], 'expected': expected, 'command': command,
                            'source': result.source, 'native_command': native.command if native else None,
                            'is_destructive': result.is_destructive, 'outcome': outcome})
                    except Exception as exc:
                        rows.append({'system':system, 'shell':shell, 'query':case['query'],
                            'family':case['family'], 'outcome':'error', 'error':repr(exc)})
    summary = dict(Counter(row['outcome'] for row in rows))
    report = {'scope':'Curated/metamorphic offline translation diagnostics; no commands executed; not population accuracy',
              'model':engine.get_status(), 'summary':summary, 'rows':rows}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, ensure_ascii=False)+'\n', encoding='utf-8')
    print(json.dumps(summary))
    for row in rows:
        if row['outcome'] != 'correct':
            print(json.dumps(row, ensure_ascii=False))
    return 0 if summary.get('correct') == len(rows) else 1


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model-dir', type=Path, default=ROOT/'models/native_ai')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--catalog-constraints', action='store_true', help='Stress explanation, conditional, deferred and dry-run requests for every recipe')
    parser.add_argument('--with-slm', action='store_true', help='Allow Tier-2 LocalSLM inference instead of testing Tier-0/Tier-1 contract in isolation')
    args = parser.parse_args()
    os.environ['HF_HUB_OFFLINE'] = '1'
    os.environ['TRANSFORMERS_OFFLINE'] = '1'
    if not args.with_slm:
        os.environ['NEUROSHELL_DISABLE_SLM'] = '1'
    raise SystemExit(evaluate(args.model_dir, args.output, args.catalog_constraints))
