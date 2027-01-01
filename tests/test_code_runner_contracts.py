"""The source runner must preserve arguments and never reinterpret them as shell code."""
import json
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

from operations.code_runner import UniversalCodeRunner


def test_python_receives_literal_argv_without_shell_interpretation(tmp_path):
    script = tmp_path / 'Quarter Two.py'
    script.write_text('import json,sys; print(json.dumps(sys.argv[1:]))', encoding='utf-8')
    args = ['two words', '', 'literal&echo injected', '$(echo substituted)', 'quote"value', 'café', '%PATH%']
    result = UniversalCodeRunner(tmp_path).run(script.name, args, interactive=False)
    assert result.success, result.error
    assert json.loads(result.output) == args


@pytest.mark.parametrize('extension,runtime', [('.java', 'java'), ('.go', 'go'), ('.ts', 'tsx'),
    ('.js', 'node'), ('.dart', 'dart'), ('.rb', 'ruby'), ('.php', 'php'), ('.lua', 'lua'),
    ('.swift', 'swift'), ('.zig', 'zig'), ('.sh', 'bash'), ('.ps1', 'pwsh')])
def test_interpreter_arguments_are_an_argv_array(tmp_path, monkeypatch, extension, runtime):
    script = tmp_path / ('source file' + extension)
    script.touch()
    monkeypatch.setattr('operations.code_runner.shutil.which', lambda name: name if name == runtime else None)
    run = Mock(return_value=subprocess.CompletedProcess([], 0, 'output', ''))
    monkeypatch.setattr('operations.code_runner.subprocess.run', run)
    result = UniversalCodeRunner(tmp_path).run(script.name, ['literal&value', 'two words'], interactive=False)
    assert result.success, result.error
    argv = run.call_args.args[0]
    assert isinstance(argv, list)
    assert str(script) in argv and argv[-2:] == ['literal&value', 'two words']
    assert run.call_args.kwargs.get('shell', False) is False
    assert run.call_args.kwargs['cwd'] == str(tmp_path)
    if runtime in {'go', 'dart', 'zig'}:
        assert argv[1] == 'run'


@pytest.mark.parametrize('extension', ['.java', '.cpp', '.c', '.rs', '.go', '.ts', '.js', '.cs', '.kt', '.dart', '.rb'])
def test_missing_toolchain_returns_failure_without_execution(tmp_path, monkeypatch, extension):
    source = tmp_path / ('main' + extension)
    source.touch()
    monkeypatch.setattr('operations.code_runner.shutil.which', lambda _: None)
    run = Mock(side_effect=AssertionError('no installed toolchain'))
    monkeypatch.setattr('operations.code_runner.subprocess.run', run)
    result = UniversalCodeRunner(tmp_path).run(source.name, interactive=False)
    assert not result.success and result.error
    run.assert_not_called()


@pytest.mark.parametrize('extension,compiler', [('.cpp', 'g++'), ('.cpp', 'clang++'), ('.cpp', 'cl'),
    ('.c', 'gcc'), ('.c', 'clang'), ('.c', 'cl'), ('.rs', 'rustc'), ('.kt', 'kotlinc')])
@pytest.mark.parametrize('compile_code', [0, 7])
def test_compiler_failure_prevents_running_stale_binary(tmp_path, monkeypatch, extension, compiler, compile_code):
    source = tmp_path / ('main' + extension)
    source.touch()
    monkeypatch.setattr('operations.code_runner.shutil.which', lambda name: name if name in {compiler, 'java'} else None)
    run = Mock(side_effect=[subprocess.CompletedProcess([], compile_code, '', 'compiler error' if compile_code else ''),
                           subprocess.CompletedProcess([], 0, 'program output', '')])
    monkeypatch.setattr('operations.code_runner.subprocess.run', run)
    result = UniversalCodeRunner(tmp_path).run(source.name, ['two words'], interactive=False)
    assert result.success is (compile_code == 0)
    assert run.call_count == (2 if compile_code == 0 else 1)
    if compile_code == 0:
        assert isinstance(run.call_args.args[0], list)
        assert run.call_args.args[0][-1] == 'two words'
    else:
        assert result.exit_code == 7 and 'compiler error' in result.error


def test_deno_javascript_uses_run_subcommand(tmp_path, monkeypatch):
    (tmp_path / 'main.js').touch()
    monkeypatch.setattr('operations.code_runner.shutil.which', lambda name: name if name == 'deno' else None)
    run = Mock(return_value=subprocess.CompletedProcess([], 0, '', ''))
    monkeypatch.setattr('operations.code_runner.subprocess.run', run)
    assert UniversalCodeRunner(tmp_path).run('main.js').success
    assert run.call_args.args[0][:2] == ['deno', 'run']


