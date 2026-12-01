"""Persistence, transaction and analytics contracts using real SQLite databases."""
import csv
import json
import sqlite3
import time
from dataclasses import replace

import pytest

from core.history import CommandRecord, HistoryStore


@pytest.fixture
def history(tmp_path):
    store = HistoryStore(tmp_path / 'history.db')
    yield store
    store.close()


@pytest.mark.parametrize('bad', [None, {}, 'text', [None], ['text'], [{'command': 123}],
    [{'command': 'valid'}, {'command': None}], [{'command': 'valid'}, {'stdout_preview': None}],
    [{'command': 'valid'}, {'duration_ms': 'not-a-number'}]])
def test_bad_import_is_atomic(history, tmp_path, bad):
    history.add_command(CommandRecord(command='existing'))
    source = tmp_path / 'import.json'
    source.write_text(json.dumps(bad), encoding='utf-8')
    with pytest.raises(ValueError):
        history.import_json(source)
    assert [row.command for row in history.get_recent()] == ['existing']


def test_import_database_error_rolls_back_all_rows(history, tmp_path, monkeypatch):
    source = tmp_path / 'import.json'
    source.write_text(json.dumps([{'command': 'one'}, {'command': 'two'}]))
    history._conn.execute("CREATE TRIGGER reject_two BEFORE INSERT ON commands WHEN NEW.command = 'two' BEGIN SELECT RAISE(ABORT, 'fixture failure'); END")
    with pytest.raises(sqlite3.IntegrityError, match='fixture failure'):
        history.import_json(source)
    assert history.get_recent() == []
    assert history.search_commands('one') == []


def test_import_round_trip_preserves_command_metadata(history, tmp_path):
    record = CommandRecord(command='echo "Quarter  Two"', exit_code=7, stdout_preview='café', stderr_preview='error',
        cwd='/workspace', shell='bash', duration_ms=15.5, timestamp=1234567890, session_id='session', intent='shell',
        source='local', context_hash='hash', was_ai_translated=True, original_nl='say café', tags='project,fixture',
        resources_json='{"memory": 17}', pid=123)
    history.add_command(record)
    source = tmp_path / 'history.json'
    history.export_json(source)
    other = HistoryStore(tmp_path / 'other.db')
    try:
        assert other.import_json(source) == 1
        restored = replace(other.get_recent()[0], id=0)
        assert restored == record
        assert other.search_commands('café')[0].original_nl == 'say café'
    finally:
        other.close()


def test_tag_updates_full_text_search_even_when_other_rows_already_match(history):
    first = history.add_command(CommandRecord(command='echo first', tags='release'))
    second = history.add_command(CommandRecord(command='echo second'))
    history.tag_command(second, 'release')
    history.tag_command(second, 'release')
    assert {row.id for row in history.search_commands('release')} == {first, second}
    assert history.get_recent()[0].tags == 'release'
    history.tag_command(999999, 'unused')


def test_analytics_and_sessions_report_observed_counts(history):
    history.start_session('fixture', '/project', 'python')
    for code, duration in [(0, 100), (7, 200), (0, 300)]:
        history.add_command(CommandRecord(command='echo run', exit_code=code, stderr_preview='failure' if code else '',
            duration_ms=duration, cwd='/project', session_id='fixture', was_ai_translated=True))
    history.end_session('fixture')
    stats = history.get_analytics()
    assert stats['total_commands'] == 3 and stats['error_count'] == 1
    assert stats['success_rate'] == 66.7
    assert stats['duration']['avg_ms'] == 200
    assert history.get_frequent() == [('echo run', 3)]
    assert len(history.get_by_directory('/project')) == 3
    assert history.get_failure_patterns()[0]['occurrences'] == 1
    assert history.get_productivity_metrics()['days'][0]['successes'] == 2
    session = history.get_session_history()[0]
    assert session['command_count'] == 3 and session['error_count'] == 1
    assert session['end_time'] >= session['start_time']


def test_empty_analytics_and_exports(history, tmp_path):
    assert history.get_analytics()['total_commands'] == 0
    assert history.get_feedback_stats()['total'] == 0
    assert history.get_productivity_metrics()['days'] == []
    assert history.export_text(tmp_path / 'history.txt') == 0
    assert history.export_csv(tmp_path / 'history.csv') == 0


def test_fixes_gain_confidence_only_from_success(history):
    history.store_fix('missing', 'missing package alpha', 'pip install alpha')
    history.store_fix('missing', 'missing package alpha', 'pip install alpha')
    assert history.find_fix('missing')['success_count'] == 2
    assert history.find_fix_fuzzy('missing package')[0]['fix_command'] == 'pip install alpha'
    assert history.find_fix_fuzzy('a an') == []
    history.mark_fix_failed('missing', 'pip install alpha')
    history.mark_fix_failed('missing', 'pip install alpha')
    assert history.find_fix('missing') is None
    assert history.find_fix_fuzzy('missing package') == []
    assert history.get_all_fixes()[0]['failure_count'] == 2


def test_aliases_and_feedback_persist(history):
    history.set_alias('fixture', 'echo first')
    assert history.get_alias('fixture') == 'echo first'
    history.set_alias('fixture', 'echo second')
    assert history.list_aliases()[0]['use_count'] == 1
    assert history.remove_alias('fixture') and not history.remove_alias('fixture')
    assert history.get_alias('fixture') is None
    for signal in ['accepted', 'rejected', 'corrected']:
        history.store_feedback('translation', 'input', 'echo result', signal, 'echo corrected')
    assert history.get_feedback_stats()['total'] == 3


def test_exports_and_retention_leave_recent_searchable(history, tmp_path):
    history.add_command(CommandRecord(command='echo old', timestamp=time.time() - 100 * 86400))
    history.add_command(CommandRecord(command='echo recent', stdout_preview='a' * 2000))
    assert len(history.get_recent()[0].stdout_preview) == history.MAX_PREVIEW_LENGTH
    assert history.export_csv(tmp_path / 'out.csv') == 2
    with (tmp_path / 'out.csv').open(encoding='utf-8', newline='') as stream:
        assert len(list(csv.DictReader(stream))) == 2
    assert history.export_text(tmp_path / 'out.txt', limit=1) == 1
    assert 'echo recent' in (tmp_path / 'out.txt').read_text(encoding='utf-8')
    assert history.cleanup(retention_days=90) == 1
    assert history.search_commands('old') == []
    assert history.search_commands('recent')[0].command == 'echo recent'
    assert history.get_db_stats()['tables']['commands'] == 1


def test_owner_shutdown_closes_connections_created_by_workers(history):
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=1) as pool:
        connection = pool.submit(history._get_conn).result()
        pool.submit(history.add_command, CommandRecord(command='from worker')).result()
    history.close()
    with pytest.raises(sqlite3.ProgrammingError, match='closed'):
        connection.execute('SELECT 1')
    history.db_path.unlink()


