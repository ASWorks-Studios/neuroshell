"""Runtime regressions found by reviewing the remaining type diagnostics."""
import io
import sys
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from intelligence.lsp.lsp_client import LSPClient


def test_lsp_unicode_and_concurrent_frames(tmp_path):
    program = tmp_path/'server.py'
    program.write_text('''import sys,json
while True:
    line=sys.stdin.buffer.readline()
    if not line: break
    length=int(line.split(b':')[1])
    sys.stdin.buffer.readline()
    data=json.loads(sys.stdin.buffer.read(length))
    body=json.dumps({'id':data['id'],'result':data['params']},ensure_ascii=False).encode('utf-8')
    sys.stdout.buffer.write(b'Content-Type: application/vscode-jsonrpc; charset=utf-8\\r\\nContent-Length: '+str(len(body)).encode()+b'\\r\\n\\r\\n'+body)
    sys.stdout.buffer.flush()
''', encoding='utf-8')
    client=LSPClient([sys.executable,str(program)])
    client.start()
    try:
        with ThreadPoolExecutor(max_workers=4) as pool:
            results=list(pool.map(lambda i: client.send_request('echo',{'text':f'文件 café {i}'}), range(8)))
        assert [row['result']['text'] for row in results]==[f'文件 café {i}' for i in range(8)]
        assert not client._callbacks
    finally:
        process=client.process
        client.stop()
    assert process.poll() is not None


@pytest.mark.parametrize('frame', [b'Content-Length: -1\r\n\r\n', b'Content-Length: 999999999\r\n\r\n',
                                  b'Content-Length: 10\r\n\r\n{}', b'X'*8193])
def test_lsp_rejects_invalid_or_truncated_frames(frame):
    with pytest.raises((ValueError,EOFError)):
        LSPClient._read_frame(io.BytesIO(frame))


def test_unknown_extension_runner_forwards_language(tmp_path,monkeypatch):
    from operations.code_runner import UniversalCodeRunner
    path=tmp_path/'example.custom'
    path.write_text('test',encoding='utf-8')
    runner=UniversalCodeRunner(cwd=str(tmp_path))
    run=Mock(return_value=SimpleNamespace(success=True))
    monkeypatch.setattr(runner,'_run_command',run)
    runner.run(path.name,interactive=False)
    assert run.call_args.kwargs['language']=='unknown'




def test_history_search_failure_does_not_misalign_commands_and_vectors():
    import numpy as np

    from nlp.semantic_search import SemanticSearch
    search=SemanticSearch()
    search._loaded=True
    search._model=Mock()
    search._model.encode.side_effect=[np.array([[1.,0.]]), RuntimeError("failed"),
                                     np.array([[0.,1.]]),np.array([[0.,1.]])]
    search.add_command("first")
    search.add_command("failed")
    search.add_command("second")
    assert search.get_stats()['indexed_commands']==2
    assert search.search("second")[0].command=="second"
    search.index_commands([])
    assert search.search("second")==[]


def test_history_search_does_not_download_models_by_default(monkeypatch):
    import nlp.semantic_search as module
    constructor=Mock()
    monkeypatch.setattr(module,'HAS_SENTENCE_TRANSFORMERS',True)
    monkeypatch.setattr(module,'SentenceTransformer',constructor,raising=False)
    assert module.SemanticSearch().initialize()
    assert constructor.call_args.kwargs['local_files_only'] is True
