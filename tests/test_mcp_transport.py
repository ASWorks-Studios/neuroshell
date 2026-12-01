"""MCP admission and disconnect contracts must not require shell/model execution."""
import io
import json
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from core.command_policy import CommandPlan
from core.mcp_server import MCPServer, _Engine
from core.mcp_transport import MAX_FRAME_BYTES, MAX_JSON_DEPTH, MAX_JSON_NODES, InvalidFrame, decode_frame


class BoundedInput(io.BytesIO):
    def __init__(self, value):
        super().__init__(value)
        self.sizes = []
    def readline(self, size=-1):
        assert size == MAX_FRAME_BYTES + 1
        self.sizes.append(size)
        return super().readline(size)


def frame(value):
    return (json.dumps(value) + "\n").encode()


PING = {"jsonrpc": "2.0", "id": 7, "method": "ping"}


def run_stream(monkeypatch, tmp_path, data, *, output=None, engine=None):
    source = BoundedInput(data)
    protocol = output if output is not None else io.StringIO()
    diagnostic = io.StringIO()
    server = MCPServer(engine=engine, audit_path=tmp_path/'audit.jsonl')
    server._owns_engine = True
    handler = Mock(wraps=server.handle_message)
    server.handle_message = handler
    with monkeypatch.context() as patched:
        patched.setattr(sys, 'stdin', SimpleNamespace(buffer=source))
        patched.setattr(sys, 'stdout', protocol)
        patched.setattr(sys, 'stderr', diagnostic)
        server.serve_stdio()
        assert sys.stdout is protocol
    return server, source, protocol, diagnostic, handler


@pytest.mark.parametrize('value', [None, [], True, 4, "string"])
def test_invalid_request_shapes_recover(monkeypatch,tmp_path,value):
    _,_,out,_,_=run_stream(monkeypatch,tmp_path,frame(value)+frame(PING))
    replies=[json.loads(line) for line in out.getvalue().splitlines()]
    assert replies[0]['error']['code']==-32600
    assert replies[1]['id']==7 and replies[1]['result']=={}


@pytest.mark.parametrize('bad', [b'{broken}\n', b'\xff\n', b'{"x":1,"x":2}\n',
    b'{"x":NaN}\n',b'{"x":Infinity}\n',b'{"x":1e9999}\n', b'{"x":"\\ud800"}\n',
    b'{"\\ud800":1}\n', b'['*(MAX_JSON_DEPTH+1)+b']'*(MAX_JSON_DEPTH+1)+b'\n',
    b'['+b'0,'*MAX_JSON_NODES+b'0]\n'], ids=['syntax','utf8','duplicate','nan','infinity','overflow','value-surrogate','key-surrogate','depth','nodes'])
def test_bad_frames_recover_without_dispatch(monkeypatch,tmp_path,bad):
    _,_,out,_,handler=run_stream(monkeypatch,tmp_path,bad+frame(PING))
    replies=[json.loads(line) for line in out.getvalue().splitlines()]
    assert replies[0]['error']['code']==-32700 and replies[1]['id']==7
    assert handler.call_count==1


@pytest.mark.parametrize('suffix', [b'\n',b'\r\n'])
def test_exact_frame_boundary(monkeypatch,tmp_path,suffix):
    payload=json.dumps(PING).encode()
    _,_,out,_,handler=run_stream(monkeypatch,tmp_path,payload+b' '*(MAX_FRAME_BYTES-len(payload)-len(suffix))+suffix)
    assert json.loads(out.getvalue())['id']==7 and handler.call_count==1


@pytest.mark.parametrize('data', [b'x'*(MAX_FRAME_BYTES+1)+b'\n'+frame(PING),
    b' '*(MAX_FRAME_BYTES+1)+b'\n'+frame(PING),b'"'+b'x'*(MAX_FRAME_BYTES+1)], ids=['no-newline','whitespace','json'])
def test_oversized_frames_close_without_unbounded_drain(monkeypatch,tmp_path,data):
    _,source,out,_,handler=run_stream(monkeypatch,tmp_path,data)
    assert source.tell()==MAX_FRAME_BYTES+1 and len(source.sizes)==1
    assert json.loads(out.getvalue())['error']['code']==-32600
    handler.assert_not_called()