def test_missing_named_source_cannot_run_another_extension(tmp_path, monkeypatch):
    (tmp_path / 'main.py').write_text('print("wrong program")')
    run = Mock(side_effect=AssertionError('wrong file must not run'))
    monkeypatch.setattr('operations.code_runner.subprocess.run', run)
    result = UniversalCodeRunner(tmp_path).run('main.cpp')
    assert not result.success
    run.assert_not_called()


def test_directory_is_not_a_source_file(tmp_path):
    directory = tmp_path / 'sample.py'
    directory.mkdir()
    result = UniversalCodeRunner(tmp_path).run(directory.name, interactive=False)
    assert not result.success and 'file' in result.error.lower()


def test_relative_workspace_skips_untrusted_venv_by_default_and_uses_when_opted_in(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    workspace = tmp_path / 'project'
    runtime = workspace / '.venv' / ('Scripts/python.exe' if sys.platform == 'win32' else 'bin/python')
    runtime.parent.mkdir(parents=True)
    runtime.touch()
    (workspace / 'main.py').touch()
    run = Mock(return_value=subprocess.CompletedProcess([], 0, '', ''))
    monkeypatch.setattr('operations.code_runner.subprocess.run', run)
    monkeypatch.delenv('NEUROSHELL_TRUST_LOCAL_VENV', raising=False)

    # Default fail-closed: does NOT auto-execute an untrusted workspace .venv
    assert UniversalCodeRunner('project').run('main.py').success
    assert Path(run.call_args.args[0][0]) != runtime
    assert Path(run.call_args.kwargs['cwd']) == workspace

    # Explicit opt-in uses workspace .venv
    assert UniversalCodeRunner('project', allow_local_venv=True).run('main.py').success
    assert Path(run.call_args.args[0][0]) == runtime
    assert Path(run.call_args.kwargs['cwd']) == workspace


@pytest.mark.parametrize('args', ['two words', 42, {'argument': 'value'}, [None], ['nul\x00value']])
def test_invalid_arguments_cannot_start_a_compiler(tmp_path, monkeypatch, args):
    (tmp_path / 'main.cpp').touch()
    monkeypatch.setattr('operations.code_runner.shutil.which', lambda name: name)
    run = Mock(side_effect=AssertionError('invalid request must not execute'))
    monkeypatch.setattr('operations.code_runner.subprocess.run', run)
    result = UniversalCodeRunner(tmp_path).run('main.cpp', args)
    assert not result.success and result.error
    run.assert_not_called()


@pytest.mark.parametrize('extension', ['.cpp', '.c', '.rs', '.kt'])
def test_compiler_launch_failure_is_a_result(tmp_path, monkeypatch, extension):
    (tmp_path / ('main' + extension)).touch()
    monkeypatch.setattr('operations.code_runner.shutil.which', lambda name: name if name != 'cargo' else None)
    run = Mock(side_effect=OSError('compiler is unavailable'))
    monkeypatch.setattr('operations.code_runner.subprocess.run', run)
    result = UniversalCodeRunner(tmp_path).run('main' + extension, interactive=False)
    assert not result.success and 'compiler is unavailable' in result.error
    assert run.call_count == 1


def test_npx_fallback_resolves_executable_once_and_disallows_download(tmp_path, monkeypatch):
    (tmp_path / 'main.ts').touch()
    lookups = []
    def which(name):
        lookups.append(name)
        return 'npx.exe' if name == 'npx' and lookups.count(name) == 1 else None
    monkeypatch.setattr('operations.code_runner.shutil.which', which)
    run = Mock(return_value=subprocess.CompletedProcess([], 0, '', ''))
    monkeypatch.setattr('operations.code_runner.subprocess.run', run)
    result = UniversalCodeRunner(tmp_path).run('main.ts', ['two words'], interactive=False)
    assert result.success, result.error
    assert run.call_args.args[0][:3] == ['npx.exe', '--no-install', 'tsx']
    assert lookups.count('npx') == 1


@pytest.mark.parametrize('sources,success', [(['main.py'], True), (['main.py', 'main.cpp'], False)])
def test_extensionless_selection_requires_one_source(tmp_path, monkeypatch, sources, success):
    for source in sources:
        (tmp_path / source).touch()
    run = Mock(return_value=subprocess.CompletedProcess([], 0, '', ''))
    monkeypatch.setattr('operations.code_runner.subprocess.run', run)
    result = UniversalCodeRunner(tmp_path).run('main', interactive=False)
    assert result.success is success
    assert run.called is success


@pytest.mark.skipif(sys.platform != 'win32', reason='actual CMD execution')
def test_batch_preserves_safe_literals_and_reports_exit(tmp_path):
    script = tmp_path / 'source file.cmd'
    script.write_text('@echo off\necho [%1]\necho [%2]\nexit /b 7\n', encoding='ascii')
    result = UniversalCodeRunner(tmp_path).run(script.name, ['two words', 'literal&echo INJECTED'], interactive=False)
    assert not result.success and result.exit_code == 7
    assert '["two words"]' in result.output
    assert '["literal&echo INJECTED"]' in result.output
    assert result.output.count('INJECTED') == 1


@pytest.mark.parametrize('argument', ['%PATH%', '!name!', 'quote"text', 'line\nbreak', 'line\rbreak'])
def test_batch_rejects_arguments_it_cannot_represent(tmp_path, monkeypatch, argument):
    (tmp_path / 'main.cmd').touch()
    monkeypatch.setattr('operations.code_runner._IS_WINDOWS', True)
    run = Mock(side_effect=AssertionError('CMD expansion must not run'))
    monkeypatch.setattr('operations.code_runner.subprocess.run', run)
    result = UniversalCodeRunner(tmp_path).run('main.cmd', [argument], interactive=False)
    assert not result.success and 'literally' in result.error
    run.assert_not_called()


@pytest.mark.parametrize('code', [0, 7])
def test_real_python_failure_and_interactive_output(tmp_path, capfd, code):
    script = tmp_path / 'main.py'
    script.write_text(f'import sys; print("runner output"); sys.exit({code})')
    result = UniversalCodeRunner(tmp_path).run(script.name, interactive=True)
    assert result.success is (code == 0)
    assert result.exit_code == code and result.output == ''
    assert 'runner output' in capfd.readouterr().out


def test_zig_program_flags_are_not_compiler_flags(tmp_path, monkeypatch):
    source = tmp_path / 'main.zig'
    source.touch()
    monkeypatch.setattr('operations.code_runner.shutil.which', lambda name: '/tools/zig' if name == 'zig' else None)
    run = Mock(return_value=subprocess.CompletedProcess([], 0, '', ''))
    monkeypatch.setattr('operations.code_runner.subprocess.run', run)
    result = UniversalCodeRunner(tmp_path).run(source.name, ['--help', 'two words'], interactive=False)
    assert result.success
    assert run.call_args.args[0] == ['/tools/zig', 'run', str(source), '--', '--help', 'two words']


@pytest.mark.parametrize('windows', [True, False])
def test_python_environment_matches_host_platform(tmp_path, monkeypatch, windows):
    import operations.code_runner as module
    monkeypatch.setattr(module, '_IS_WINDOWS', windows)
    monkeypatch.delenv('NEUROSHELL_TRUST_LOCAL_VENV', raising=False)
    for name in ('Scripts/python.exe', 'bin/python'):
        executable = tmp_path / '.venv' / name
        executable.parent.mkdir(parents=True, exist_ok=True)
        executable.touch()
    expected = tmp_path / '.venv' / ('Scripts/python.exe' if windows else 'bin/python')
    # Untrusted local .venv is ignored by default
    assert UniversalCodeRunner(tmp_path)._find_python() != str(expected)
    # Explicit opt-in selects host-matching venv executable
    assert UniversalCodeRunner(tmp_path, allow_local_venv=True)._find_python() == str(expected)


def test_compiler_uses_resolved_executable_not_workspace_name(tmp_path, monkeypatch):
    source = tmp_path / 'main.cpp'
    source.touch()
    compiler = str(tmp_path / 'toolchain' / 'g++.exe')
    monkeypatch.setattr('operations.code_runner.shutil.which', lambda name: compiler if name == 'g++' else None)
    run = Mock(return_value=subprocess.CompletedProcess([], 0, '', ''))
    monkeypatch.setattr('operations.code_runner.subprocess.run', run)
    result = UniversalCodeRunner(tmp_path).run(source.name, interactive=False)
    assert result.success
    assert run.call_args_list[0].args[0][0] == compiler


@pytest.mark.parametrize('extension,source', [('.c', '#include <stdio.h>\nint main(int argc, char **argv) { puts(argv[1]); return argc == 2 ? 0 : 9; }'),
    ('.cpp', '#include <iostream>\nint main(int argc, char **argv) { std::cout << argv[1]; return argc == 2 ? 0 : 9; }')])
def test_real_compiler_preserves_argument_through_execution(tmp_path, extension, source):
    import shutil
    available = ('gcc', 'clang') if extension == '.c' else ('g++', 'clang++')
    if not any(shutil.which(name) for name in available):
        pytest.skip('No standalone C/C++ compiler installed')
    path = tmp_path / ('Quarter Two' + extension)
    path.write_text(source, encoding='utf-8')
    result = UniversalCodeRunner(tmp_path).run(path.name, ['two words & literal'], interactive=False)
    assert result.success, result.error
    assert result.output.strip() == 'two words & literal'
