# Запуск фермы на Windows (вызывается из run.bat; работает и в PowerShell 7 на Mac/Linux).
# Всё нужное ставится само и только один раз:
#   Python 3.10+ — официальный установщик python.org, только для этого пользователя;
#   adb          — официальный архив Google в .deps\ (без прав администратора);
#   scrcpy       — необязателен, последний релиз с GitHub в .deps\;
#   mkcert       — проверенный официальный бинарник в .deps; доверие с подтверждением;
#   зависимости  — в .venv, заново только если поменялся backend\requirements.txt.
# Уже стоящее (в PATH, в .deps, готовый .venv) повторно не качается.
#
# Логика здесь, а не в .bat: cmd читает файл в одной кодировке, а после chcp —
# в другой, и длинный bat с русским текстом и скобками ломался на разборе
# («окно мигнуло и закрылось»). PowerShell с этим не путается.

$ErrorActionPreference = 'Continue'      # коды выхода проверяем сами
$ProgressPreference = 'SilentlyContinue' # в PowerShell 5.1 полоса прогресса тормозит загрузку в разы
try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch {}
# PowerShell 5.1 по умолчанию ходит по TLS 1.0 — python.org и GitHub его не принимают.
try { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 } catch {}

Set-Location -LiteralPath $PSScriptRoot
$win = ($env:OS -eq 'Windows_NT')
$deps = Join-Path $PSScriptRoot '.deps'
$sep = [IO.Path]::PathSeparator

function Say($m) { Write-Host "-> $m" -ForegroundColor Cyan }
function Warn($m) { Write-Host "[!] $m" -ForegroundColor Yellow }
function Fail($m) { Write-Host "[x] $m" -ForegroundColor Red; exit 1 }

# run.bat передаёт аргументы как есть. Не объявляем param: Windows PowerShell
# рассматривает --plan и -plan по-разному при привязке именованных параметров.
$planOnly = $args -contains '--plan'
$minimal = $args -contains '--minimal'
$interactive = $args -contains '--interactive'
$assumeYes = $args -contains '--yes'
foreach ($flag in $args) {
    if ($flag -notin @('--plan','--minimal','--interactive','--yes')) {
        Fail "Неизвестный параметр $flag. Варианты: --plan, --minimal, --interactive, --yes."
    }
}

function Format-Size([long]$bytes) {
    if ($bytes -lt 10000) { return '<0,01 МБ' }
    return ('{0:N2} МБ' -f ($bytes / 1000000.0))
}

function Show-PlanRow($label, $state, $description, $color = 'Yellow') {
    Write-Host ('  {0,-12}' -f $label) -NoNewline
    Write-Host ('{0,-12}' -f $state) -NoNewline -ForegroundColor $color
    Write-Host $description
}

function Show-Stage($n, $label) {
    Write-Host ""
    Write-Host "[$n/5] $label" -ForegroundColor Cyan
}

# Скачать во временный .part и переименовать только целый файл: оборванная
# загрузка не должна потом считаться «уже скачанной».
function Get-File($url, $out) {
    $part = "$out.part"
    Remove-Item -LiteralPath $part -Force -ErrorAction SilentlyContinue
    if ($win -and (Get-Command curl.exe -ErrorAction SilentlyContinue)) {
        & curl.exe -L --fail --connect-timeout 15 --max-time 300 --retry 2 --progress-bar -o $part $url        # видно ход загрузки
        if ($LASTEXITCODE -ne 0) { Remove-Item -LiteralPath $part -Force -ErrorAction SilentlyContinue; return $false }
    } else {
        try { Invoke-WebRequest -Uri $url -OutFile $part -UseBasicParsing -TimeoutSec 300 -ErrorAction Stop }
        catch { Remove-Item -LiteralPath $part -Force -ErrorAction SilentlyContinue; return $false }
    }
    try {
        if (-not (Test-Path -LiteralPath $part -PathType Leaf) -or (Get-Item -LiteralPath $part -ErrorAction Stop).Length -eq 0) {
            throw 'Empty download'
        }
        $received = (Get-Item -LiteralPath $part -ErrorAction Stop).Length
        Move-Item -LiteralPath $part -Destination $out -Force -ErrorAction Stop
        Say "Получено $(Format-Size $received) · $(Split-Path -Leaf $out)"
        return $true
    } catch {
        Remove-Item -LiteralPath $part -Force -ErrorAction SilentlyContinue
        return $false
    }
}

