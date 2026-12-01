"""Artifact route must stay inside the exact job, including sibling links."""
from pathlib import Path

import pytest
from fastapi import HTTPException
from farm import config
from farm.api import jobs as api


@pytest.fixture
def artifacts(tmp_path, monkeypatch):
    root = tmp_path / 'artifacts'
    root.mkdir()
    monkeypatch.setattr(config, 'ARTIFACTS_DIR', root)
    for jid in ('aaaaaa', 'bbbbbb'):
        (root / jid).mkdir()
        (root / jid / 'step_01.jpg').write_bytes(b'jpg')
    return root


@pytest.mark.parametrize('job,name', [('aaaaaa', '../bbbbbb/step_01.jpg'),
    ('aaaaaa', '..\\bbbbbb\\step_01.jpg'), ('aaaaaa', 'x\x00.jpg'),
    ('aaaaaa/../bbbbbb', 'step_01.jpg'), ('aaaaaa', '.'), ('../bbbbbb', 'step_01.jpg')])
def test_path_segments_rejected(artifacts, job, name):
    with pytest.raises(HTTPException) as exc: api.artifact(job, name)
    assert exc.value.status_code in (400, 404)


@pytest.mark.parametrize('target', ['sibling', 'outside'])
def test_file_symlinks_rejected(artifacts, tmp_path, target):
    external = tmp_path / 'external.jpg'
    external.write_bytes(b'outside')
    path = artifacts / 'aaaaaa' / 'link.jpg'
    path.symlink_to(artifacts / 'bbbbbb' / 'step_01.jpg' if target == 'sibling' else external)
    with pytest.raises(HTTPException) as exc: api.artifact('aaaaaa', 'link.jpg')
    assert exc.value.status_code == 404


def test_job_directory_symlink_rejected(artifacts):
    (artifacts / 'cccccc').symlink_to(artifacts / 'bbbbbb', target_is_directory=True)
    with pytest.raises(HTTPException) as exc: api.artifact('cccccc', 'step_01.jpg')
    assert exc.value.status_code == 404


def test_valid_file_headers_and_missing_file(artifacts):
    response = api.artifact('aaaaaa', 'step_01.jpg')
    assert Path(response.path) == artifacts / 'aaaaaa' / 'step_01.jpg'
    assert response.headers['content-security-policy'] == 'sandbox'
    assert response.headers['x-content-type-options'] == 'nosniff'
    with pytest.raises(HTTPException) as exc: api.artifact('aaaaaa', 'missing.jpg')
    assert exc.value.status_code == 404
