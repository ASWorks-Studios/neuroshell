"""Exercise Python features through the actual compiled host in another cwd."""
import hashlib
import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def native_feature(tmp_path):
    configured = os.environ.get('NEUROSHELL_TEST_HOST')
    host = Path(configured) if configured else ROOT / 'build' / 'Release' / 'NeuroShell.exe'
    if not host.is_file() or (os.name != 'nt' and not configured):
        pytest.skip('Set NEUROSHELL_TEST_HOST to a compiled native executable')
    env = {**os.environ, 'NEUROSHELL_ROOT': str(ROOT), 'NEUROSHELL_PYTHON': sys.executable,
           'NEUROSHELL_DATA_DIR': str(tmp_path / 'state'), 'PYTHONPATH': str(tmp_path)}
    def invoke(feature, *args, input=''):
        return subprocess.run([str(host), '--feature', feature, *map(str, args)], cwd=tmp_path,
            env=env, input=input, capture_output=True, text=True, encoding='utf-8', timeout=25)
    return invoke


def test_native_feature_registry_excludes_callers_python_modules(tmp_path, native_feature):
    malicious = tmp_path / 'core'
    malicious.mkdir()
    (malicious / '__init__.py').write_text("raise RuntimeError('wrong project imported')")
    result = native_feature('list')
    assert result.returncode == 0, result.stderr
    data = json.loads(result.stdout)
    assert len(result.stdout.splitlines()) == 1
    assert data['protocol'] == 1
    assert {'read', 'inspect', 'download', 'run', 'delete'} <= set(data['features'])
    assert not {'scrape', 'harvest', 'rag'} & set(data['features'])


@pytest.mark.parametrize('feature', ['read', 'inspect'])
def test_native_reader_preserves_literal_unicode_filename_and_contents(tmp_path, native_feature, feature):
    target = tmp_path / "café नमस्ते;$(literal)%PATH%'s.md"
    target.write_text('Actual fixture content\n', encoding='utf-8')
    result = native_feature(feature, target.name)
    assert result.returncode == 0, result.stderr
    assert 'Actual fixture content' in result.stdout
    assert 'Sample Inspection' not in result.stdout and 'Production Profile' not in result.stdout


@pytest.mark.parametrize('feature', ['read', 'inspect'])
def test_native_missing_file_has_failure_status_and_no_demo(native_feature, feature):
    result = native_feature(feature, 'missing-file.md')
    assert result.returncode != 0
    assert 'Production Profile' not in result.stdout and 'Log event #' not in result.stdout


@pytest.mark.parametrize('feature', ['read', 'inspect'])
def test_native_empty_input_is_not_replaced_with_demo(native_feature, feature):
    result = native_feature(feature, '-')
    assert result.returncode == 0
    assert not result.stdout.strip()


@pytest.mark.parametrize('feature', ['read', 'inspect', 'download', 'delete', 'run', 'uninstall'])
def test_native_feature_help_is_available(native_feature, feature):
    result = native_feature(feature, '--help')
    assert result.returncode == 0, result.stdout + result.stderr
    assert 'usage' in (result.stdout + result.stderr).lower()


def test_native_code_runner_preserves_arguments_and_program_exit(tmp_path, native_feature):
    program = tmp_path / "program's café.py"
    program.write_text('import json,sys\nfrom pathlib import Path\n'
                       'Path("args.json").write_text(json.dumps(sys.argv[1:]))\nsys.exit(7)\n')
    arguments = ['two words', '$(literal)', '%PATH%', '; echo unexpected', '', "it's literal"]
    result = native_feature('run', program.name, *arguments)
    assert result.returncode == 7, result.stdout + result.stderr
    assert json.loads((tmp_path / 'args.json').read_text()) == arguments


def test_native_delete_dry_run_targets_callers_directory(tmp_path, native_feature):
    target = tmp_path / "keep;literal's.txt"
    target.write_text('keep me')
    result = native_feature('delete', '--dry-run', target.name)
    assert result.returncode == 0, result.stdout + result.stderr
    assert target.read_text() == 'keep me'
    assert target.name in result.stdout


