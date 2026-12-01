"""Generated script descriptions and filenames remain literal local data."""
import os
import shutil
import subprocess

import pytest

from intelligence.script_generator import ScriptGenerator, ScriptResult


@pytest.mark.parametrize('language', ['bash', 'powershell'])
def test_offline_description_cannot_execute_substitutions(tmp_path, language):
    shell = shutil.which(language)
    if language == 'bash' and os.name == 'nt':
        shell = 'C:/Program Files/Git/bin/bash.exe'
    if not shell or not os.path.isfile(shell):
        pytest.skip('interpreter unavailable')
    gen = ScriptGenerator()
    gen.is_windows = language == 'powershell'
    description = ('hello $(New-Item injected.txt) `n world\nNew-Item second.txt'
                   if language == 'powershell' else 'hello $(touch injected.txt) `touch third.txt`\ntouch second.txt')
    script = gen.generate(description, filename='fixture.ps1' if gen.is_windows else 'fixture.sh')
    saved = gen.save(script, str(tmp_path))
    args = [shell, '-NoProfile', '-NonInteractive', '-File', saved] if gen.is_windows else [shell, saved]
    result = subprocess.run(args, cwd=tmp_path, capture_output=True, text=True, encoding='utf-8', timeout=15)
    assert result.returncode == 0, result.stderr
    assert not (tmp_path / 'injected.txt').exists()
    assert not (tmp_path / 'second.txt').exists()
    assert not (tmp_path / 'third.txt').exists()
    assert '$(New-Item' in result.stdout if gen.is_windows else '$(touch' in result.stdout


@pytest.mark.parametrize('filename', ['../escaped.sh', 'sub/script.sh', 'C:\\escape.ps1', '..', ''])
def test_script_filename_cannot_escape_save_directory(tmp_path, filename):
    with pytest.raises(ValueError):
        ScriptGenerator().save(ScriptResult(filename, 'echo fixture', 'bash'), str(tmp_path))


def test_saving_script_preserves_existing_file(tmp_path):
    target = tmp_path / 'existing.sh'
    target.write_text('original')
    with pytest.raises(FileExistsError):
        ScriptGenerator().save(ScriptResult(target.name, 'replacement', 'bash'), str(tmp_path))
    assert target.read_text() == 'original'


@pytest.mark.parametrize('language,bom', [('powershell', True), ('bash', False)])
def test_saved_script_encoding_matches_interpreter(tmp_path, language, bom):
    from pathlib import Path
    generator = ScriptGenerator()
    generator.is_windows = language == 'powershell'
    generated = generator.generate('show café 文件 नमस्ते')
    path = Path(generator.save(generated, str(tmp_path)))
    assert path.read_bytes().startswith(b'\xef\xbb\xbf') is bom
    assert path.read_text(encoding='utf-8-sig') == generated.content


@pytest.mark.skipif(os.name != 'nt', reason='Windows PowerShell 5.1 encoding')
def test_generated_powershell_prints_unicode_description(tmp_path):
    shell = shutil.which('powershell')
    if not shell:
        pytest.skip('Windows PowerShell unavailable')
    generator = ScriptGenerator()
    description = 'show café 文件 नमस्ते'
    script = generator.generate(description, filename='unicode.ps1')
    saved = generator.save(script, str(tmp_path))
    result = subprocess.run([shell, '-NoProfile', '-NonInteractive', '-File', saved],
                            cwd=tmp_path, capture_output=True, text=True, encoding='utf-8', timeout=15)
    assert result.returncode == 0, result.stderr
    assert description in result.stdout
