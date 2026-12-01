"""Use a local HTTP server to verify downloads, retries, and filesystem effects."""
import hashlib
import os
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

from operations.downloader import UniversalDownloader


@pytest.fixture
def http_source():
    state = SimpleNamespace(body=b'new fixture payload', etag='"version-1"', truncate=False,
        ignore_range=False, wrong_range=False, disposition='attachment; filename="payload.bin"',
        requests=[], head_status=200, advertise_length=True, get_status=200,
        content_range=None, length_override=None, change_on_get={}, encoding=None,
        entered=threading.Event(), release=threading.Event(), block_get=False, redirect_to=None)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_HEAD(self):
            state.requests.append(('HEAD', dict(self.headers)))
            if self.redirect():
                return
            self.send_response(state.head_status)
            self.headers_for(len(state.body))
            self.end_headers()

        def redirect(self):
            if self.path == '/payload.bin' and state.redirect_to:
                self.send_response(302)
                self.send_header('Location', state.redirect_to)
                self.end_headers()
                return True
            return False

        def headers_for(self, length):
            if state.advertise_length:
                self.send_header('Content-Length', state.length_override or str(length))
            self.send_header('Accept-Ranges', 'bytes')
            self.send_header('Content-Disposition', state.disposition)
            if state.etag:
                self.send_header('ETag', state.etag)
            if state.encoding:
                self.send_header('Content-Encoding', state.encoding)

        def do_GET(self):
            state.requests.append(('GET', dict(self.headers)))
            if self.redirect():
                return
            for key, value in state.change_on_get.items():
                setattr(state, key, value)
            start = 0
            if self.headers.get('Range') and not state.ignore_range:
                start = int(self.headers['Range'].split('=')[1].split('-')[0])
                self.send_response(206)
                reported = start + 1 if state.wrong_range else start
                self.send_header('Content-Range', state.content_range or f'bytes {reported}-{len(state.body)-1}/{len(state.body)}')
            else:
                self.send_response(state.get_status)
            body = state.body[start:]
            self.headers_for(len(body))
            self.end_headers()
            if state.truncate:
                body = body[:max(1, len(body)//2)]
            state.entered.set()
            if state.block_get:
                state.release.wait(20)
            self.wfile.write(body)
            self.close_connection = True

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        yield state, f'http://127.0.0.1:{server.server_port}/payload.bin'
    finally:
        state.release.set()
        server.shutdown()
        server.server_close()
        worker.join(2)


def test_same_size_existing_file_is_not_assumed_to_be_the_download(tmp_path, http_source):
    state, url = http_source
    target = tmp_path / 'payload.bin'
    target.write_bytes(b'X' * len(state.body))
    result = UniversalDownloader(tmp_path).download(url, show_progress=False)
    assert result.success, result.error_message
    assert target.read_bytes() == state.body
    assert result.sha256 == hashlib.sha256(state.body).hexdigest()


@pytest.mark.parametrize('existing', [True, False])
def test_truncated_transfer_never_publishes_or_overwrites_file(tmp_path, http_source, existing):
    state, url = http_source
    state.truncate = True
    target = tmp_path / 'payload.bin'
    if existing:
        target.write_bytes(b'original user data')
    result = UniversalDownloader(tmp_path).download(url, show_progress=False)
    assert not result.success
    assert (target.read_bytes() if target.exists() else None) == (b'original user data' if existing else None)


@pytest.mark.parametrize('ignore_range,change_version', [(False, False), (True, False), (False, True)])
def test_retry_resumes_only_verified_representation(tmp_path, http_source, ignore_range, change_version):
    state, url = http_source
    downloader = UniversalDownloader(tmp_path)
    state.truncate = True
    failed = downloader.download(url, show_progress=False)
    assert not failed.success
    state.truncate = False
    state.ignore_range = ignore_range
    if change_version:
        state.etag = '"version-2"'
        state.body = b'brand new replacement'
    state.requests.clear()
    result = downloader.download(url, show_progress=False)
    assert result.success, result.error_message
    assert result.destination.read_bytes() == state.body
    assert result.sha256 == hashlib.sha256(state.body).hexdigest()
    gets = [headers for method, headers in state.requests if method == 'GET']
    assert len(gets) == 1
    assert ('Range' in gets[0]) is (not change_version)
    if not change_version:
        assert gets[0]['If-Range'] == '"version-1"'
    assert result.resumed is (not ignore_range and not change_version)


def test_invalid_content_range_is_rejected(tmp_path, http_source):
    state, url = http_source
    downloader = UniversalDownloader(tmp_path)
    state.truncate = True
    assert not downloader.download(url, show_progress=False).success
    state.truncate = False
    state.wrong_range = True
    result = downloader.download(url, show_progress=False)
    assert not result.success and 'range' in result.error_message.lower()
    assert not (tmp_path / 'payload.bin').exists()


@pytest.mark.parametrize('filename', ['../outside.bin', '..\\outside.bin', 'absolute_forward', 'absolute_backslash'])
def test_server_filename_is_confined_to_destination(tmp_path, http_source, filename):
    state, url = http_source
    if filename.startswith('absolute_'):
        backslash = filename == 'absolute_backslash'
        filename = str(tmp_path / 'outside.bin').replace('\\', '/')
        if backslash:
            filename = filename.replace('/', '\\')
    state.disposition = f'attachment; filename="{filename}"'
    directory = tmp_path / 'downloads'
    result = UniversalDownloader(directory).download(url, show_progress=False)
    assert result.success, result.error_message
    assert result.destination.parent == directory
    assert result.destination.read_bytes() == state.body
    assert not (tmp_path / 'outside.bin').exists()


@pytest.mark.parametrize('filename', ['../outside.bin', 'a/b', 'a\\b', 'name:stream', 'NUL', '.', 'name.'])
def test_custom_filename_is_not_a_second_destination_path(tmp_path, http_source, filename):
    state, url = http_source
    result = UniversalDownloader(tmp_path / 'downloads').download(url, custom_filename=filename, show_progress=False)
    assert not result.success
    assert not (tmp_path / 'outside.bin').exists()


@pytest.mark.parametrize('correct', [True, False])
def test_expected_digest_controls_publication(tmp_path, http_source, correct):
    state, url = http_source
    target = tmp_path / 'payload.bin'
    target.write_bytes(b'original file')
    expected = hashlib.sha256(state.body).hexdigest() if correct else '0' * 64
    result = UniversalDownloader(tmp_path).download(url, show_progress=False, expected_sha256=expected)
    assert result.success is correct
    assert target.read_bytes() == (state.body if correct else b'original file')
    if not correct:
        assert 'SHA-256' in result.error_message


@pytest.mark.parametrize('head_status', [405, 501])
def test_server_without_head_still_downloads(tmp_path, http_source, head_status):
    state, url = http_source
    state.head_status = head_status
    result = UniversalDownloader(tmp_path).download(url, show_progress=False)
    assert result.success, result.error_message
    assert result.destination.read_bytes() == state.body


def test_unknown_length_response_streams_to_completion(tmp_path, http_source):
    state, url = http_source
    state.advertise_length = False
    result = UniversalDownloader(tmp_path).download(url, show_progress=False)
    assert result.success and result.total_bytes == len(state.body)
    assert result.destination.read_bytes() == state.body


@pytest.mark.parametrize('etag,resume', [('', True), ('W/"weak"', True), ('"version-1"', False)])
def test_unverifiable_or_disabled_resume_restarts(tmp_path, http_source, etag, resume):
    state, url = http_source
    state.etag = etag
    state.truncate = True
    downloader = UniversalDownloader(tmp_path)
    assert not downloader.download(url, show_progress=False).success
    state.truncate = False
    state.requests.clear()
    result = downloader.download(url, show_progress=False, resume=resume)
    assert result.success and not result.resumed
    assert result.destination.read_bytes() == state.body
    assert not any('Range' in headers for _, headers in state.requests)


@pytest.mark.parametrize('damage', ['part', 'metadata', 'metadata_type', 'url'])
def test_damaged_or_unrelated_resume_state_is_not_reused(tmp_path, http_source, damage):
    state, url = http_source
    state.truncate = True
    downloader = UniversalDownloader(tmp_path)
    assert not downloader.download(url, show_progress=False).success
    if damage == 'part':
        partial = next(tmp_path.glob('*.part'))
        partial.write_bytes(b'X' * partial.stat().st_size)
    elif damage.startswith('metadata'):
        next(tmp_path.glob('*.json')).write_text('[]' if damage == 'metadata_type' else 'broken')
    else:
        url += '?different=resource'
    state.truncate = False
    state.requests.clear()
    result = downloader.download(url, show_progress=False)
    assert result.success and not result.resumed
    assert result.destination.read_bytes() == state.body
    assert not any('Range' in headers for _, headers in state.requests)


@pytest.mark.parametrize('content_range', ['bytes 9-17/19', 'bytes 9-18/*', 'bytes 9-20/21', 'garbage'])
def test_resume_rejects_inconsistent_range_boundaries(tmp_path, http_source, content_range):
    state, url = http_source
    state.truncate = True
    downloader = UniversalDownloader(tmp_path)
    assert not downloader.download(url, show_progress=False).success
    state.truncate = False
    state.content_range = content_range
    result = downloader.download(url, show_progress=False)
    assert not result.success and 'range' in result.error_message.lower()
    assert not (tmp_path / 'payload.bin').exists()


def test_resume_rejects_etag_changed_after_head(tmp_path, http_source):
    state, url = http_source
    downloader = UniversalDownloader(tmp_path)
    state.truncate = True
    assert not downloader.download(url, show_progress=False).success
    state.truncate = False
    state.change_on_get = {'etag': '"changed-after-head"'}
    result = downloader.download(url, show_progress=False)
    assert not result.success
    assert not (tmp_path / 'payload.bin').exists()


def test_full_get_is_authoritative_when_head_is_stale(tmp_path, http_source):
    state, url = http_source
    state.change_on_get = {'body': b'a different, longer representation', 'etag': '"new"'}
    result = UniversalDownloader(tmp_path).download(url, show_progress=False)
    assert result.success, result.error_message
    assert result.destination.read_bytes() == state.body


@pytest.mark.parametrize('field,value', [('head_status', 403), ('get_status', 500), ('get_status', 204),
    ('get_status', 206), ('length_override', '-1'), ('length_override', 'bad'), ('encoding', 'gzip')])
def test_protocol_errors_preserve_existing_file(tmp_path, http_source, field, value):
    state, url = http_source
    setattr(state, field, value)
    target = tmp_path / 'payload.bin'
    target.write_bytes(b'keep this')
    result = UniversalDownloader(tmp_path).download(url, show_progress=False)
    assert not result.success
    assert target.read_bytes() == b'keep this'


@pytest.mark.parametrize('value', ['', 'f' * 63, 'g' * 64, 42])
def test_invalid_digest_is_rejected_before_request(tmp_path, http_source, value):
    state, url = http_source
    result = UniversalDownloader(tmp_path).download(url, expected_sha256=value, show_progress=False)
    assert not result.success and 'SHA-256' in result.error_message
    assert not state.requests


def test_checksum_cannot_be_silently_ignored_for_install_target(tmp_path, monkeypatch):
    monkeypatch.setattr(UniversalDownloader, '_download_application', lambda *args: pytest.fail('must not install'))
    result = UniversalDownloader(tmp_path).download('example-app', expected_sha256='a' * 64)
    assert not result.success


@pytest.mark.parametrize('body', [b'', b'a' * 150_000], ids=['empty', 'multichunk'])
def test_empty_and_multichunk_downloads_with_uppercase_digest(tmp_path, http_source, body, capsys):
    state, url = http_source
    state.body = body
    result = UniversalDownloader(tmp_path).download(url, expected_sha256=hashlib.sha256(body).hexdigest().upper())
    assert result.success, result.error_message
    assert result.destination.read_bytes() == body
    assert result.total_bytes == len(body)
    assert 'Downloading:' in capsys.readouterr().out
    assert not list(tmp_path.glob('*.part')) and not list(tmp_path.glob('*.json'))


def test_failed_publication_preserves_file_and_allows_retry(tmp_path, http_source, monkeypatch):
    state, url = http_source
    target = tmp_path / 'payload.bin'
    target.write_bytes(b'keep me')
    downloader = UniversalDownloader(tmp_path)
    with monkeypatch.context() as patcher:
        def fail_replace(*args):
            raise PermissionError('destination in use')
        patcher.setattr('operations.downloader.os.replace', fail_replace)
        result = downloader.download(url, show_progress=False)
    assert not result.success and 'destination in use' in result.error_message
    assert target.read_bytes() == b'keep me'
    assert downloader.download(url, show_progress=False).success
    assert target.read_bytes() == state.body


@pytest.mark.parametrize('suffix', ['.part', '.json', '.lock'])
@pytest.mark.parametrize('link_kind', ['symlink', 'hardlink'])
def test_linked_state_cannot_modify_an_unrelated_file(tmp_path, http_source, suffix, link_kind):
    state, url = http_source
    downloader = UniversalDownloader(tmp_path)
    state.truncate = True
    assert not downloader.download(url, show_progress=False).success
    sidecar = next(tmp_path.glob('*' + suffix))
    sidecar.unlink()
    protected = tmp_path / 'protected.txt'
    protected.write_bytes(b'important existing data')
    try:
        if link_kind == 'symlink':
            sidecar.symlink_to(protected)
        else:
            os.link(protected, sidecar)
    except OSError:
        pytest.skip('link creation unavailable')
    state.truncate = False
    result = downloader.download(url, show_progress=False)
    assert not result.success
    assert protected.read_bytes() == b'important existing data'
    assert not (tmp_path / 'payload.bin').exists()


def test_concurrent_process_cannot_corrupt_active_transfer(tmp_path, http_source):
    state, url = http_source
    state.block_get = True
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(UniversalDownloader(tmp_path).download, url, show_progress=False)
        try:
            assert state.entered.wait(5)
            probe = subprocess.run([sys.executable, '-c',
                'import sys; from operations.downloader import UniversalDownloader; '
                'r=UniversalDownloader(sys.argv[1]).download(sys.argv[2],show_progress=False); '
                'print(r.error_message); sys.exit(1 if r.success else 0)', str(tmp_path), url],
                cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, timeout=15)
            assert probe.returncode == 0, probe.stderr
            assert 'Another download' in probe.stdout
        finally:
            state.release.set()
        result = first.result(timeout=5)
    assert result.success, result.error_message
    assert result.destination.read_bytes() == state.body


def test_explicit_destination_remains_supported(tmp_path, http_source):
    state, url = http_source
    destination = tmp_path / 'nested' / 'my-file.bin'
    result = UniversalDownloader(tmp_path).download(url, destination=destination, show_progress=False)
    assert result.success and result.destination == destination
    assert destination.read_bytes() == state.body


@pytest.mark.parametrize('disposition,name', [
    ('attachment; filename="report;final.csv"', 'report;final.csv'),
    ("attachment; filename*=UTF-8''caf%C3%A9.pdf", 'café.pdf'),
    ('attachment; filename="NUL"', 'payload.bin'),
    ('attachment; filename="name:stream"', 'payload.bin'),
])
def test_header_filename_parsing_is_portable(tmp_path, http_source, disposition, name):
    state, url = http_source
    state.disposition = disposition
    result = UniversalDownloader(tmp_path).download(url, show_progress=False)
    assert result.success, result.error_message
    assert result.destination.name == name
    assert result.destination.read_bytes() == state.body


def test_head_unsupported_uses_get_filename_without_duplicate_transfer(tmp_path, http_source):
    state, url = http_source
    state.head_status = 405
    state.disposition = 'attachment; filename="actual-report.pdf"'
    result = UniversalDownloader(tmp_path).download(url, show_progress=False)
    assert result.success, result.error_message
    assert result.destination.name == 'actual-report.pdf'
    assert [method for method, _ in state.requests] == ['HEAD', 'GET']


def test_redirected_resources_cannot_share_partial_bytes_just_because_etags_match(tmp_path, http_source):
    state, url = http_source
    state.redirect_to = '/version-one'
    state.truncate = True
    downloader = UniversalDownloader(tmp_path)
    assert not downloader.download(url, show_progress=False).success
    state.redirect_to = '/version-two'
    state.truncate = False
    state.body = b'X' * len(state.body)
    result = downloader.download(url, show_progress=False)
    assert result.success and not result.resumed
    assert result.destination.read_bytes() == state.body