def test_native_output_transforms_use_literal_paths_and_truthful_failures(tmp_path, native_feature):
    target = tmp_path / "a'b;$(literal).json"
    target.write_text('{"fixture": "café"}', encoding='utf-8')
    result = native_feature('json', target.name)
    assert result.returncode == 0 and json.loads(result.stdout) == {'fixture': 'café'}
    target.write_text('{invalid')
    result = native_feature('json', target.name)
    assert result.returncode != 0


def test_native_transform_receives_stdin(native_feature):
    result = native_feature('json', '-', input='{"stdin": "नमस्ते"}')
    assert result.returncode == 0, result.stdout + result.stderr
    assert json.loads(result.stdout) == {'stdin': 'नमस्ते'}


def test_native_runner_receives_program_stdin(tmp_path, native_feature):
    program = tmp_path / 'input.py'
    program.write_text('print("received:" + input())\n')
    result = native_feature('run', program.name, input='literal input\n')
    assert result.returncode == 0, result.stdout + result.stderr
    assert 'received:literal input' in result.stdout


@pytest.fixture
def native_http():
    payload = b'fixture download bytes'
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args): pass
        def do_HEAD(self): self.serve(False)
        def do_GET(self): self.serve(True)
        def serve(self, send_body):
            body = payload if self.path.startswith('/file') else b'<html><title>Fixture</title><p>Native scrape content</p></html>'
            if self.path == '/table':
                body = b'<table><tr><th>Name</th><th>Count</th></tr><tr><td>Fixture</td><td>12</td></tr></table>'
            self.send_response(500 if self.path == '/failure' else 200)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Content-Type', 'application/octet-stream' if self.path.startswith('/file') else 'text/html')
            self.end_headers()
            if send_body: self.wfile.write(body)
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try: yield f'http://127.0.0.1:{server.server_port}', payload
    finally:
        server.shutdown(); server.server_close(); thread.join(2)


def test_native_download_supports_url_query_and_expected_checksum(tmp_path, native_feature, native_http):
    base, payload = native_http
    destination = tmp_path / "download's café.bin"
    result = native_feature('download', base + '/file?a=1&b=2', str(destination),
                            '--sha256', hashlib.sha256(payload).hexdigest())
    assert result.returncode == 0, result.stdout + result.stderr
    assert destination.read_bytes() == payload
    result = native_feature('download', base + '/file', str(destination), '--sha256', '0' * 64)
    assert result.returncode != 0
    assert destination.read_bytes() == payload


@pytest.mark.parametrize('feature', ['scrape', 'harvest'])
def test_native_web_features_reject_instead_of_contacting_http(tmp_path, native_feature, native_http, feature):
    base, _ = native_http
    args = ['--dest', str(tmp_path / 'downloads'), '--no-download'] if feature == 'harvest' else []
    result = native_feature(feature, base + '/failure', *args)
    assert result.returncode == 2 and 'retired' in result.stderr


def test_native_retired_scrape_preserves_existing_export(tmp_path, native_feature, native_http):
    base, _ = native_http
    target = tmp_path / "scraped's.txt"
    target.write_bytes(b'existing data')
    result = native_feature('scrape', base + '/page', '--out', target.name)
    assert result.returncode == 2 and 'retired' in result.stderr
    assert target.read_bytes() == b'existing data'


def test_native_unknown_feature_is_an_error(native_feature):
    result = native_feature('nonexistent-feature')
    assert result.returncode == 2


def test_native_retired_harvest_preserves_existing_export(tmp_path, native_feature, native_http):
    base, _ = native_http
    urls = tmp_path / "batch's.urls"
    urls.write_text(base + '/table')
    target = tmp_path / 'tables.csv'
    target.write_bytes(b'existing export')
    result = native_feature('harvest', '--file', urls.name, '--no-download', '--dest', tmp_path / 'harvest', '--csv', target)
    assert result.returncode == 2 and 'retired' in result.stderr
    assert target.read_bytes() == b'existing export'
    assert not (tmp_path / 'harvest').exists()


