import base64
import json
from pathlib import Path

import httpx
import pytest


def test_environment_prefers_process_then_root_then_legacy(tmp_path, monkeypatch):
    from backend.paths import load_environment
    (tmp_path / 'server').mkdir()
    (tmp_path / '.env').write_text('LAYOUT_FIRST=root\nLAYOUT_PROCESS=file\n', encoding='utf-8')
    (tmp_path / 'server' / '.env').write_text('LAYOUT_FIRST=legacy\nLAYOUT_OLD=retained\n', encoding='utf-8')
    monkeypatch.delenv('LAYOUT_FIRST', raising=False)
    monkeypatch.delenv('LAYOUT_OLD', raising=False)
    monkeypatch.setenv('LAYOUT_PROCESS', 'process')
    load_environment(tmp_path)
    import os
    assert os.environ['LAYOUT_FIRST'] == 'root'
    assert os.environ['LAYOUT_OLD'] == 'retained'
    assert os.environ['LAYOUT_PROCESS'] == 'process'


def test_runtime_paths_default_to_data_and_retain_legacy_key(tmp_path, monkeypatch):
    from backend import paths
    from backend.secrets import seal, unseal
    from backend.storage import RecordStore
    monkeypatch.setattr(paths, 'ROOT', tmp_path)
    monkeypatch.delenv('QA_DATA_DIR', raising=False)
    monkeypatch.delenv('ENCRYPTION_KEY', raising=False)
    monkeypatch.delenv('OIDC_ISSUER', raising=False)
    old = tmp_path / 'server' / 'data' / 'encryption.key'
    old.parent.mkdir(parents=True)
    encoded = base64.b64encode(b'x' * 32).decode()
    old.write_text(encoded, encoding='ascii')
    encrypted = seal({'cookies': ['saved-session']}, 'local:session', encoded)
    assert paths.data_root() == tmp_path / 'data'
    assert unseal(encrypted, 'local:session', RecordStore()._secret_key()) == {'cookies': ['saved-session']}
    assert not (tmp_path / 'data' / 'encryption.key').exists()
    current = tmp_path / 'data' / 'encryption.key'
    current.parent.mkdir(parents=True)
    current.write_text(base64.b64encode(b'y' * 32).decode(), encoding='ascii')
    with pytest.raises(ValueError, match='conflict'):
        paths.encryption_key_path()


def test_custom_data_path_and_artifact_traversal(tmp_path, monkeypatch):
    from backend import paths
    monkeypatch.setenv('QA_DATA_DIR', 'runtime')
    assert paths.data_root(tmp_path) == tmp_path / 'runtime'
    for value in ('../secret', '..\\secret', '/secret'):
        with pytest.raises(ValueError):
            paths.artifact_paths('screenshots', value, tmp_path)


def test_layout_copy_is_idempotent_and_preserves_originals(tmp_path, monkeypatch):
    from backend.migrate_layout import migrate_layout
    legacy = tmp_path / 'server'
    (legacy / 'data' / 'screenshots').mkdir(parents=True)
    (legacy / '.env').write_text('PRIVATE=value\n', encoding='utf-8')
    (legacy / 'data' / 'encryption.key').write_bytes(b'original-key')
    (legacy / 'data' / 'screenshots' / 'old.png').write_bytes(b'original-png')
    dry = migrate_layout(tmp_path)
    assert dry['copied'] == 0 and dry['pending'] == 3
    assert not (tmp_path / '.env').exists()
    applied = migrate_layout(tmp_path, apply=True)
    assert applied['copied'] == 3
    assert (tmp_path / '.env').read_bytes() == (legacy / '.env').read_bytes()
    assert (tmp_path / 'data' / 'encryption.key').read_bytes() == b'original-key'
    assert (tmp_path / 'data' / 'screenshots' / 'old.png').read_bytes() == b'original-png'
    assert migrate_layout(tmp_path, apply=True)['copied'] == 0
    assert (legacy / 'data' / 'encryption.key').read_bytes() == b'original-key'


def test_layout_copy_preflights_conflicts_without_overwriting(tmp_path):
    from backend.migrate_layout import migrate_layout
    (tmp_path / 'server' / 'data').mkdir(parents=True)
    (tmp_path / 'server' / '.env').write_text('A=legacy')
    (tmp_path / 'server' / 'data' / 'encryption.key').write_bytes(b'old')
    (tmp_path / 'data').mkdir()
    (tmp_path / 'data' / 'encryption.key').write_bytes(b'new')
    with pytest.raises(ValueError, match='conflict'):
        migrate_layout(tmp_path, apply=True)
    assert not (tmp_path / '.env').exists()
    assert (tmp_path / 'data' / 'encryption.key').read_bytes() == b'new'