function Add-ToPath($dir) { $env:PATH = "$dir$sep$env:PATH" }
function Add-ToPathEnd($dir) { $env:PATH = "$env:PATH$sep$dir" }

# ------------------------------------------------------------------ Python 3.10+
# Запуск программы с закрытым вводом и тайм-аутом. Новый py.exe (Python Install
# Manager) и заглушки python.exe, не найдя Python, молча спрашивают «поставить?»
# и ждут ответа — а вопрос не виден, и окно казалось пустым и зависшим.
# Закрытый ввод даёт им «нет», тайм-аут добивает остальное.
function Invoke-Quiet($exe, [string[]]$argv, [int]$seconds = 15) {
    try {
        $psi = New-Object System.Diagnostics.ProcessStartInfo
        $psi.FileName = $exe
        $psi.Arguments = ($argv | ForEach-Object { if ($_ -match '[\s"]') { '"' + ($_ -replace '"', '\"') + '"' } else { $_ } }) -join ' '
        $psi.UseShellExecute = $false
        $psi.CreateNoWindow = $true
        $psi.RedirectStandardInput = $true
        $psi.RedirectStandardOutput = $true
        $psi.RedirectStandardError = $true
        $proc = [System.Diagnostics.Process]::Start($psi)
        $proc.StandardInput.Close()
        $out = $proc.StandardOutput.ReadToEndAsync()
        $null = $proc.StandardError.ReadToEndAsync()
        if (-not $proc.WaitForExit($seconds * 1000)) {
            try { $proc.Kill() } catch {}
            return @{ code = -1; out = '' }
        }
        return @{ code = $proc.ExitCode; out = "$($out.Result)".Trim() }
    } catch { return @{ code = -1; out = '' } }
}

function Test-Py($exe) {
    $r = Invoke-Quiet $exe @('-I', '-B', '-S', '-c', 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)')
    return ($r.code -eq 0)
}

function Find-Py {
    $cands = @()
    if ($env:PYTHON) { $cands += $env:PYTHON }
    foreach ($name in 'python', 'python3') {
        Get-Command $name -CommandType Application -ErrorAction SilentlyContinue | ForEach-Object { $cands += $_.Source }
    }
    if ($win) {
        $pyl = Get-Command py -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        if (-not $planOnly -and $pyl -and $pyl.Source -notmatch '\\WindowsApps\\') {
            $r = Invoke-Quiet $pyl.Source @('-3', '-c', 'import sys; print(sys.executable)')
            if ($r.code -eq 0 -and $r.out) { $cands += ($r.out -split "`n")[-1].Trim() }
        }
        $cands += Get-ChildItem "$env:LOCALAPPDATA\Programs\Python\Python3*\python.exe" -ErrorAction SilentlyContinue |
            Sort-Object FullName -Descending | ForEach-Object { $_.FullName }
    }
    foreach ($exe in $cands) {
        # Заглушка python.exe из WindowsApps не Python, а ярлык в Microsoft Store:
        # её запуск открывал бы магазин.
        if (-not $exe -or $exe -match '\\WindowsApps\\') { continue }
        if ($planOnly) {
            if (Test-Path -LiteralPath $exe -PathType Leaf) { return $exe }
        } elseif (Test-Py $exe) { return $exe }
    }
    return $null
}