@pytest.mark.parametrize('data', [json.dumps(PING).encode(), b'{', b' '])
def test_truncated_final_line_is_never_executed(monkeypatch,tmp_path,data):
    _,_,out,_,handler=run_stream(monkeypatch,tmp_path,data)
    assert json.loads(out.getvalue())['error']['code']==-32700
    handler.assert_not_called()


def test_blank_lines_and_unicode_payload(monkeypatch,tmp_path):
    value={**PING,'id':'नमस्ते😀','params':{'text':'[\"\\]'}}
    _,_,out,_,_=run_stream(monkeypatch,tmp_path,b'\n \r\n'+frame(value))
    assert json.loads(out.getvalue())['id']==value['id']


@pytest.mark.parametrize('method',['tools/call','initialize','tools/list','ping'])
def test_notifications_never_execute_or_preview(tmp_path,method):
    engine=Mock()
    server=MCPServer(engine=engine,audit_path=tmp_path/'audit')
    server._on_tools_call=Mock(side_effect=AssertionError('notification executed'))
    assert server.handle_message({'jsonrpc':'2.0','method':method,'params':{'name':'neuroshell_execute','arguments':{'command':'echo X'}}}) is None
    server._on_tools_call.assert_not_called()
    assert not engine.mock_calls and not (tmp_path/'audit').exists()


@pytest.mark.parametrize('bad_id',[{},[],True,1.5,float('nan')])
def test_invalid_ids_do_not_reach_tools(tmp_path,bad_id):
    server=MCPServer(engine=Mock(),audit_path=tmp_path/'audit')
    server._on_tools_call=Mock()
    result=server.handle_message({'jsonrpc':'2.0','id':bad_id,'method':'tools/call'})
    assert result['error']['code']==-32600 and result['id'] is None
    server._on_tools_call.assert_not_called()


@pytest.mark.parametrize('arguments',[None,[],False,0,''])
def test_explicit_nonobject_tool_arguments_are_rejected(tmp_path,arguments):
    server=MCPServer(engine=Mock(),audit_path=tmp_path/'audit')
    server._tool_execute=Mock()
    result=server._on_tools_call({'name':'neuroshell_execute','arguments':arguments})
    assert result['isError']
    server._tool_execute.assert_not_called()


def test_disconnect_clears_tickets_and_closes_only_owned_initialized_services(monkeypatch,tmp_path):
    engine=_Engine()
    engine._executor,engine._llm,engine._history=Mock(),Mock(),Mock()
    server=MCPServer(engine=engine,audit_path=tmp_path/'audit')
    plan=CommandPlan('echo test',str(tmp_path),'bash',True)
    executor,llm,history=engine._executor,engine._llm,engine._history
    server._owns_engine=True
    token=server.approvals.issue(plan)
    server._initialized=True
    output=io.StringIO()
    with monkeypatch.context() as patched:
        patched.setattr(sys,'stdin',SimpleNamespace(buffer=BoundedInput(b'')))
        patched.setattr(sys,'stdout',output)
        server.serve_stdio()
        assert sys.stdout is output and not server._initialized
    assert server.approvals.consume(token,plan.cwd,plan.shell) is None
    executor.cancel.assert_called_once()
    llm.close.assert_called_once()
    history.close.assert_called_once()
    assert engine._config is engine._translator is None


def test_broken_output_and_cleanup_failures_do_not_escape(monkeypatch,tmp_path):
    class Broken(io.StringIO):
        def write(self,value):raise BrokenPipeError()
    engine=_Engine();engine._executor=Mock();engine._llm=Mock();engine._history=Mock()
    llm,history=engine._llm,engine._history
    engine._executor.cancel.side_effect=RuntimeError('cleanup failed')
    _,source,_,_,_=run_stream(monkeypatch,tmp_path,frame(PING)+frame(PING),output=Broken(),engine=engine)
    assert source.tell()==len(frame(PING))
    llm.close.assert_called_once();history.close.assert_called_once()


