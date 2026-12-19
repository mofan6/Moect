"""No workstation data or network access is used in these tests."""
import hashlib
import io
import sqlite3
from contextlib import closing
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from wx4.reader import backup_uri
from core.backup_picker import BackupPicker
from core.exporting import FORMATS
from core.online import MAX_FEED
from core.service import Service
from core.version import SOURCE_URLS, VERSION
from tests.test_core import SESSION, USER, fixture


class OfflineDesktop(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.service = Service(Path(__file__).resolve().parents[1]/'ui', self.root/'state')
        self.addCleanup(self.service.shutdown)
        self.service.config['export_dir'] = str(self.root/'exports')

    def test_update_actions_are_unavailable_and_detect_uses_discovered_accounts(self):
        for action in ('update_download', 'update_apply'):
            with self.subTest(action=action), self.assertRaisesRegex(ValueError, '不支持'):
                self.service.call(action, {})
        account = {'dir_name':'wxid_fixture_ab12', 'wxid':'wxid_fixture',
                   'path':'/synthetic/account', 'db_storage':'/synthetic/account/db_storage', 'mtime':1}
        with patch('wx4.paths.list_account_dirs', return_value=[account]), \
             patch('wx4.key.find_weixin_processes', return_value=[{'pid':1, 'mem_kb':1, 'name':'wechat'}]):
            detected = self.service.call('detect', {})
        self.assertTrue(detected['running'])
        self.assertEqual(len(detected['accounts']), 1)
        self.assertFalse(detected['accounts'][0]['connected'])
        self.assertEqual(detected['accounts'][0]['wxid'], 'wxid_fixture')

    def test_connect_creates_live_snapshot_and_logout_keeps_tasks(self):
        fixture_root = self.root/'fixture-db'
        fixture(fixture_root, count=4)
        account = {'dir_name':'wxid_fixture_ab12', 'wxid':USER,
                   'path':str(self.root/'account'), 'db_storage':str(self.root/'account'/'db_storage'), 'mtime':1}
        self.service.accounts = {'synthetic-account': account}
        class FakeExtractor:
            def __init__(self, db_storage, progress=None, cancel=None):
                self.db_storage = db_storage
                self.cancel = cancel or (lambda: None)
                self.db_files = [{'rel':'session/session.db'}]
                self.stats = {}
            def extract(self, save_to=None):
                Path(save_to).write_text(json.dumps({
                    '_db_storage': self.db_storage,
                    'session/session.db': {'enc_key': '11'*32, 'salt': '22'*16},
                }), encoding='utf-8')
                return {'session/session.db': '11'*32}
        def fake_decrypt(keys, db_storage, destination, progress=None, cancel=None):
            if progress: progress('copy')
            shutil.copytree(fixture_root, destination)
            return {'ok': list(keys), 'failed': [], 'skipped': []}
        with patch('wx4.key.KeyExtractor', FakeExtractor), \
             patch('wx4.decrypt.decrypt_all', side_effect=fake_decrypt), \
             patch('wx4.key.find_weixin_processes', return_value=[]):
            job = self.service.call('connect', {'accountId':'synthetic-account'})['job']
            self.service.pool.submit(lambda: None).result(timeout=30)
            task = next(t for t in self.service.config['tasks'] if t['id'] == job)
            self.assertEqual(task['status'], 'completed', task['detail'])
            live = self.service.state()['library']
            self.assertTrue(live['live'])
            self.assertEqual(self.service.call('sessions', {})[0]['username'], SESSION)
            self.service.call('logout', {})
            self.assertIsNone(self.service.state()['library'])
            self.assertTrue(any(t['id'] == job for t in self.service.config['tasks']))

    def test_backup_and_demo_all_eight_exports_and_restore(self):
        db = self.root/'合成备份'/'db_storage'
        fixture(db, count=14)
        before = {p: p.read_bytes() for p in db.rglob('*.db')}
        view = self.service.import_archive(db, media_dir=str(db.parent), wxid=USER)
        self.assertFalse(view['library']['live'])
        self.assertFalse(view['library']['demo'])
        self.assertEqual(len(FORMATS), 8)
        for demo, username in ((False, SESSION), (True, 'demo_design@chatroom')):
            if demo:
                self.service.call('demo', {})
            for fmt in sorted(FORMATS):
                with self.subTest(demo=demo, format=fmt):
                    payload = dict(sessions=[username], format=fmt, quickExport=True, archiveZip=False)
                    job = self.service.call('export', payload)['job']
                    self.service.pool.submit(lambda: None).result(timeout=30)
                    task = next(t for t in self.service.config['tasks'] if t['id'] == job)
                    self.assertEqual(task['status'], 'completed', task['detail'])
                    self.assertGreater(task['count'], 0)
                    self.assertGreater(self.service.task_file(job).stat().st_size, 0)
        self.assertFalse(self.service.call('return_from_demo', {})['library']['demo'])
        self.assertEqual({p: p.read_bytes() for p in db.rglob('*.db')}, before)
        with self.assertRaisesRegex(ValueError, '备份文件夹以外'):
            self.service.set_export_directory(str(db.parent))

    def test_picker_only_opens_the_explicit_single_backup(self):
        root = self.root/'用户备份 #1'
        fixture(root/'decrypted', count=4)
        stale = root/'db_storage'/'session'
        stale.mkdir(parents=True)
        (stale/'session.db').write_bytes(b'not a plaintext backup')
        picker = BackupPicker()
        choice = picker.inspect(root)['backups'][0]
        with self.assertRaises(ValueError):
            picker.load(self.service, {'id':'unknown'})
        result = picker.load(self.service, {'id':choice['id'], 'wxid':USER, 'path':'/'})
        self.assertFalse(result['library']['demo'])
        self.assertEqual(Path(self.service.library['root']), root/'decrypted')
        with self.assertRaises(ValueError):
            picker.load(self.service, choice)
        with self.assertRaises(ValueError):
            picker.inspect(root/'db_storage')

    def test_static_wal_backup_opens_without_writing_sidecars(self):
        db = self.root/'只读归档'
        fixture(db, count=8)
        for path in db.rglob('*.db'):
            with closing(sqlite3.connect(path)) as writer:
                self.assertEqual(writer.execute('PRAGMA journal_mode=WAL').fetchone()[0], 'wal')
        def contents():
            return {p: p.read_bytes() for p in db.rglob('*') if p.is_file()}
        before = contents()
        self.service.import_archive(db, wxid=USER)
        with self.service.read_archive() as archive:
            self.assertEqual(archive.message_count(SESSION, {}), 8)
        self.assertEqual(contents(), before)

    def test_nonempty_wal_and_journal_are_never_ignored(self):
        db = self.root/'带日志的备份'
        fixture(db, count=8)
        path = db/'message/message_0.db'
        with closing(sqlite3.connect(path)) as writer:
            writer.execute('PRAGMA journal_mode=WAL')
            table = 'Msg_' + hashlib.md5(SESSION.encode()).hexdigest()
            writer.execute(f'DELETE FROM "{table}" WHERE local_id=1')
            writer.commit()
            self.assertNotIn('immutable', backup_uri(path))
            self.service.import_archive(db, wxid=USER)
            with self.service.read_archive() as archive:
                self.assertEqual(archive.message_count(SESSION, {}), 7)
        path.with_name(path.name+'-journal').write_bytes(b'Synthetic pending journal')
        self.assertNotIn('immutable', backup_uri(path))

    def test_flat_wrapped_backup_and_linked_shard(self):
        root = self.root/'wrapper'
        folder = root/'old'
        fixture(folder, count=4)
        for file in folder.glob('*/*.db'):
            file.rename(folder/file.name)
        self.service.import_archive(root, wxid=USER)
        with self.service.read_archive() as archive:
            self.assertEqual(archive.message_count(SESSION, {}), 4)
        external = self.root/'other'
        fixture(external, count=9)
        try:
            (folder/'message_2.db').symlink_to(external/'message/message_0.db')
            (folder/'external').symlink_to(external, target_is_directory=True)
        except OSError:
            self.skipTest('Symlinks unavailable in this environment')
        with self.service.read_archive() as archive:
            self.assertEqual(archive.message_count(SESSION, {}), 4)

    def test_password_never_persists(self):
        opts = self.service.call('archive_preferences', dict(zip=True, encrypt=True, password='synthetic秘密'))
        self.assertTrue(opts['has_password'])
        self.service.save()
        saved = json.loads(self.service.config_path.read_text(encoding='utf-8'))
        self.assertEqual(saved['archive_options'], {'zip': True, 'encrypt': True})
        self.assertTrue(self.service.state()['archive_options']['has_password'])
        saved['archive_options']['protected_password'] = 'legacy'
        self.service.config_path.write_text(json.dumps(saved), encoding='utf-8')
        other = Service(self.service.assets, self.service.root)
        self.addCleanup(other.shutdown)
        self.assertFalse(other.state()['archive_options']['has_password'])

    def test_github_version_check_and_no_untrusted_link(self):
        self.assertEqual(SOURCE_URLS['releases'], 'https://github.com/mofan6/Moect/releases/latest')
        with patch('core.online.urllib.request.build_opener') as build:
            send = build.return_value.open
            with patch('core.online.VERSION', '1.4.2'):
                for tag, newer in [('v1.4.10', True), ('V1.4.2', False), ('1.4.1', False)]:
                    data = dict(tag_name=tag, draft=False, prerelease=False, html_url='https://example.invalid')
                    send.return_value = io.BytesIO(json.dumps(data).encode())
                    state = self.service.call('github_check', {})
                    self.assertEqual(state, {'current_version': '1.4.2', 'latest_version': tag.lstrip('vV'),
                                             'has_update': newer})
                    self.assertEqual(send.call_args.args[0].full_url,
                                     'https://api.github.com/repos/mofan6/Moect/releases/latest')

    def test_bad_release_and_network_errors_never_claim_no_updates(self):
        with patch('core.online.urllib.request.build_opener') as build:
            send = build.return_value.open
            for response in (b'{}', b'null', b'not json', b'0'*(MAX_FEED+1),
                             b'{"tag_name":"v10.0.0","draft":false,"prerelease":true}',
                             b'{"tag_name":"v2.3.4-beta","draft":false,"prerelease":false}'):
                send.return_value = io.BytesIO(response)
                with self.assertRaisesRegex(ValueError, 'GitHub'):
                    self.service.call('github_check', {})
            for failure in (TimeoutError(), HTTPError('', 429, 'rate limit', None, None)):
                send.side_effect = failure
                with self.assertRaisesRegex(ValueError, 'GitHub'):
                    self.service.call('github_check', {})
        self.assertEqual(self.service.state()['version'], VERSION)
