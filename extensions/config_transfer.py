"""Bounded local transfer with review, backups and per-file atomic publication."""
import hashlib
import json
import math
import os
import platform
import stat
import tempfile
import threading
import time
import uuid
from pathlib import Path

MAX_BYTES = 2 * 1024 * 1024
MAX_ENTRIES = 10000
FILES = frozenset({'aliases.json', 'snippets.json', 'theme.json', 'corrections.json', 'memory/session_memory.json'})
_LOCK = threading.RLock()


class TransferError(ValueError):
    pass


def _pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            raise TransferError('Duplicate JSON keys are not allowed')
        result[key] = value
    return result


def _json(raw):
    def invalid_constant(value):
        raise TransferError('Non-finite JSON number')
    try:
        return json.loads(raw.decode('utf-8-sig'), object_pairs_hook=_pairs, parse_constant=invalid_constant)
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise TransferError(f'Invalid transfer JSON: {exc}') from exc


def _safe(path):
    for part in [*reversed(path.parents), path]:
        try:
            info = part.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
            raise TransferError('Linked/reparse configuration paths are not supported')
        if part != path and not stat.S_ISDIR(info.st_mode):
            raise TransferError('Configuration parent is not a directory')
        if part == path and stat.S_ISREG(info.st_mode) and info.st_nlink > 1:
            raise TransferError('Hard-linked configuration files are not supported')


def _read(path):
    _safe(path)
    try:
        info = path.stat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
        raise TransferError('Expected a regular JSON file no larger than 2 MiB')
    fd = os.open(path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_BINARY', 0))
    with os.fdopen(fd, 'rb') as stream:
        opened = os.fstat(stream.fileno())
        if (opened.st_dev, opened.st_ino) != (info.st_dev, info.st_ino):
            raise TransferError('File changed while opening')
        data = stream.read(MAX_BYTES + 1)
    _safe(path)
    if len(data) > MAX_BYTES:
        raise TransferError('JSON file exceeds 2 MiB')
    return data


def _encode(value):
    raw = json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False).encode('utf-8')
    if len(raw) > MAX_BYTES:
        raise TransferError('Result exceeds 2 MiB')
    return raw


def _text(value, *, empty=True):
    return (isinstance(value, str) and (empty or bool(value)) and len(value) <= 65536
            and not any(ord(c) < 32 and c not in '\t\n\r' for c in value))


def _validate(name, value):
    if not isinstance(value, dict) or len(value) > MAX_ENTRIES:
        raise TransferError(f'{name}: expected a bounded JSON object')
    if name == 'theme.json':
        if set(value) - {'current', 'custom'} or not _text(value.get('current'), empty=False) or not isinstance(value.get('custom'), dict):
            raise TransferError('Invalid theme structure')
        if len(value['custom']) > MAX_ENTRIES:
            raise TransferError('Too many custom themes')
        for key, colors in value['custom'].items():
            if not _text(key, empty=False) or not isinstance(colors, dict) or not all(_text(k) and _text(v) for k, v in colors.items()):
                raise TransferError('Invalid custom theme')
        return value
    result = {}
    for key, entry in value.items():
        if not _text(key, empty=False):
            raise TransferError(f'{name}: invalid entry key')
        if name == 'corrections.json':
            if not _text(entry):
                raise TransferError('Corrections must map text to text')
            result[key] = entry
            continue
        if name == 'aliases.json' and isinstance(entry, str):
            entry = {'name': key, 'command': entry, 'description': '', 'usage_count': 0}
        if name == 'aliases.json' and isinstance(entry, dict) and 'name' not in entry:
            entry = {'name': key, **entry}
        fields = ({'name', 'command', 'description', 'usage_count'} if name == 'aliases.json' else
                  {'name', 'command', 'description', 'tags', 'created_at', 'use_count'} if name == 'snippets.json' else
                  {'input_text', 'command', 'success', 'timestamp', 'duration_ms', 'context', 'frequency', 'tags'})
        if not isinstance(entry, dict) or set(entry) - fields or not _text(entry.get('command'), empty=False):
            raise TransferError(f'{name}: invalid entry structure')
        if name in {'aliases.json', 'snippets.json'} and entry.get('name') != key:
            raise TransferError(f'{name}: entry name must match its key')
        if name == 'memory/session_memory.json' and (not _text(entry.get('input_text')) or
                type(entry.get('success')) is not bool or 'timestamp' not in entry):
            raise TransferError('Invalid session memory structure')
        for field in ('description', 'context'):
            if field in entry and not _text(entry[field]):
                raise TransferError(f'{name}: invalid text')
        if 'tags' in entry and (not isinstance(entry['tags'], list) or len(entry['tags']) > 1000 or not all(_text(t) for t in entry['tags'])):
            raise TransferError(f'{name}: invalid tags')
        for field in ('usage_count', 'use_count', 'frequency'):
            if field in entry and (type(entry[field]) is not int or entry[field] < 0):
                raise TransferError(f'{name}: invalid counter')
        for field in ('timestamp', 'created_at', 'duration_ms'):
            if field in entry and (type(entry[field]) not in {int, float} or not math.isfinite(entry[field]) or entry[field] < 0):
                raise TransferError(f'{name}: invalid number')
        result[key] = entry
    return result