# Только локальное чтение. В --plan не запускаем даже Python или py.exe.
$py = Find-Py
$vpy = if ($win) { Join-Path $PSScriptRoot '.venv\Scripts\python.exe' } else { Join-Path $PSScriptRoot '.venv/bin/python' }
$hasVenv = Test-Path -LiteralPath $vpy -PathType Leaf
$req = Join-Path $PSScriptRoot 'backend/requirements.txt'
$mark = if ($win) { Join-Path $PSScriptRoot '.venv/requirements.installed' } else { Join-Path $PSScriptRoot '.venv/.requirements.installed' }
$same = $hasVenv -and (Test-Path -LiteralPath $mark) -and ((Get-FileHash -LiteralPath $req).Hash -eq (Get-FileHash -LiteralPath $mark).Hash)
$adbExe = if ($win) { 'adb.exe' } else { 'adb' }
$sdkAdb = if ($win) { Join-Path "$env:LOCALAPPDATA" 'Android\Sdk\platform-tools\adb.exe' } else { '' }
$packages = @(Get-Content -LiteralPath $req -Encoding UTF8 | Where-Object { $_ -notmatch '^\s*(#|$)' })
$hasAdb = (Get-Command adb -CommandType Application -ErrorAction SilentlyContinue) -or
          ($sdkAdb -and (Test-Path -LiteralPath $sdkAdb -PathType Leaf)) -or
          (Test-Path -LiteralPath (Join-Path $deps "platform-tools/$adbExe") -PathType Leaf)
$scr = Join-Path $deps 'scrcpy'
$hasScrcpy = (Get-Command scrcpy -CommandType Application -ErrorAction SilentlyContinue) -or
             (Test-Path -LiteralPath (Join-Path $scr 'scrcpy.exe') -PathType Leaf)
$setup = if ($win) { Join-Path $env:TEMP 'python-3.12.7-amd64.exe' } else { '' }
$cachedPython = $setup -and (Test-Path -LiteralPath $setup -PathType Leaf)

$data = if ($env:FARM_DATA_DIR) { $env:FARM_DATA_DIR } else { 'data' }
$cert = Test-Path -LiteralPath (Join-Path $data 'tls/cert.pem') -PathType Leaf
$key = Test-Path -LiteralPath (Join-Path $data 'tls/key.pem') -PathType Leaf
$custom = (Test-Path Env:FARM_TLS_CERT) -or (Test-Path Env:FARM_TLS_KEY)
$https = $env:FARM_HTTPS -ne '0'
$issue = $https -and -not $custom -and -not $cert -and -not $key
$mk = if ($win) { 'mkcert/mkcert.exe' } else { 'mkcert/mkcert' }
$hasMkcert = (Get-Command mkcert -CommandType Application -ErrorAction SilentlyContinue) -or
             (Test-Path -LiteralPath (Join-Path $deps $mk) -PathType Leaf)
$needsSetup = -not $py -or -not $same -or -not $hasAdb -or $issue -or
              ($win -and -not $minimal -and -not $hasScrcpy)

function Show-InstallPlan {
    # Размеры архивов ориентировочные. Для скачанного файла показываем фактический объём.
    $adbSize = if ($win) { '8,2' } elseif ($IsMacOS) { '16,6' } else { '9,6' }
    $mkSize = if ($win) { '4,6–4,9' } else { '4,6–5,3' }
    Write-Host ''
    Write-Host '  Android Farm  /  План запуска' -ForegroundColor Cyan
    if ($py -and $planOnly) {
        Show-PlanRow 'Python' 'Найден' 'Версию 3.10+ проверим при запуске' Gray
    } elseif ($py) {
        Show-PlanRow 'Python' 'Готов' $py Green
    } elseif ($cachedPython) {
        Show-PlanRow 'Python' 'Установим' "Локальный установщик · $(Format-Size (Get-Item -LiteralPath $setup).Length)"
    } elseif ($win) {
        Show-PlanRow 'Python' 'Скачаем' 'Сервер фермы · python.org 3.12.7 · ≈26,5 МБ'
    } else {
        Show-PlanRow 'Python' 'Нужен' 'Установите Python 3.10+ перед запуском' Red
    }
    if ($same) {
        Show-PlanRow 'Библиотеки' 'Готовы' ".venv · список не изменился" Green
    } else {
        Show-PlanRow 'Библиотеки' 'Установим' ".venv · $($packages.Count) пакетов + зависимости · объём определит pip"
        Write-Host '                          Источник пакетов — индекс pip (обычно PyPI)' -ForegroundColor DarkGray
    }
    if ($hasAdb) { Show-PlanRow 'ADB' 'Готов' 'Связь с телефонами' Green }
    else { Show-PlanRow 'ADB' 'Скачаем' "Связь с телефонами · dl.google.com · ≈$adbSize МБ" }
    if ($hasScrcpy) { Show-PlanRow 'scrcpy' 'Готов' 'Экран телефона в отдельном окне' Green }
    elseif ($minimal -or -not $win) { Show-PlanRow 'scrcpy' 'Пропустим' 'Необязательное отдельное окно' Gray }
    else { Show-PlanRow 'scrcpy' 'Скачаем' 'Отдельное окно · GitHub Genymobile · ≈11,6 МБ (v5.1)' }
    if (-not $https) { Show-PlanRow 'HTTPS' 'Отключён' 'FARM_HTTPS=0' Gray }
    elseif ($custom -or ($cert -and $key)) { Show-PlanRow 'HTTPS' 'Проверим' 'Существующий сертификат и ключ' Green }
    elseif (-not $issue) { Show-PlanRow 'HTTPS' 'Ошибка' 'Неполная пара сертификата и ключа' Red }
    elseif ($hasMkcert) { Show-PlanRow 'HTTPS' 'Настроим' 'Локальный mkcert · доверие отдельно' }
    else { Show-PlanRow 'HTTPS' 'Скачаем' "mkcert · GitHub FiloSottile · ≈$mkSize МБ" }
    if ($issue) { Write-Host '  Доверие к локальному центру сертификатов потребует отдельного согласия.' -ForegroundColor Yellow }
    Write-Host '  Ollama не устанавливается. ИИ можно подключить позже в разделе «Настройки ИИ».' -ForegroundColor Gray
}

