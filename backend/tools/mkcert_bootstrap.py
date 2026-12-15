"""Pinned portable mkcert; no package manager or implicit trust installation."""
from __future__ import annotations

import hashlib
from http.client import HTTPException
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.error import URLError
from urllib.request import urlopen

VERSION = "1.4.4"
URL = "https://github.com/FiloSottile/mkcert/releases/download/v1.4.4/mkcert-v1.4.4-{target}"
# Windows: microsoft/winget-pkgs manifests/f/FiloSottile/mkcert/1.4.4.
# Unix: SHA256 of the official release assets above, verified 2026-12-02.
# These are fixed release pins, never hashes fetched alongside an installation.
HASHES = {
    "windows-amd64.exe": "d2660b50a9ed59eada480750561c96abc2ed4c9a38c6a24d93e30e0977631398",
    "windows-arm64.exe": "793747256c562622d40127c8080df26add2fb44c50906ce9db63b42a5280582e",
    "darwin-amd64": "a32dfab51f1845d51e810db8e47dcf0e6b51ae3422426514bf5a2b8302e97d4e",
    "darwin-arm64": "c8af0df44bce04359794dad8ea28d750437411d632748049d08644ffb66a60c6",
    "linux-amd64": "6d31c65b03972c6dc4a14ab429f2928300518b26503f58723e532d1b0a3bbb52",
    "linux-arm64": "b98f2cc69fd9147fe4d405d859c57504571adec0d3611c3eefd04107c7ac00d0",
}
SOCKET_TIMEOUT = 10
DOWNLOAD_BUDGET = 60
MAX_BYTES = 16 * 1024 * 1024
TRUST_TIMEOUT = 120


def is_windows() -> bool:
    return sys.platform == "win32"


def architecture() -> str:
    native = (os.environ.get("PROCESSOR_ARCHITEW6432") or
              os.environ.get("PROCESSOR_ARCHITECTURE") or platform.machine()) if is_windows() else platform.machine()
    arch = {"amd64": "amd64", "x86_64": "amd64", "arm64": "arm64", "aarch64": "arm64"}.get(native.lower())
    if not arch:
        raise ValueError(f"Автоустановка mkcert не поддерживает архитектуру {native}. Нужна amd64 или arm64.")
    return arch


def target_name() -> str:
    system = "windows" if is_windows() else {"darwin": "darwin", "linux": "linux"}.get(sys.platform)
    if not system:
        raise ValueError("Автоустановка mkcert поддерживает только Windows, macOS и Linux.")
    return f"{system}-{architecture()}" + (".exe" if system == "windows" else "")


def _verify(path: Path, target: str) -> None:
    if path.stat().st_size > MAX_BYTES or hashlib.sha256(path.read_bytes()).hexdigest() != HASHES[target]:
        raise ValueError("Проверка SHA256 mkcert не прошла. Файл не запущен; повторите запуск после проверки подключения.")


def _megabytes(size: int) -> str:
    return f"{size / 1_000_000:.2f}".replace(".", ",") + " МБ"


