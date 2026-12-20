"""Подтверждённая вставка в режиме «Буфер Android» через локальный scrcpy."""
from __future__ import annotations

import contextlib
import os
from pathlib import Path
import re
import secrets
import shutil
import struct
import subprocess
import time

from .fallback import InputRejected


def _server():
    executable = shutil.which("scrcpy")
    if executable:
        binary = Path(executable)
        paths = [binary.parent / "scrcpy-server", binary.parent / "scrcpy-server.jar",
                 binary.parent.parent / "share/scrcpy/scrcpy-server",
                 binary.resolve().parent.parent / "share/scrcpy/scrcpy-server"]
        if os.getenv("SCRCPY_SERVER_PATH"):
            paths.insert(0, Path(os.environ["SCRCPY_SERVER_PATH"]))
        for path in paths:
            if path.is_file():
                version = subprocess.run([executable, "--version"], capture_output=True,
                                         timeout=4, check=True).stdout.decode(errors="replace")
                found = re.search(r"scrcpy ([34]\.\d+(?:\.\d+)?)\b", version)
                if found:
                    return path, found[1]
    raise InputRejected("Android не подтвердил буфер. Нужен scrcpy 3 или 4. Можно выбрать «Клавиатура».")


def _read(sock, size):
    data = bytearray()
    while len(data) < size:
        chunk = sock.recv(size - len(data))
        if not chunk:
            raise ConnectionError
        data.extend(chunk)
    return bytes(data)


def _store(sock, text):
    # scrcpy ControlMessage SET_CLIPBOARD (paste=false), ACK, GET_CLIPBOARD.
    # https://github.com/Genymobile/scrcpy/blob/master/doc/develop.md
    data = text.encode("utf-8")
    if len(data) > (1 << 18) - 14:
        raise InputRejected("Текст не помещается в буфер scrcpy.")
    sock.sendall(struct.pack(">BQBI", 9, 1, 0, len(data)) + data)
    if _read(sock, 9) != struct.pack(">BQ", 1, 1):
        raise InputRejected("Android не подтвердил запись в буфер.")

    def matches():
        sock.sendall(bytes([8, 0]))
        return _read(sock, 5) == struct.pack(">BI", 0, len(data)) and _read(sock, len(data)) == data
    return matches


@contextlib.contextmanager
def verified_clipboard(device, text):
    """Только канал управления, без передачи изображения и синхронизации буферов."""
    from adbutils import AdbError, Network
    jar, version = _server()
    scid = f"{secrets.randbelow(0x7ffffffe)+1:08x}"
    remote = f"/data/local/tmp/farm-clip-{scid}.jar"
    android = device.adb_device
    android.sync.push(str(jar), remote)
    try:
        # Изолированный сокет конкретного устройства. Таймаут ограничивает
        # время жизни процесса даже при обрыве связи во время подключения.
        cmd = (f"CLASSPATH={remote} timeout 15 app_process / com.genymobile.scrcpy.Server "
               f"{version} scid={scid} tunnel_forward=true audio=false video=false control=true "
               "cleanup=false send_device_meta=false clipboard_autosync=false power_on=false")
        with contextlib.closing(android.shell(cmd, stream=True)):
            deadline = time.monotonic() + 4
            while True:
                try:
                    sock = android.create_connection(Network.LOCAL_ABSTRACT, "scrcpy_" + scid)
                    break
                except AdbError:
                    if time.monotonic() >= deadline:
                        raise InputRejected("Не удалось подключить буфер scrcpy. Выберите «Клавиатура».") from None
                    time.sleep(.08)
            with sock:
                sock.settimeout(3)
                if _read(sock, 1) != bytes(1):
                    raise InputRejected("Нет подтверждения от scrcpy.")
                yield _store(sock, text)
    finally:
        with contextlib.suppress(Exception):
            android.shell(["rm", "-f", remote], timeout=3)