$tty = $false
try { $tty = -not [Console]::IsInputRedirected -and -not [Console]::IsOutputRedirected } catch {}
if ($needsSetup -or $planOnly -or $interactive) { Show-InstallPlan }
if ($planOnly) {
    Write-Host '  Только план. Файлы не изменены, загрузок нет.' -ForegroundColor Cyan
    exit 0
}
if ($tty -and -not $assumeYes -and ($interactive -or ($needsSetup -and -not $minimal))) {
    while ($true) {
        $modes = if ($minimal) { 'Enter  Без scrcpy' } else { 'Enter  Стандарт    2  Без scrcpy' }
        Write-Host "  $modes    3  Список пакетов    0  Выход" -ForegroundColor Cyan
        $choice = Read-Host '  Ваш выбор'
        if ($null -eq $choice -or $choice -eq '0') { exit 0 }
        if ($choice -eq '' -or $choice -eq '1') { break }
        if ($choice -eq '2') { $minimal = $true; break }
        if ($choice -eq '3') {
            Write-Host '  backend/requirements.txt' -ForegroundColor Cyan
            foreach ($package in $packages) { Write-Host "    $package" }
        } else { Warn 'Нажмите Enter, 2, 3 или 0.' }
    }
}

# Журнал и установка начинаются только после принятия плана.
try { Start-Transcript -Path (Join-Path $PSScriptRoot 'run-log.txt') -Force | Out-Null } catch {}
Show-Stage 1 'Python'
if (-not $py) {
    if (-not $win) { Fail 'Нужен Python 3.10+ (на Mac удобнее ./run.sh — он поставит его через Homebrew).' }
    if (-not (Test-Path -LiteralPath $setup)) {
        Say 'Python не найден — скачиваю официальный установщик с python.org...'
        if (-not (Get-File 'https://www.python.org/ftp/python/3.12.7/python-3.12.7-amd64.exe' $setup)) {
            Fail 'Не удалось скачать Python. Поставьте вручную: https://www.python.org/downloads/ (галочка «Add python.exe to PATH») и запустите run.bat снова.'
        }
    }
    Say 'Ставлю Python только для этого пользователя — 1-2 минуты, появится окно с прогрессом...'
    Start-Process -FilePath $setup -Wait -ArgumentList '/passive', 'InstallAllUsers=0', 'PrependPath=1', 'Include_launcher=1', 'Include_test=0', 'Shortcuts=0'
    $py = Find-Py
    if (-not $py) { Fail 'Python не поставился. Поставьте вручную: https://www.python.org/downloads/ и запустите run.bat снова.' }
}
Say "Python: $py"