class _DownloadProgress:
    """Content-Length is a display hint only. Trust the counted bytes and pinned hash."""

    def __init__(self, response):
        headers = getattr(response, "headers", None)
        raw = str(headers.get("Content-Length", "") if headers else "").strip()
        length = int(raw) if raw.isascii() and raw.isdigit() and len(raw) <= 10 else 0
        self.total = length if 0 < length <= MAX_BYTES else None
        self.tty = bool(sys.stdout and sys.stdout.isatty())
        self.width = 0
        self.last = 0
        self.next_at = 0.0
        if self.total:
            self._show(0)

    def _show(self, size: int) -> None:
        line = "  mkcert  "
        if self.total:
            # Reserve 100% for the verified file, even if the header was wrong.
            pct = min(99, size * 100 // self.total)
            filled = pct // 5
            if self.tty:
                line += "[" + "#" * filled + "-" * (20 - filled) + "] "
            line += f"{pct:3}%  {_megabytes(size)} / {_megabytes(self.total)}"
        else:
            line += f"получено {_megabytes(size)}"
        if self.tty:
            print("\r" + line.ljust(self.width), end="", flush=True)
            self.width = len(line)
        else:
            print(line, flush=True)
        self.last = size

    def update(self, size: int, now: float) -> None:
        if self.total and size > self.total:
            self.total = None
        if self.tty:
            if self.last and now < self.next_at:
                return
            self.next_at = now + 0.1
        elif self.last and size - self.last < (self.total // 4 if self.total else 1_000_000):
            return
        self._show(size)

    def verified(self, size: int) -> None:
        bar = "\r  mkcert  [####################] " if self.tty else "  mkcert  "
        count = f"{size:,}".replace(",", " ")
        print(f"{bar}100%  {_megabytes(size)} ({count} байт)  SHA256 OK", flush=True)
        self.width = 0

    def close(self) -> None:
        if self.width:
            print(flush=True)  # Keep a failure message off the live progress line.


def ensure_mkcert(repo: Path) -> str:
    local = Path(repo) / ".deps" / "mkcert" / ("mkcert.exe" if is_windows() else "mkcert")
    installed = shutil.which("mkcert")
    if installed and Path(installed).resolve() != local.resolve():
        return installed  # User-installed PATH tools retain their existing trust model.
    target = target_name()
    if local.exists():
        try:
            _verify(local, target)
        except ValueError:
            print("Локальная копия mkcert повреждена или для другой платформы — скачиваю проверенную заново.")
        else:
            if not is_windows(): local.chmod(0o755)
            return str(local)
    local.parent.mkdir(parents=True, exist_ok=True)
    part = None
    progress = None
    print(f"Скачиваю mkcert {VERSION} ({target}) с официального GitHub…", flush=True)
    try:
        deadline = time.monotonic() + DOWNLOAD_BUDGET
        with tempfile.NamedTemporaryFile(dir=local.parent, suffix=".part", delete=False) as output:
            part = Path(output.name)
            with urlopen(URL.format(target=target), timeout=SOCKET_TIMEOUT) as response:
                if not response.geturl().startswith("https://"):
                    raise ValueError("Загрузка mkcert перенаправлена на незащищённый адрес.")
                progress = _DownloadProgress(response)
                size = 0
                while True:
                    # read1 performs a bounded socket read rather than waiting to fill a
                    # whole chunk. The deadline permits at most one final 10s socket wait.
                    now = time.monotonic()
                    if now >= deadline:
                        raise ValueError("Истекло время скачивания mkcert. Повторите запуск.")
                    chunk = response.read1(65536)
                    if not chunk: break
                    size += len(chunk)
                    if size > MAX_BYTES:
                        raise ValueError("Размер скачанного mkcert превышает допустимый предел.")
                    output.write(chunk)
                    progress.update(size, now)
        _verify(part, target)
        if not is_windows(): part.chmod(0o755)
        os.replace(part, local)
        progress.verified(size)
    except (OSError, URLError, HTTPException) as exc:
        raise ValueError("Не удалось скачать mkcert с GitHub. Проверьте подключение и повторите запуск.") from exc
    finally:
        if part is not None:
            part.unlink(missing_ok=True)
        if progress is not None:
            progress.close()
    return str(local)


def bootstrap(repo: Path) -> str:
    if not is_windows() and sys.platform not in {"darwin", "linux"}:
        raise ValueError("Автоустановка mkcert поддерживает только Windows, macOS и Linux.")
    exe = ensure_mkcert(repo)
    if sys.platform == "linux" and not is_windows() and not shutil.which("certutil"):
        raise ValueError("Для доверия mkcert нужен certutil: libnss3-tools (apt), nss-tools (dnf) или nss (pacman). Повторите запуск через run.sh.")
    print("Для HTTPS нужно добавить локальный центр сертификации mkcert в доверенные. "
          "Он сможет выпускать сертификаты, которым доверяет этот компьютер. "
          "Закрытый ключ центра остаётся локально; не передавайте его другим людям.")
    if is_windows():
        print("Windows: доверие добавляется для текущего пользователя.")
    else:
        print("macOS/Linux: система может запросить пароль для изменения хранилища доверия.")
    try:
        consent = input("Разрешить установку доверия? [да/y/yes, Enter — отмена]: ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        consent = ""
    if consent not in {"да", "y", "yes"}:
        raise ValueError("Установка доверия отменена. HTTPS не настроен; сервер не запущен.")
    # Chromium on Linux also uses NSS; macOS/Windows use their OS stores.
    env = dict(os.environ, TRUST_STORES="system,nss" if sys.platform == "linux" and not is_windows() else "system")
    try:
        subprocess.run([exe, "-install"], check=True, timeout=TRUST_TIMEOUT, env=env)
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError("Не удалось установить доверие mkcert. Проверьте системный запрос и повторите запуск; HTTPS не отключён.") from exc
    return exe


def bootstrap_windows(repo: Path) -> str:
    if not is_windows():
        raise ValueError("Параметр --bootstrap-windows разрешён только на Windows.")
    return bootstrap(repo)