def test_decode_limits_include_keys_and_do_not_confuse_escaped_braces():
    value={'x':'['*100+'\"'+']'*100}
    assert decode_frame(frame(value))==value
    assert decode_frame(b'['*MAX_JSON_DEPTH+b']'*MAX_JSON_DEPTH+b'\n') is not None
    with pytest.raises(InvalidFrame):decode_frame(b'{}')


def test_injected_engine_lifecycle_remains_owned_by_caller(monkeypatch,tmp_path):
    engine=_Engine();executor=engine._executor=Mock()
    server=MCPServer(engine=engine,audit_path=tmp_path/'audit')
    with monkeypatch.context() as patched:
        patched.setattr(sys,'stdin',SimpleNamespace(buffer=BoundedInput(b'')))
        patched.setattr(sys,'stdout',io.StringIO())
        server.serve_stdio()
    executor.cancel.assert_not_called()
    assert engine._executor is executor


@pytest.mark.parametrize('error',[OSError('reader failed'),KeyboardInterrupt()])
def test_read_failure_restores_stdout_and_clears_tickets(monkeypatch,tmp_path,error):
    server=MCPServer(audit_path=tmp_path/'audit')
    plan=CommandPlan('echo test',str(tmp_path),'bash',True)
    token=server.approvals.issue(plan)
    class Broken:
        def readline(self,size):raise error
    output=io.StringIO()
    with monkeypatch.context() as patched:
        patched.setattr(sys,'stdin',SimpleNamespace(buffer=Broken()))
        patched.setattr(sys,'stdout',output)
        server.serve_stdio()
        assert sys.stdout is output
    assert server.approvals.consume(token,plan.cwd,plan.shell) is None


def start_real_server(tmp_path):
    import os
    import subprocess
    from pathlib import Path
    root=Path(__file__).resolve().parents[1]
    state=tmp_path/'state'
    script=("import sys,runpy; from pathlib import Path; "
            "sys.path.insert(0,sys.argv[1]); Path.home=classmethod(lambda cls: Path(sys.argv[2])); "
            "runpy.run_module('core.mcp_server',run_name='__main__')")
    return subprocess.Popen([sys.executable,'-I','-c',script,str(root),str(state)],
        stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,cwd=tmp_path,
        env={**os.environ,'NEUROSHELL_DATA_DIR':str(state),'NEUROSHELL_MCP_READONLY':'1',
            'HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1'})


def test_real_pipe_recovers_and_keeps_diagnostics_out_of_protocol(tmp_path):
    messages=[b'{broken}\n',frame([]),frame({'jsonrpc':'2.0','method':'tools/call','params':{
        'name':'neuroshell_execute','arguments':{'command':'echo notification-must-not-run'}}}),
        frame({'jsonrpc':'2.0','id':2,'method':'tools/list'}),frame(PING)]
    process=start_real_server(tmp_path)
    try:
        output,errors=process.communicate(b''.join(messages),timeout=15)
    finally:
        if process.poll() is None:process.kill();process.communicate()
    assert process.returncode==0
    replies=[json.loads(line) for line in output.splitlines()]
    assert [r['error']['code'] for r in replies[:2]]==[-32700,-32600]
    assert len(replies)==4 and len(replies[2]['result']['tools'])==4
    assert replies[-1]['id']==7 and not errors
    assert not (tmp_path/'state').exists()


def test_real_oversize_pipe_exits_without_waiting_for_eof(tmp_path):
    process=start_real_server(tmp_path)
    try:
        process.stdin.write(b'x'*(MAX_FRAME_BYTES+1));process.stdin.flush()
        assert process.wait(timeout=15)==0  # stdin remains open
        response=json.loads(process.stdout.readline())
        assert response['error']['code']==-32600
        assert not process.stderr.read()
    finally:
        if process.poll() is None:process.kill()
        process.communicate()
    assert not (tmp_path/'state').exists()


def test_real_partial_eof_is_never_dispatched(tmp_path):
    process=start_real_server(tmp_path)
    try:output,errors=process.communicate(frame(PING).rstrip(b'\n'),timeout=15)
    finally:
        if process.poll() is None:process.kill();process.communicate()
    assert json.loads(output)['error']['code']==-32700
    assert process.returncode==0 and not errors