def test_native_daemon_autostart_from_unrelated_directory(tmp_path):
    import tempfile
    import uuid
    import psutil
    configured = os.environ.get('NEUROSHELL_TEST_HOST')
    host = Path(configured) if configured else ROOT / 'build' / 'Release' / 'NeuroShell.exe'
    if not host.is_file() or (os.name != 'nt' and not configured):
        pytest.skip('Set NEUROSHELL_TEST_HOST to a compiled native executable')
    with tempfile.TemporaryDirectory(prefix='ns-ipc-') as endpoint_dir:
        endpoint = (r'\\.\pipe\ns-test-' + uuid.uuid4().hex if os.name == 'nt'
                    else str(Path(endpoint_dir) / 'ipc.sock'))
        env = {**os.environ, 'NEUROSHELL_ROOT': str(ROOT), 'NEUROSHELL_PYTHON': sys.executable,
               'NEUROSHELL_IPC_ENDPOINT': endpoint, 'NEUROSHELL_DATA_DIR': str(tmp_path / 'state'),
               'NEUROSHELL_TEST_MODE': '1', 'PYTHONPATH': str(tmp_path)}
        (tmp_path / 'unique-caller-needle.txt').write_text('fixture')
        def invoke(command, *arguments):
            argv = [command, *arguments] if command in {'--settings', '--session', '--check-scope'} else ['--slash', command]
            process = subprocess.Popen([str(host), *argv], cwd=tmp_path, env=env,
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding='utf-8')
            try:
                output, error = process.communicate(timeout=75)
                return subprocess.CompletedProcess(process.args, process.returncode, output, error)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
                # The fixture's finally block closes any daemon-owned pipe
                # handles before pytest reports the bounded timeout failure.
                raise
        try:
            result = invoke('/search unique-caller-needle')
            assert result.returncode == 0, result.stdout + result.stderr
            assert '.txt' in result.stdout and 'unique-caller-needle' in result.stdout
            result = invoke('/command-that-does-not-exist')
            assert result.returncode != 0
            result = invoke('/git status')
            assert result.returncode != 0, 'Git outside a repository must return a command error'
            initial = invoke('--settings')
            assert initial.returncode == 0, initial.stdout + initial.stderr
            assert 'native' in initial.stdout
            changed = invoke('--settings', 'native', 'neuroshell-coder-0.5b')
            assert changed.returncode == 0, changed.stdout + changed.stderr
            assert 'neuroshell-coder-0.5b' in changed.stdout
            readback = invoke('--settings')
            assert readback.returncode == 0 and 'neuroshell-coder-0.5b' in readback.stdout
            changed = invoke('/model second-provider-model')
            assert changed.returncode != 0
            assert 'neuroshell-coder-0.5b' in invoke('--settings').stdout
            changed = invoke('/config set llm.timeout 61')
            assert changed.returncode == 0, changed.stdout + changed.stderr
            persisted = (tmp_path / 'state' / 'config.toml').read_text()
            assert 'neuroshell-coder-0.5b' in persisted
            assert '[safety]' in persisted and '[executor]' in persisted
            rejected = invoke('/config set llm.temperature nan')
            assert rejected.returncode != 0, rejected.stdout + rejected.stderr
            rejected = invoke('--settings', 'native', 'unsupported-native-model')
            assert rejected.returncode != 0, rejected.stdout + rejected.stderr
            assert 'neuroshell-coder-0.5b' in invoke('--settings').stdout
            restored = invoke('--settings', 'native', 'neuroshell-coder-0.5b')
            assert restored.returncode == 0, restored.stdout + restored.stderr
            session = invoke('--session')
            assert session.returncode == 0 and 'standard' in session.stdout
            assert '10.0.0.0/8' not in session.stdout
            assert invoke('--session', 'cyber').returncode == 0
            assert 'cyber' in invoke('/mode').stdout
            assert invoke('--check-scope', 'nmap 198.51.100.8').returncode == 3
            changed = invoke('/scope set 192.0.2.0/24 2001:db8::/64 example.test')
            assert changed.returncode == 0, changed.stdout + changed.stderr
            assert '192.0.2.0/24' in invoke('--session').stdout
            assert invoke('--check-scope', 'nmap 192.0.2.8').returncode == 0
            assert invoke('--check-scope', 'nmap 192.0.2.0/16').returncode == 3
            assert invoke('--check-scope', 'curl https://[2001:db8::8]:443/a').returncode == 0
            invalid = invoke('/scope set 198.51.100.1 invalid/target')
            assert invalid.returncode != 0
            assert '192.0.2.0/24' in invoke('--session').stdout
            assert invoke('/scope clear').returncode == 0
            assert 'No targets authorized' in invoke('--session').stdout
            assert invoke('--check-scope', 'nmap 127.0.0.1').returncode == 3
            assert invoke('/scope reset').returncode == 0
            assert invoke('--check-scope', 'nmap 127.0.0.1').returncode == 0
            assert invoke('--session', 'standard').returncode == 0
        finally:
            # Only terminate processes carrying this test's unique endpoint.
            owned = []
            for process in psutil.process_iter(['name']):
                try:
                    if 'python' in (process.info['name'] or '').lower() and process.environ().get('NEUROSHELL_IPC_ENDPOINT') == endpoint:
                        owned.append(process)
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass
            for process in owned:
                try: process.terminate()
                except psutil.NoSuchProcess: pass
            _, alive = psutil.wait_procs(owned, timeout=5)
            for process in alive:
                try: process.kill()
                except psutil.NoSuchProcess: pass
            psutil.wait_procs(alive, timeout=5)