# ------------------------------------------------------------------ .venv + зависимости
Show-Stage 2 'Библиотеки'
if (-not $hasVenv) {
    Say 'Создаю виртуальное окружение...'
    & $py -m venv .venv
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $vpy)) { Fail 'Не получилось создать .venv — текст ошибки выше.' }
    & $vpy -m pip install --disable-pip-version-check --upgrade pip
}
# Зависимости — заново, только если список изменился с прошлой установки.
if (-not $same) {
    Say 'Ставлю зависимости (видно ход установки, обычно меньше минуты)...'
    & $vpy -m pip install --disable-pip-version-check -r $req
    if ($LASTEXITCODE -ne 0) { Fail 'Зависимости не поставились — текст ошибки выше.' }
    Copy-Item -LiteralPath $req -Destination $mark -Force
}

# ------------------------------------------------------------------ adb
Show-Stage 3 'Телефоны'
if (Get-Command adb -CommandType Application -ErrorAction SilentlyContinue) {
    # уже в PATH
} elseif ($sdkAdb -and (Test-Path -LiteralPath $sdkAdb)) {
    Add-ToPath (Split-Path $sdkAdb)
} elseif (Test-Path -LiteralPath (Join-Path $deps "platform-tools/$adbExe")) {
    Add-ToPath (Join-Path $deps 'platform-tools')
} else {
    $plat = if ($win) { 'windows' } elseif ($IsMacOS) { 'darwin' } else { 'linux' }
    Say 'Скачиваю adb (Android platform-tools) в .deps...'
    New-Item -ItemType Directory -Force -Path $deps | Out-Null
    $zip = Join-Path $deps 'pt.zip'
    if (Get-File "https://dl.google.com/android/repository/platform-tools-latest-$plat.zip" $zip) {
        $unpack = Join-Path $deps ('pt-unpack-' + [guid]::NewGuid().ToString('N'))
        try {
            Expand-Archive -LiteralPath $zip -DestinationPath $unpack -Force -ErrorAction Stop
            $extracted = Join-Path $unpack 'platform-tools'
            if (-not (Test-Path -LiteralPath (Join-Path $extracted $adbExe) -PathType Leaf)) { throw 'adb missing from archive' }
            $platformTools = Join-Path $deps 'platform-tools'
            if (Test-Path -LiteralPath $platformTools) { Remove-Item -LiteralPath $platformTools -Recurse -Force -ErrorAction Stop }
            Move-Item -LiteralPath $extracted -Destination $platformTools -ErrorAction Stop
            if (-not $win) { & chmod +x (Join-Path $platformTools 'adb') }
            Add-ToPath $platformTools
        } catch {
            Warn 'Не удалось подготовить adb — телефоны пока недоступны. При следующем запуске повторим загрузку.'
        } finally {
            Remove-Item -LiteralPath $unpack -Recurse -Force -ErrorAction SilentlyContinue
            Remove-Item -LiteralPath $zip -Force -ErrorAction SilentlyContinue
        }
    } else {
        # Ферма всё равно стартует, просто без телефонов; в следующий раз попробуем снова.
        Warn 'adb скачать не удалось — телефоны не будут видны. Вручную: https://developer.android.com/tools/releases/platform-tools'
    }
}

