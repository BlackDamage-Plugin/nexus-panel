import copy
import pytest
from tools.hydra.build_source import allowed_uri, build

URI = 'https://archive.org/download/test-item/windows.zip'
DATE = '2026-12-18T00:00:00.000Z'


def fixture():
    # Synthetic fixtures only; these are never published as download links.
    rows = [dict(title='Test', canonicalId='test', platform='windows',
                 fileSize='1.00 GB', uploadDate=DATE, uris=[URI])]
    proof = {URI: dict(status='verified', checkedAt=DATE,
                       contentConfirmed=True, sourcePage='https://example.org/test')}
    return rows, proof


@pytest.mark.parametrize('uri', [
    'http://gofile.io/d/a', 'https://mega.nz/file/a',
    'https://gofile.io.evil.test/d/a', 'https://gofile.io@evil.test/d/a',
    'https://archive.org/download/item', 'https://pixeldrain.com/u/a.torrent',
    'https://gofile.io:444/d/a', 'magnet:?xt=urn:btih:invalid',
    'https://drive.google.com/a', None,
])
def test_disallowed(uri):
    assert not allowed_uri(uri)


@pytest.mark.parametrize('uri', [URI, 'https://gofile.io/d/abc',
    'https://www.mediafire.com/file/abc/game.zip/file',
    'magnet:?xt=urn:btih:' + 'a' * 40])
def test_allowed(uri):
    assert allowed_uri(uri)


def test_build():
    rows, proof = fixture()
    result = build(rows, proof, minimum=1)
    assert len(result['downloads']) == 1
    assert set(result['downloads'][0]) == {'title', 'fileSize', 'uploadDate', 'uris'}


def test_default_minimum():
    with pytest.raises(ValueError, match='Minimum 100'):
        build(*fixture())


@pytest.mark.parametrize('field,value', [('uploadDate', '2026-12-18'),
    ('fileSize', 'unknown'), ('platform', 'linux'), ('canonicalId', '')])
def test_metadata(field, value):
    rows, proof = fixture()
    rows[0][field] = value
    with pytest.raises(ValueError):
        build(rows, proof, minimum=1)


def test_renamed_duplicate():
    rows, proof = fixture()
    other = copy.deepcopy(rows[0])
    other['title'] = 'Another edition'
    rows.append(other)
    with pytest.raises(ValueError, match='canonical identity'):
        build(rows, proof, minimum=1)


def test_no_proof():
    rows, _ = fixture()
    with pytest.raises(ValueError, match='evidence'):
        build(rows, {}, minimum=1)


def test_http_success_is_not_verification():
    rows, proof = fixture()
    proof[URI]['contentConfirmed'] = False
    with pytest.raises(ValueError, match='evidence'):
        build(rows, proof, minimum=1)