@pytest.mark.asyncio
@pytest.mark.parametrize('folder,suffix', [('screenshots', 'png'), ('traces', 'zip'), ('visual', 'png')])
async def test_artifact_api_serves_new_and_old_locations(tmp_path, monkeypatch, folder, suffix):
    from backend.app import create_app
    from backend.tests.test_api import MemoryStore
    monkeypatch.delenv('QA_DATA_DIR', raising=False)
    monkeypatch.setattr('backend.app.ROOT', tmp_path)
    for base, filename in [('data', 'new'), ('server/data', 'old')]:
        directory = tmp_path / base / folder
        directory.mkdir(parents=True)
        (directory / f'{filename}.{suffix}').write_bytes(filename.encode())
    app = create_app(store=MemoryStore(), start_worker=False)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://api.test') as client:
        assert (await client.get(f'/{folder}/new.{suffix}')).content == b'new'
        assert (await client.get(f'/{folder}/old.{suffix}')).content == b'old'
        assert (await client.get(f'/{folder}/..%2F.env')).status_code == 404


@pytest.mark.asyncio
async def test_existing_visual_baseline_is_reused_and_reset_removes_both_copies(tmp_path, monkeypatch):
    from backend import paths, visual_regression
    from backend.tests.test_visual_regression import png
    monkeypatch.setattr(paths, 'ROOT', tmp_path)
    monkeypatch.delenv('QA_DATA_DIR', raising=False)
    monkeypatch.setattr(visual_regression, 'VISUAL_DIR', tmp_path / 'data' / 'visual')
    legacy = tmp_path / 'server' / 'data' / 'visual'
    legacy.mkdir(parents=True)
    identity = '00000000-0000-0000-0000-000000000001'
    key = identity + '-original'
    (legacy / (key + '-baseline.png')).write_bytes(png('green'))
    (legacy / (key + '.json')).write_text(json.dumps({'targetUrl': 'https://example.com/'}))
    class Page:
        async def screenshot(self, **_): return png('green')
    result = await visual_regression.check_visual(Page(), test_id=identity, target_url='https://example.com/')
    assert result['status'] == 'matched'
    assert not (tmp_path / 'data' / 'visual' / (key + '-baseline.png')).exists()
    current = tmp_path / 'data' / 'visual'
    for suffix in ('-baseline.png', '.json'):
        (current / (key + suffix)).write_bytes((legacy / (key + suffix)).read_bytes())
    from backend.app import create_app
    from backend.tests.test_api import MemoryStore
    monkeypatch.setattr('backend.app.ROOT', tmp_path)
    store = MemoryStore()
    await store.put_record('test', identity, {'id': identity, 'variant': 'original'})
    app = create_app(store=store, start_worker=False)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://api.test') as client:
        assert (await client.delete(f'/tests/{identity}/visual-baseline')).status_code == 200
    assert all(not (directory / (key + suffix)).exists()
        for directory in (current, legacy) for suffix in ('-baseline.png', '.json'))


def test_no_express_runtime_is_required_by_project_tooling():
    root = Path(__file__).resolve().parents[2]
    package = json.loads((root / 'package.json').read_text())
    assert 'server' not in package['workspaces']
    assert '@playwright/test' in package['devDependencies']
    assert not (root / 'server' / 'src').exists()
    assert (root / 'backend' / 'migrations' / '001_initial.sql').is_file()
    assert 'server/test' not in (root / '.github' / 'workflows' / 'ci.yml').read_text()


@pytest.mark.asyncio
async def test_layout_copy_preserves_encrypted_postgres_records_and_saved_plans(tmp_path, monkeypatch):
    import os
    import uuid
    from backend import paths
    from backend.migrate_layout import migrate_layout
    from backend.storage import RecordStore
    url = os.getenv('QA_TEST_DATABASE_URL')
    if not url: pytest.skip('Requires isolated QA_TEST_DATABASE_URL')
    monkeypatch.setattr(paths, 'ROOT', tmp_path)
    for key in ('QA_DATA_DIR', 'ENCRYPTION_KEY', 'OIDC_ISSUER'):
        monkeypatch.delenv(key, raising=False)
    old = tmp_path / 'server' / 'data' / 'encryption.key'
    old.parent.mkdir(parents=True)
    old.write_bytes(base64.b64encode(b'k' * 32))
    team = 'layout-' + uuid.uuid4().hex
    before, after = RecordStore(url, team), RecordStore(url, team)
    plan = {'id': 'saved', 'plan': {'version': 3, 'digest': 'unchanged', 'steps': []}}
    try:
        await before.initialize()
        await before.put_secret('login', {'cookies': [{'name': 'fixture-session', 'value': 'private'}]})
        await before.put_record('test', 'saved', plan)
        encrypted = await before.get_record('secret', 'login')
        await before.close()
        assert migrate_layout(tmp_path, apply=True)['copied'] == 1
        await after.initialize()
        assert (await after.read_secret('login'))['cookies'][0]['value'] == 'private'
        assert await after.get_record('secret', 'login') == encrypted
        assert await after.get_record('test', 'saved') == plan
    finally:
        pool = await after._pool()
        await pool.execute('DELETE FROM records WHERE team_id=$1', team)
        await pool.execute('DELETE FROM teams WHERE id=$1', team)
        await after.close()
        if before.pool and not before.pool.is_closing(): await before.close()