def test_native_waits_for_modules_after_daemon_answers_ping(tmp_path):
    import tempfile
    import uuid
    from types import SimpleNamespace
    from unittest.mock import Mock
    from config import Config
    from core.ipc_server import NamedPipeServer
    from core.runtime_settings import RuntimeSettings

    configured = os.environ.get('NEUROSHELL_TEST_HOST')
    host = Path(configured) if configured else ROOT / 'build/Release/NeuroShell.exe'
    if not host.is_file() or (os.name != 'nt' and not configured):
        pytest.skip('Set NEUROSHELL_TEST_HOST to a compiled native executable')
    checked = threading.Event()
    class ModulesReady(threading.Event):
        def is_set(self):
            checked.set()
            return super().is_set()
    ready = ModulesReady()
    config = Config()
    shell = SimpleNamespace(config=config, _modules_ready=ready, _load_error=None,
        runtime_settings=RuntimeSettings(config, Mock()), _wait_for_modules=lambda timeout: ready.is_set())
    with tempfile.TemporaryDirectory(prefix='ns-ready-') as endpoint_dir:
        endpoint = r'\\.\pipe\ns-ready-' + uuid.uuid4().hex if os.name == 'nt' else str(Path(endpoint_dir) / 'rpc.sock')
        server = NamedPipeServer(shell, pipe_name=endpoint if os.name == 'nt' else None,
                                 socket_path=Path(endpoint) if os.name != 'nt' else None)
        process = None
        try:
            server.start()
            process = subprocess.Popen([str(host), '--settings'], cwd=tmp_path,
                env={**os.environ, 'NEUROSHELL_IPC_ENDPOINT': endpoint},
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding='utf-8')
            assert checked.wait(10), 'Host never checked module readiness'
            assert process.poll() is None, 'Host must wait instead of issuing an early settings request'
            ready.set()
            output, error = process.communicate(timeout=10)
            assert process.returncode == 0, output + error
            assert 'native' in output
        finally:
            ready.set()
            if process is not None and process.poll() is None:
                process.kill()
                process.communicate(timeout=5)
            server.stop()


@pytest.mark.parametrize('feature', ['scrape', 'harvest', 'rag'])
def test_native_retired_feature_rejects_without_daemon_or_io(tmp_path, native_feature, feature):
    result = native_feature(feature, 'https://example.invalid', '--dest', str(tmp_path / 'out'))
    assert result.returncode == 2
    assert 'retired' in result.stdout + result.stderr
    assert not (tmp_path / 'out').exists()
    assert not (tmp_path / 'state').exists()
