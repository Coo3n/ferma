"""Simulated responses only. No network, process launch or trust changes."""
import hashlib
import io
from pathlib import Path

import pytest

from tools import mkcert_bootstrap as boot


class Download(io.BytesIO):
    def __init__(self, data, length):
        super().__init__(data)
        self.headers = {} if length is None else {"Content-Length": length}

    def geturl(self):
        return "https://example.invalid/mock"


@pytest.fixture
def simulate(monkeypatch, tmp_path):
    payload = b"x" * 2_500_000
    monkeypatch.setattr(boot.shutil, "which", lambda _: None)
    monkeypatch.setattr(boot.subprocess, "run", lambda *a, **k: pytest.fail("unexpected process"))

    def run(*, tty=False, platform="darwin", length="2500000", valid=True):
        stream = io.StringIO()
        stream.isatty = lambda: tty
        monkeypatch.setattr(boot.sys, "stdout", stream)
        monkeypatch.setattr(boot.sys, "platform", platform)
        monkeypatch.setattr(boot, "architecture", lambda: "arm64")
        monkeypatch.setitem(boot.HASHES, boot.target_name(), hashlib.sha256(payload).hexdigest())
        response = Download(payload if valid else b"corrupt", length)
        monkeypatch.setattr(boot, "urlopen", lambda *a, **k: response)
        if valid:
            path = Path(boot.ensure_mkcert(tmp_path))
            assert path.read_bytes() == payload
            assert path.name == ("mkcert.exe" if platform == "win32" else "mkcert")
            output = stream.getvalue()
            assert boot.ensure_mkcert(tmp_path) == str(path)
            assert stream.getvalue() == output  # A verified cache is not a new download.
        else:
            with pytest.raises(ValueError, match="SHA256"):
                boot.ensure_mkcert(tmp_path)
            assert not list((tmp_path / ".deps/mkcert").iterdir())
        return stream.getvalue()

    return run


@pytest.mark.parametrize("platform", ["win32", "darwin"])
@pytest.mark.parametrize("tty", [True, False])
def test_known_size_and_verified_total(simulate, platform, tty):
    text = simulate(platform=platform, tty=tty)
    assert "0,00 МБ / 2,50 МБ" in text
    assert "0,07 МБ / 2,50 МБ" in text
    assert text.count("100%") == 1
    assert text.endswith("100%  2,50 МБ (2 500 000 байт)  SHA256 OK\n")
    if tty:
        assert "\r" in text and "[####################]" in text
        assert text.count("\n") == 2
    else:
        assert "\r" not in text and "[" not in text
        assert 4 <= len(text.splitlines()) <= 8


@pytest.mark.parametrize("length", [None, "0", "-1", "unknown", "5" * 5000, str(boot.MAX_BYTES + 1)])
def test_absent_or_invalid_length_shows_received_bytes(simulate, length):
    text = simulate(length=length)
    assert "получено 0,07 МБ" in text
    assert " / " not in text
    assert "2 500 000 байт" in text


def test_wrong_length_does_not_override_real_size_or_hash(simulate):
    text = simulate(length="120")
    assert "получено" in text
    assert text.count("100%") == 1
    assert "2,50 МБ (2 500 000 байт)" in text


@pytest.mark.parametrize("tty", [True, False])
def test_corrupt_payload_never_reports_success(simulate, tty):
    text = simulate(tty=tty, length="7", valid=False)
    assert "100%" not in text and "SHA256 OK" not in text
    assert text.endswith("\n")
