"""Isolated supported-task and latency qualification; never measures arbitrary-English accuracy.

Run with a bundle's Python and -I --require-installed to prohibit checkout imports.
Only fixed create/read/copy fixtures are executed; retrieved model commands are not.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch


def distribution(values):
    ordered = sorted(values)
    return {'samples': len(values), 'median_ms': statistics.median(values),
            'p95_ms': ordered[max(0, math.ceil(len(values) * .95) - 1)], 'max_ms': max(values)}


def qualify(model_dir=None, iterations=20, require_installed=False):
    if iterations < 1:
        raise ValueError('iterations must be positive')
    with tempfile.TemporaryDirectory(prefix='nsh_qualify_') as temporary:
        root = Path(temporary)
        data = root / 'data'
        data.mkdir()
        with patch.object(Path, 'home', return_value=root), patch.dict(os.environ, {
            'NEUROSHELL_DATA_DIR': str(data), 'HF_HUB_OFFLINE': '1', 'TRANSFORMERS_OFFLINE': '1',
            'NEUROSHELL_POLICY_PROFILE': 'dev', 'NEUROSHELL_USER_ROLE': 'developer',
            'NEUROSHELL_DISABLE_SLM': '1',
        }):
            import config as config_module
            import intelligence.native_engine as native_module
            from config import Config
            from core.command_policy import CommandPlan, assess_command
            from core.context import ContextManager
            from core.history import HistoryStore
            from intelligence.native_engine import NativeEngine
            from intelligence.safety import SafetyChecker
            from intelligence.translator import Translator
            from llm.client import LLMClient

            imports = {'config': config_module.__file__, 'native_engine': native_module.__file__}
            if require_installed:
                if not sys.flags.isolated:
                    raise RuntimeError('--require-installed requires Python -I')
                if model_dir is not None:
                    raise ValueError('--require-installed must discover its own bundled model')
                from cpp_engine import cpp_engine_core
                imports['cpp_extension'] = cpp_engine_core.__file__
                if not all(Path(path).resolve().is_relative_to(Path(sys.prefix).resolve()) for path in imports.values()):
                    raise RuntimeError(f'Not clean installed imports: {imports}')
            result = {'scope': 'Fixed supported-task regression, safe abstention and local latency; not held-out accuracy, app execution authorization, PTY or lifecycle certification',
                      'python': sys.version, 'platform': sys.platform, 'imports': imports,
                      'installed': require_installed, 'machine': platform.machine(),
                      'python_bits': 64 if sys.maxsize > 2**32 else 32, 'rows': [], 'latency': {}}
            start = time.perf_counter()
            engine = NativeEngine(model_dir)
            result['model_load_ms'] = (time.perf_counter() - start) * 1000
            result['model_status'] = engine.get_status()
            result['model_directory'] = str(engine.models_dir.resolve())
            if require_installed and not engine.models_dir.resolve().is_relative_to(Path(sys.prefix).resolve().parent):
                raise RuntimeError('Installed model resolved outside the runtime bundle')
            if not result['model_status']['ready'] or not result['model_status']['artifacts_verified']:
                raise RuntimeError(result['model_status'])
            cfg = Config()
            cfg.default_shell = 'powershell' if os.name == 'nt' else 'bash'
            cfg.llm.provider = 'native'
            context = ContextManager(cfg)
            context.working_directory = str(root)
            history = HistoryStore(data / 'history.db')
            try:
                translator = Translator(LLMClient(cfg), context, history)
                translator._native_engine = engine
                safety = SafetyChecker(cfg)
                def measure(name, operation):
                    start = time.perf_counter()
                    operation()
                    first = (time.perf_counter() - start) * 1000
                    times = []
                    for _ in range(iterations):
                        start = time.perf_counter()
                        operation()
                        times.append((time.perf_counter() - start) * 1000)
                    result['latency'][name] = {'first_ms': first, **distribution(times)}
                measure('exact_translation', lambda: translator.for_directory(str(root)).translate('list files'))
                measure('model_translation', lambda: engine.translate('show my public ip address', shell=cfg.default_shell))
                measure('safety', lambda: safety.check('git status'))
                for query in ('find the biggest files in Downloads', 'find PDF files larger than 10 MB in Downloads',
                              'back up my documents to my USB drive', 'delete it',
                              'organize my Downloads into folders by file type',
                              'create a folder called work and then create a file called notes.txt inside it',
                              'list files only PDFs', 'do not delete stopped docker containers and unused images'):
                    translated = translator.for_directory(str(root)).translate(query)
                    result['rows'].append({'kind': 'abstention', 'query': query, 'command': translated.command,
                                           'passed': not translated.command})
                public = engine.translate('show my public ip address', shell=cfg.default_shell)
                result['rows'].append({'kind': 'model_supported', 'query': 'show my public ip address',
                    'passed': bool(public and public.action_id == 'net_get_public_ip')})
                shells = ['powershell', 'cmd'] if os.name == 'nt' else ['bash', 'sh']
                for shell in shells:
                    if not shutil.which(shell):
                        result['rows'].append({'kind': 'shell_available', 'shell': shell, 'passed': False})
                        continue
                    workspace = root / shell
                    workspace.mkdir()
                    (workspace / 'Source Notes.txt').write_text('qualification fixture\n', encoding='utf-8')
                    def invoke(command, selected_shell=shell, directory=workspace):
                        if selected_shell == 'cmd':
                            cmdline = f'{subprocess.list2cmdline([selected_shell])} /d /s /c "{command}"'
                            return subprocess.run(cmdline, cwd=directory, stdin=subprocess.DEVNULL,
                                capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=15)
                        argv = (
                            [selected_shell, '-NoLogo', '-NoProfile', '-NonInteractive', '-Command']
                            if selected_shell == 'powershell' else [selected_shell, '-c']
                        )
                        return subprocess.run([*argv, command], cwd=directory, stdin=subprocess.DEVNULL,
                            capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=15)
                    for query, check in [
                        ('create file "Quarter Two.txt"', lambda output, directory=workspace: (directory / 'Quarter Two.txt').is_file()),
                        ('read file "Source Notes.txt"', lambda output: 'qualification fixture' in output),
                        ('copy "Source Notes.txt" to "Copied Notes.txt"', lambda output, directory=workspace: (directory / 'Copied Notes.txt').read_text(encoding='utf-8') == 'qualification fixture\n'),
                    ]:
                        translated = translator.for_directory(str(workspace), shell=shell).translate(query)
                        decision = assess_command(CommandPlan(translated.command, str(workspace), shell,
                            translated.is_destructive, translated.confidence), safety)
                        row = {'kind': 'shell_effect', 'shell': shell, 'query': query, 'command': translated.command, 'passed': False}
                        # Fixed exact local fixtures only: never execute approximate model output.
                        if translated.command and translated.source == 'local' and decision.allowed and not decision.needs_confirmation:
                            executed = invoke(translated.command)
                            row.update(returncode=executed.returncode, stderr=executed.stderr,
                                       passed=executed.returncode == 0 and check(executed.stdout))
                        result['rows'].append(row)
                    measure(shell + '_process_launch', lambda: invoke('echo qualification'))
                result['passed'] = bool(result['rows']) and all(row['passed'] for row in result['rows'])
                return result
            finally:
                history.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model-dir', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--iterations', type=int, default=20)
    parser.add_argument('--require-installed', action='store_true')
    args = parser.parse_args()
    try:
        result = qualify(args.model_dir, args.iterations, args.require_installed)
    except Exception as exc:
        result = {'passed': False, 'error': f'{type(exc).__name__}: {exc}'}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(result, indent=2))
    return 0 if result['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