def _atomic(path, payload, expected):
    _safe(path)
    if _read(path) != expected:
        raise TransferError('Destination changed since review')
    path.parent.mkdir(parents=True, exist_ok=True)
    _safe(path)
    fd, temp = tempfile.mkstemp(prefix='.transfer-', suffix='.tmp', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        _safe(path)
        if _read(path) != expected:
            raise TransferError('Destination changed during transfer')
        if expected is None:
            os.link(temp, path)  # No-clobber publication of previously absent files.
        else:
            os.replace(temp, path)
    finally:
        Path(temp).unlink(missing_ok=True)


class MachineSync:
    """Explicit file transfer. No cloud, command execution, policy or credential import."""
    ALLOWED_SYNC_FILES = FILES

    def __init__(self, config_dir=None):
        self.config_dir = Path(os.path.abspath(config_dir or Path.home() / '.neuroshell'))
        self._review = None

    def _prepare(self, sync_path):
        _safe(self.config_dir)
        source = Path(os.path.abspath(sync_path))
        raw = _read(source)
        if raw is None:
            raise TransferError('Import file does not exist')
        bundle = _json(raw)
        if not isinstance(bundle, dict) or not isinstance(bundle.get('data'), dict):
            raise TransferError('Expected a transfer object with a data object')
        if type(bundle.get('schema', 1)) is not int or bundle.get('schema', 1) not in (1, 2):
            raise TransferError('Unsupported transfer schema')
        if not _text(bundle.get('machine', 'unknown')) or len(bundle['data']) > 128:
            raise TransferError('Invalid transfer metadata')
        entries, skipped = {}, []
        for name, value in bundle['data'].items():
            canonical = 'memory/session_memory.json' if name == 'session_memory.json' else name
            if canonical not in FILES:
                skipped.append(json.dumps(name, ensure_ascii=True)[1:-1])
                continue
            if canonical in entries:
                raise TransferError('Duplicate canonical configuration file')
            entries[canonical] = _validate(canonical, value)
        files = []
        fingerprint = hashlib.sha256(str(self.config_dir).encode() + b'\0' + str(source).encode() + b'\0' + raw)
        for name, incoming in sorted(entries.items()):
            old = _read(self.config_dir / name)
            local = _validate(name, _json(old)) if old is not None else {}
            merged = {**local, **incoming}
            if name == 'theme.json' and local:
                merged['custom'] = {**local['custom'], **incoming['custom']}
            payload = _encode(_validate(name, merged))
            files.append((name, old, payload))
            fingerprint.update(name.encode() + (b'absent' if old is None else hashlib.sha256(old).digest()))
        return files, fingerprint.hexdigest(), bundle.get('machine', 'unknown'), skipped

    def preview_import(self, sync_path):
        with _LOCK:
            self._review = None
            try:
                files, fingerprint, machine, skipped = self._prepare(sync_path)
                token = uuid.uuid4().hex
                self._review = (token, time.monotonic(), fingerprint)
                return {'token': token, 'from_machine': machine, 'skipped': skipped,
                        'files': {name: {'action': 'created' if old is None else 'merged',
                                        'sha256': hashlib.sha256(payload).hexdigest(),
                                        'entries': len(_json(payload)),
                                        'before': _json(old) if old is not None else None,
                                        'after': _json(payload)} for name, old, payload in files},
                        'warning': 'Imports can change command aliases, snippets and memory. Review the bundle; commands are not executed.'}
            except (OSError, ValueError, RecursionError, OverflowError) as exc:
                return {'error': str(exc), 'files': {}}

    def cancel_import(self, token=None):
        with _LOCK:
            if token is None or self._review and token == self._review[0]:
                self._review = None

    def import_config(self, sync_path, expected_token=None):
        with _LOCK:
            review, self._review = self._review, None
            applied, imported, backup = [], {}, None
            try:
                if not review or expected_token != review[0] or time.monotonic() - review[1] > 300:
                    raise TransferError('Preview and confirm this import first (review expires after 5 minutes)')
                files, fingerprint, machine, skipped = self._prepare(sync_path)
                if fingerprint != review[2]:
                    raise TransferError('Source or destination changed since review; preview again')
                if not files:
                    return {'imported': {}, 'skipped': skipped, 'from_machine': machine, 'restart_required': False}
                backup = self.config_dir / 'transfer_backups' / uuid.uuid4().hex
                originals = {name: old is not None for name, old, _ in files}
                # Backup can be larger than one config file; stage each original separately.
                for name, old, _ in files:
                    if old is not None:
                        _atomic(backup / name, old, None)
                _atomic(backup / 'manifest.json', _encode({'format': 1, 'files': {n: {'existed': v} for n, v in originals.items()}}), None)
                for name, old, payload in files:
                    _atomic(self.config_dir / name, payload, old)
                    applied.append((name, old, payload))
                    imported[name] = 'created' if old is None else 'merged'
                return {'imported': imported, 'skipped': skipped, 'from_machine': machine,
                        'backup': str(backup), 'restart_required': True}
            except (OSError, ValueError, RecursionError, OverflowError) as exc:
                rollback_errors = []
                for name, old, payload in reversed(applied):
                    try:
                        path = self.config_dir / name
                        if old is None:
                            if _read(path) != payload:
                                raise TransferError('File changed during rollback')
                            path.unlink()
                        else:
                            _atomic(path, old, payload)
                        imported.pop(name, None)
                    except (OSError, ValueError) as rollback:
                        rollback_errors.append(f'{name}: {rollback}')
                return {'error': str(exc), 'imported': imported, 'rolled_back': not rollback_errors,
                        'rollback_errors': rollback_errors, 'backup': str(backup) if backup else None}

    def export_config(self, output_path=None):
        with _LOCK:
            _safe(self.config_dir)
            data = {}
            for name in sorted(FILES):
                raw = _read(self.config_dir / name)
                if raw is not None:
                    data[name] = _validate(name, _json(raw))
            target = Path(os.path.abspath(output_path or self.config_dir / 'neuroshell_sync.json'))
            if target in {self.config_dir / name for name in FILES}:
                raise TransferError('Export cannot overwrite active configuration')
            payload = _encode({'schema': 2, 'exported_at': time.time(), 'machine': platform.node(), 'data': data})
            if _read(target) is not None:
                raise TransferError('Export destination exists; choose a new file')
            _atomic(target, payload, None)
            return target
