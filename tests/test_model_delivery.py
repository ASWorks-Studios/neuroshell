import threading
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from intelligence.model_artifacts import REQUIRED, validate_manifest, write_manifest
from intelligence.native_engine import NativeEngine
from scripts.train.build_local_vectors_db import build_index
from scripts.train.training_contract import split_records


def test_manifest_binds_every_runtime_file(tmp_path):
    for name in REQUIRED:
        (tmp_path/name).write_bytes(name.encode())
    write_manifest(tmp_path, provenance='test')
    validate_manifest(tmp_path)
    (tmp_path/'vocab.txt').write_text('changed', encoding='utf-8')
    with pytest.raises(ValueError, match='vocab'):
        validate_manifest(tmp_path)
    engine = NativeEngine(tmp_path)
    assert not engine.get_status()['ready']
    assert 'Artifacts:' in engine.get_status()['load_errors'][0]


def test_failed_index_build_preserves_original(tmp_path):
    output = tmp_path/'index.db'
    output.write_bytes(b'existing-index')
    engine = SimpleNamespace(_normalize_query_for_embedding=lambda q: q, _compute_embedding=lambda q: None)
    with pytest.raises(ValueError, match='Encoding failed'):
        build_index(engine, [{'action_id':'test', 'canonical_nl':'test'}], output)
    assert output.read_bytes() == b'existing-index'
    assert list(tmp_path.iterdir()) == [output]


def test_index_uses_supplied_encoder(tmp_path):
    import sqlite3
    vector = (np.ones(384, dtype=np.float32) / np.float32(np.sqrt(384))).astype(np.float32)
    engine = SimpleNamespace(_normalize_query_for_embedding=lambda q: q, _compute_embedding=lambda q: vector)
    catalog = [{'action_id':'echo','canonical_nl':'echo test','category':'test','default_cmd':'echo test'}]
    output=tmp_path/'index.db'
    assert build_index(engine,catalog,output)==1
    conn=sqlite3.connect(output)
    actual=conn.execute('SELECT vector_384 FROM action_registry').fetchone()[0]
    conn.close()
    np.testing.assert_allclose(np.frombuffer(actual,dtype='<f4'),vector,atol=1e-7)


def test_training_split_keeps_template_families_together():
    catalog=[{'action_id':'a','default_cmd':'echo a'}]
    rows=[{'action_id':'a','query':f'{template} {variant}','template_id':template}
          for template in ('first','second','third') for variant in range(4)]
    train,validation=split_records(rows,catalog)
    assert not {r['template_id'] for r in train} & {r['template_id'] for r in validation}
    assert split_records(list(reversed(rows)),catalog)[1] == list(reversed(validation))
    assert len(train)+len(validation)==12


def test_training_rejects_legacy_rows_and_conflicting_labels():
    with pytest.raises(ValueError,match='template_id'):
        split_records([{'action_id':'a','query':'test'}],[{'action_id':'a','default_cmd':'echo a'}])
    with pytest.raises(ValueError,match='Conflicting labels'):
        split_records([{'action_id':i,'query':'same','template_id':'same'} for i in ('a','b')],
                      [{'action_id':i,'default_cmd':f'echo {i}'} for i in ('a','b')])




def test_token_statistics_do_not_reenter_nonrecursive_lock():
    from llm.client import TokenBudget
    tracker=TokenBudget()
    tracker.record_usage(prompt=7,completion=3)
    values=[]
    thread=threading.Thread(target=lambda:values.append(tracker.avg_tokens_per_request),daemon=True)
    thread.start()
    thread.join(1)
    assert not thread.is_alive()
    assert values==[10]


def test_cancellation_before_worker_start_never_launches_process(monkeypatch):
    from unittest.mock import Mock
    from config import Config
    from core.executor import ShellExecutor
    event = threading.Event()
    event.set()
    launch = Mock()
    monkeypatch.setattr("core.executor.subprocess.Popen", launch)
    result = ShellExecutor(Config()).execute("echo test", cancellation_event=event)
    assert result.was_cancelled
    launch.assert_not_called()


def test_web_executor_cannot_detach_background_job(monkeypatch):
    from unittest.mock import Mock
    from config import Config
    from core.executor import ShellExecutor
    executor = ShellExecutor(Config())
    launch = Mock()
    monkeypatch.setattr(executor, "_launch_background", launch)
    result = executor.execute("echo test &", allow_background=False)
    assert result.exit_code != 0
    launch.assert_not_called()


def test_translation_context_is_bound_without_changing_global_cwd(tmp_path):
    from unittest.mock import Mock
    from config import Config
    from core.context import ContextManager
    from intelligence.translator import Translator
    original = Translator(Mock(), ContextManager(Config()), Mock())
    first, second = tmp_path/'first', tmp_path/'second'
    first.mkdir(); second.mkdir()
    one = original.for_directory(str(first))
    two = original.for_directory(str(second))
    one.learn_correction("Read Report.txt", "cat Report.txt")
    assert one._correction_key("Read Report.txt") != two._correction_key("Read Report.txt")
    assert one._correction_key("Read Report.txt") != one._correction_key("Read report.txt")
    assert one.context.working_directory == str(first)
    assert two.context.working_directory == str(second)
    assert original.context.working_directory is None


def test_background_capacity_returns_a_complete_failure_result():
    from config import Config
    from core.executor import ShellExecutor
    config = Config()
    config.executor.max_background_jobs = 0
    result = ShellExecutor(config).execute("echo test &")
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "limit reached" in result.stderr


def test_training_aliases_share_the_same_template_split():
    catalog=[{'action_id':name,'default_cmd':'echo same'} for name in ('a','b')]
    rows=[{'action_id':action,'template_id':template,'query':f'{template} {action} {suffix}'}
          for action in ('a','b') for template in ('one','two','three') for suffix in ('x','y')]
    train,validation=split_records(rows,catalog)
    assert not {row['template_id'] for row in train} & {row['template_id'] for row in validation}
    assert len(train)+len(validation)==len(rows)
