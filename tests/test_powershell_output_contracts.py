"""Actual PowerShell streams must remain readable without changing script semantics."""
import shutil

import pytest

from config import Config
from core.executor import ShellExecutor


SHELLS = [name for name in ('powershell', 'pwsh') if shutil.which(name)]


@pytest.mark.parametrize('shell', SHELLS)
@pytest.mark.parametrize('command,stdout,error,code', [
    ("Write-Progress -Activity fixture -PercentComplete 50; Write-Output 'done'", 'done\n', '', 0),
    ("Write-Error 'fixture failure'", '', 'fixture failure', 1),
    ("throw 'terminating failure'", '', 'terminating failure', 1),
    ("Write-Error 'fixture failure'; Write-Output 'recovered'", 'recovered\n', 'fixture failure', 0),
    ("Write-Error 'fixture failure'; return", '', 'fixture failure', 1),
    ("Write-Output 'before'; exit 7", 'before\n', '', 7),
    ('Write-Output \'single"double\'; Write-Output "double`"quote"', 'single"double\ndouble"quote\n', '', 0),
    ('Write-Output @"\nhello "two quotes"\n"@', 'hello "two quotes"\n', '', 0),
    ("Write-Output 'नमस्ते café'; Write-Output '$(literal)'; Write-Output '%PATH%'", 'नमस्ते café\n$(literal)\n%PATH%\n', '', 0),
    ("[Console]::Error.WriteLine('native error')", '', 'native error', 0),
])
def test_readable_streams_preserve_output_and_exit_status(tmp_path, shell, command, stdout, error, code):
    executor = ShellExecutor(Config())
    executor._cwd = str(tmp_path)
    streamed = []
    result = executor.execute(command, shell=shell, timeout=15, stream_callback=streamed.append)
    assert result.exit_code == code, result.stderr
    assert result.stdout == stdout
    assert error in result.stderr
    assert '#< CLIXML' not in result.stderr and '<Objs Version=' not in result.stderr
    assert '#< CLIXML' not in '\n'.join(streamed)
    if not error:
        assert not result.stderr


@pytest.mark.parametrize('shell', SHELLS)
def test_literal_xml_output_is_not_stripped(tmp_path, shell):
    executor = ShellExecutor(Config())
    executor._cwd = str(tmp_path)
    result = executor.execute("Write-Output '#< CLIXML'; Write-Output '<Objs><S>literal</S></Objs>'", shell=shell, timeout=15)
    assert result.exit_code == 0
    assert result.stdout == '#< CLIXML\n<Objs><S>literal</S></Objs>\n'
