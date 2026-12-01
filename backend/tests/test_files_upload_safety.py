"""Upload must establish a free destination before any push can overwrite data."""
import asyncio

import pytest
from fastapi import HTTPException
from farm.api import files


@pytest.mark.parametrize('listing', [None, 'photo.jpg\n'])
def test_upload_does_not_overwrite_existing_file_when_listing_fails(tmp_path, monkeypatch, listing):
    source = tmp_path / 'upload' / 'photo.jpg'
    source.parent.mkdir()
    source.write_bytes(b'NEW UPLOAD')
    remote = {'/sdcard/DCIM/photo.jpg': b'ORIGINAL PHOTO'}

    async def receive(request, name):
        return source

    def list_files(*args, **kwargs):
        if listing is None:
            raise files.adb.AdbError('transient listing timeout')
        return listing

    def push(args, *, serial, timeout):
        assert serial == 'fixture'
        assert args[0] == 'push'
        remote[args[2]] = source.read_bytes()

    monkeypatch.setattr(files, '_require_online', lambda _: None)
    monkeypatch.setattr(files, '_upload', receive)
    monkeypatch.setattr(files.adb, 'shell', list_files)
    monkeypatch.setattr(files.adb, 'raw', push)
    monkeypatch.setattr(files, '_scan', lambda *_: None)
    if listing is None:
        with pytest.raises(HTTPException) as error:
            asyncio.run(files.upload('fixture', object(), '/sdcard/DCIM', 'photo.jpg'))
        assert error.value.status_code == 503
        assert len(remote) == 1
    else:
        response = asyncio.run(files.upload('fixture', object(), '/sdcard/DCIM', 'photo.jpg'))
        assert response['path'] == '/sdcard/DCIM/photo (2).jpg'
        assert remote['/sdcard/DCIM/photo (2).jpg'] == b'NEW UPLOAD'
    assert remote['/sdcard/DCIM/photo.jpg'] == b'ORIGINAL PHOTO'
    assert not source.exists(), 'temporary upload must be discarded on both success and failure'
