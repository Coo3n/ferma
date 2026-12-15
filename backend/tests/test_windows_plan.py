"""Offline Windows launch plan. Never execute the installer, even on a failed assertion."""
from pathlib import Path
import os
import re
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / 'run.ps1'
TEXT = SCRIPT.read_text(encoding='utf-8-sig')
PREVIEW, INSTALL = TEXT.split('# Журнал и установка начинаются', 1)
POWERSHELL = shutil.which('pwsh') or shutil.which('powershell')


def test_ps51_file_and_forwarding():
    raw = SCRIPT.read_bytes()
    assert raw.startswith(b'\xef\xbb\xbf')
    assert b'\n' not in raw.replace(b'\r\n', b'')
    assert 'run.ps1" %*' in (ROOT / 'run.bat').read_text(encoding='ascii')
    for flag in ('--plan', '--interactive', '--minimal', '--yes'):
        assert f"$args -contains '{flag}'" in PREVIEW


def test_preview_does_not_run_tools_write_logs_or_change_trust():
    # Ignore function declarations, then inspect the top-level preview path.
    top = re.sub(r'^function .*?^\}', '', PREVIEW, flags=re.MULTILINE | re.DOTALL)
    for op in ('Start-Transcript', 'Start-Process', 'New-Item', 'Get-File ', 'Invoke-WebRequest',
               'Invoke-RestMethod', 'Copy-Item', 'Move-Item', 'Remove-Item', 'pip install', 'setup_https.py'):
        assert op not in top
    assert 'if (-not $planOnly -and $pyl' in PREVIEW
    assert 'elseif (Test-Py $exe)' in PREVIEW
    assert PREVIEW.index('if ($planOnly) {\n    Write-Host') < PREVIEW.index('Read-Host')
    assert '$tty -and -not $assumeYes' in PREVIEW
    assert "if ($choice -eq '3')" in PREVIEW and 'foreach ($package in $packages)' in PREVIEW
    assert '$null -eq $choice' in PREVIEW
    assert "setup_https.py') --bootstrap" in INSTALL
    assert '$assumeYes' not in INSTALL


def test_sources_sizes_optional_download_and_stage_order():
    assert 'Format-Size $received' in PREVIEW and '(Get-Item -LiteralPath $part -ErrorAction Stop).Length' in PREVIEW
    assert 'Format-Size $asset.size' in INSTALL and 'if ($asset.size -gt 0)' in INSTALL
    assert 'Ollama не устанавливается' in PREVIEW
    assert all(value in PREVIEW for value in ('8,2', '16,6', '9,6', '4,6–4,9', '4,6–5,3', '26,5', '11,6'))
    assert all(word in PREVIEW for word in ('dl.google.com', 'python.org', 'PyPI', 'Genymobile', 'FiloSottile'))
    assert INSTALL.index('elseif ($minimal)') < INSTALL.index('Invoke-RestMethod')
    assert re.findall(r"^Show-Stage (\d) '([^']+)'", INSTALL, re.MULTILINE) == [
        ('1', 'Python'), ('2', 'Библиотеки'), ('3', 'Телефоны'), ('4', 'HTTPS'), ('5', 'Запуск')]


@pytest.mark.skipif(not POWERSHELL, reason='PowerShell absent')
@pytest.mark.parametrize(('flags', 'answers', 'expected'), [
    (['--plan'], [], 'Только план'),
    (['--plan', '--minimal'], [], 'Пропустим'),
    (['--interactive'], ['3', '0'], 'sample-package>=1.2'),
    ([], ['2'], 'RESULT=True'),
    ([], [''], 'RESULT=False'),
    (['--yes'], [], 'RESULT=False'),
    (['--minimal'], [], 'RESULT=True'),
])
def test_isolated_preview(tmp_path, flags, answers, expected):
    # No installation code in the fixture. All external command discovery and
    # network functions are replaced, so accidental calls cannot install tools.
    (tmp_path / 'backend').mkdir()
    (tmp_path / 'backend/requirements.txt').write_text('# ignored\nsample-package>=1.2\n')
    body = PREVIEW.replace('$py = Find-Py', '$py = $null')
    body = body.replace("$win = ($env:OS -eq 'Windows_NT')", "$win = $true")
    body = body.replace("if ($needsSetup -or $planOnly", "$tty = $true\nif ($needsSetup -or $planOnly")
    body = body.replace('Get-Command ', 'Find-StubTool ')
    mock = """
function Find-StubTool { return $null }
function Invoke-WebRequest { throw 'no network' }
function Read-Host {
    if (!$script:replies.Count) { throw 'unexpected prompt' }
    return $script:replies.Dequeue()
}
$script:replies = New-Object System.Collections.Queue
"""
    mock += ''.join(f"$script:replies.Enqueue('{a}')\n" for a in answers)
    fixture = tmp_path / 'preview.ps1'
    fixture.write_text(mock + body + '\nWrite-Host "RESULT=$minimal"\n', encoding='utf-8-sig')
    before = sorted(tmp_path.rglob('*'))
    env = {k:v for k,v in os.environ.items() if not k.startswith('FARM_')}
    env.update(TEMP=str(tmp_path), LOCALAPPDATA=str(tmp_path))
    result = subprocess.run([POWERSHELL, '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
                             '-File', str(fixture), *flags], cwd=tmp_path, env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=15)
    assert result.returncode == 0, result.stderr
    output = result.stdout.decode('utf-8-sig')
    assert expected in output
    assert ('RESULT=' in output) == expected.startswith('RESULT=')
    assert sorted(tmp_path.rglob('*')) == before