# ------------------------------------------------------------------ scrcpy (необязательно)
if (-not (Get-Command scrcpy -CommandType Application -ErrorAction SilentlyContinue)) {
    if (Test-Path -LiteralPath (Join-Path $scr 'scrcpy.exe')) {
        Add-ToPathEnd $scr
    } elseif ($minimal) {
        Say 'Пропускаю загрузку scrcpy.'
    } elseif ($win) {
        Say 'Скачиваю scrcpy (кнопка «В окне») в .deps...'
        try {
            # Последний релиз — через API GitHub; не ответил (лимит запросов,
            # прокси) — проверенная версия по прямой ссылке.
            $link = 'https://github.com/Genymobile/scrcpy/releases/download/v3.1/scrcpy-win64-v3.1.zip'
            try {
                $rel = Invoke-RestMethod -Uri 'https://api.github.com/repos/Genymobile/scrcpy/releases/latest' -UseBasicParsing
                $asset = $rel.assets | Where-Object { $_.name -like 'scrcpy-win64-*.zip' } | Select-Object -First 1
                if ($asset) {
                    $link = $asset.browser_download_url
                    if ($asset.size -gt 0) { Say "Архив scrcpy · $(Format-Size $asset.size)" }
                }
            } catch {}
            New-Item -ItemType Directory -Force -Path $deps | Out-Null
            $zip = Join-Path $deps 'scrcpy.zip'
            $tmp = Join-Path $deps ('scrcpy-unpack-' + [guid]::NewGuid().ToString('N'))
            if (-not (Get-File $link $zip)) { throw 'download' }
            Expand-Archive -LiteralPath $zip -DestinationPath $tmp -Force -ErrorAction Stop
            $inner = Get-ChildItem -LiteralPath $tmp -Directory | Select-Object -First 1
            if (-not $inner -or -not (Test-Path -LiteralPath (Join-Path $inner.FullName 'scrcpy.exe') -PathType Leaf)) { throw 'scrcpy missing from archive' }
            if (Test-Path -LiteralPath $scr) { Remove-Item -LiteralPath $scr -Recurse -Force -ErrorAction Stop }
            Move-Item -LiteralPath $inner.FullName -Destination $scr -ErrorAction Stop
            Remove-Item -LiteralPath $tmp, $zip -Recurse -Force
            Add-ToPathEnd $scr
        } catch {
            Warn 'scrcpy скачать не удалось — кнопка «В окне» будет недоступна, остальное работает.'
        } finally {
            if ($tmp) { Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue }
        }
    } else {
        Write-Host '[i] scrcpy не найден — кнопка «В окне» будет недоступна (brew install scrcpy / sudo apt install scrcpy).'
    }
}

# В архиве scrcpy лежит свой adb.exe. Две разные версии adb на одном
# компьютере перезапускают друг другу сервер, и телефоны «отваливаются».
# Поэтому папка scrcpy — в конце PATH, а scrcpy через ADB получает тот же adb,
# что и ферма (его adb — только запасной, если основной скачать не удалось).
$adbCmd = Get-Command adb -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
if ($adbCmd) { $env:ADB = $adbCmd.Source; $env:ADB_PATH = $adbCmd.Source }

# ------------------------------------------------------------------ запуск
$hostName = if ($env:FARM_HOST) { $env:FARM_HOST } else { '127.0.0.1' }
$port = if ($env:FARM_PORT) { $env:FARM_PORT } else { '8777' }
Show-Stage 4 'HTTPS'
# Ошибка сертификата не должна останавливать старый сервер или включать HTTP.
& $vpy (Join-Path $PSScriptRoot 'backend/tools/setup_https.py') --bootstrap
if ($LASTEXITCODE -ne 0) { Fail 'HTTPS не настроен — исправьте ошибку выше.' }
Push-Location (Join-Path $PSScriptRoot 'backend')
try { $url = & $vpy -m farm.tls; $tlsExit = $LASTEXITCODE }
finally { Pop-Location }
if ($tlsExit -ne 0) { Fail 'Проверка HTTPS не прошла.' }
Show-Stage 5 'Запуск'
# Старый сервер этой папки останавливаем сами (иначе новый не займёт порт или
# два сервера делили бы телефоны). Чужие программы не трогаем: только процессы
# `farm.server` из нашего .venv.
if ($win) {
    $old = Get-CimInstance Win32_Process -Filter "Name like 'python%'" -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -like '*farm.server*' -and $_.ExecutablePath -like "$PSScriptRoot*" -and $_.ProcessId -ne $PID }
    foreach ($p in $old) {
        Say "Останавливаю старый сервер фермы (pid $($p.ProcessId))"
        Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
    }
    if ($old) { Start-Sleep -Milliseconds 800 }
}
Say "Ферма поднимается на $url  (остановить — Ctrl+C)"
if ($win) { Start-Process $url }
# Журнал нужен для установки; логи сервера в него не пишем — иначе PowerShell
# красит их красным, как будто это ошибки.
try { Stop-Transcript | Out-Null } catch {}
Set-Location -LiteralPath (Join-Path $PSScriptRoot 'backend')
& $vpy -m farm.server
exit $LASTEXITCODE
