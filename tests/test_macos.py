"""Local synthetic backups. No WeChat login, live files or network required."""
import hashlib
import io
import json
import plistlib
import sqlite3
import struct
import sys
import tempfile
import unittest
import wave
import zipfile
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pysilk
from PIL import Image

from core.finder_backup import _file
from core.macos import BackupPicker, keychain_password
from core.media_codec import MediaCodec
from core.online import github_check
from core.version import SOURCE_URLS
from core.paths import app_data_root
from core.service import Service
from core.sqlite_export import message_table
from mcp_server import create_server, open_snapshot
from tests.test_core import fixture, USER, SESSION

ASSETS = Path(__file__).resolve().parents[1]/'ui'


def add_account(root, account, label, *, attachments=False):
    prefix = 'Documents/' + account
    def file(name):
        relative = prefix + '/' + name
        digest = hashlib.sha1(('AppDomain-com.tencent.xin-' + relative).encode()).hexdigest()
        manifest.execute('INSERT INTO Files VALUES (?, ?, ?, 1)', (digest, 'AppDomain-com.tencent.xin', relative))
        path = root/digest[:2]/digest
        path.parent.mkdir(exist_ok=True)
        return path

    with closing(sqlite3.connect(root/'Manifest.db')) as manifest, manifest:
        manifest.execute('CREATE TABLE IF NOT EXISTS Files(fileID, domain, relativePath, flags)')
        with closing(sqlite3.connect(file('DB/WCDB_Contact.sqlite'))) as db, db:
            db.execute('CREATE TABLE Friend(userName, dbContactRemark)')
            db.executemany('INSERT INTO Friend VALUES (?,?)', [('friend', b'\x0a\x03Joe\x1a\x03Sam'), (SESSION, b'')])
        for shard, name in enumerate(('DB/MM.sqlite', 'DB/message_1.sqlite')):
            with closing(sqlite3.connect(file(name))) as db, db:
                for uid in ('friend', SESSION):
                    digest = hashlib.md5(uid.encode()).hexdigest()
                    db.execute(f'CREATE TABLE Chat_{digest}(MesLocalID,MesSvrID,CreateTime,Des,Type,Message)')
                    content = ('friend:\n' if uid == SESSION else '') + label
                    rows = [(1, 9007199254740993, 1700000000, 1, 1, content),
                            (2, 0, 1700000001, 0, 1, '我发送的消息')] if not shard else [
                            (3, 33, 1700000002, 1, 3, '<msg><img/></msg>'),
                            (4, 44, 1700000003, 1, 34, '<msg><voicemsg/></msg>')]
                    if shard and attachments:
                        app = '<msg><appmsg><title>资料.PDF</title><type>6</type></appmsg></msg>'
                        rows.append((5, 55, 1700000004, 1, 49, app))
                        ext = '.pdf' if uid == SESSION else ''
                        file(f'OpenData/{digest}/5{ext}').write_bytes(b'%PDF synthetic')
                    db.executemany(f'INSERT INTO Chat_{digest} VALUES (?,?,?,?,?,?)', rows)
                    if shard:
                        Image.new('RGB',(8,8),label).save(file(f'Img/{digest}/3.pic_hd'), format='PNG')
                        with wave.open(str(file(f'Audio/{digest}/4.aud')), 'wb') as audio:
                            audio.setparams((1, 2, 24000, 480, 'NONE', ''))
                            audio.writeframes(bytes(960))


class MacBuildTests(unittest.TestCase):
    def test_only_native_interpreters_can_build(self):
        from scripts import build_macos as build
        for arch, shell, translated, accepted in (
            ('arm64', 'arm64', b'0', True), ('x86_64', 'x86_64', b'', True),
            ('x86_64', 'arm64', b'0', False), ('x86_64', 'x86_64', b'1', False),
            ('arm64', 'x86_64', b'0', False), ('i386', 'i386', b'0', False),
        ):
            with (self.subTest(arch=arch, shell=shell, translated=translated),
                  patch.object(build, 'ARCH', arch), patch.object(sys, 'platform', 'darwin'),
                  patch.object(build.platform, 'mac_ver', return_value=('14.0', (), '')),
                  patch.dict(build.os.environ, ARCHFLAGS='-arch ' + shell),
                  patch.object(build.subprocess, 'check_output', return_value=translated)):
                if accepted:
                    build.check_platform()
                else:
                    self.assertRaises(SystemExit, build.check_platform)


class MacUpdateTests(unittest.TestCase):
    @patch('core.online.VERSION', '1.4.2')
    @patch('core.online.urllib.request.build_opener')
    def test_github_stable_versions(self, build):
        send = build.return_value.open
        for tag, newer in [('v1.4.10', True), ('1.4.2', False), ('V1.4.1', False)]:
            release = dict(tag_name=tag, draft=False, prerelease=False, html_url='https://example.invalid')
            send.return_value = io.BytesIO(json.dumps(release).encode())
            self.assertEqual(github_check(), dict(current_version='1.4.2', latest_version=tag.lstrip('vV'), has_update=newer))
            self.assertEqual(send.call_args.args[0].full_url, 'https://api.github.com/repos/mofan6/Moect/releases/latest')
        self.assertEqual(SOURCE_URLS['releases'], 'https://github.com/mofan6/Moect/releases/latest')

    @patch('core.online.urllib.request.build_opener')
    def test_invalid_or_offline_release_is_not_reported_as_current(self, build):
        send = build.return_value.open
        for release in ({}, dict(tag_name='v2.0.0', draft=False, prerelease=True),
                        dict(tag_name='v2.0.0-beta', draft=False, prerelease=False)):
            send.return_value = io.BytesIO(json.dumps(release).encode())
            with self.assertRaisesRegex(ValueError, 'GitHub'):
                github_check()
        send.side_effect = TimeoutError()
        with self.assertRaisesRegex(ValueError, '重试'):
            github_check()


class MacBackupTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.backup = self.root/'备份 #1'
        self.backup.mkdir()
        self.picker = BackupPicker()
        self.service = Service(ASSETS, self.root/'state')
        self.addCleanup(self.service.shutdown)
        self.service.config['export_dir'] = str(self.root/'out')

    def select(self, index=0):
        choice = self.picker.inspect(self.backup)
        account = choice['backups'][index]
        self.picker.load(self.service, account)
        with self.assertRaises(ValueError):
            self.picker.load(self.service, account)

    def export(self, fmt, expected=8, **options):
        with patch.object(self.service.pool, 'submit') as submit:
            self.service.call('export', dict(format=fmt, sessions=['friend', SESSION], **options))
            run, task, work = submit.call_args.args
            run(task, work)
        self.assertEqual(task['status'], 'completed', task.get('detail'))
        self.assertEqual(task['progress'], 100)
        self.assertEqual(task['count'], expected)
        path = self.service.task_file(task['id'])
        self.assertTrue(path.is_file())
        return path

    def test_short_legacy_voice_with_trailing_loss(self):
        for rate in (8000, 16000, 24000):
            with self.subTest(rate=rate):
                samples = [i * 23 for i in range(rate // 50)]
                source = pysilk.encode(struct.pack(f'<{len(samples)}h', *samples), sample_rate=rate)
                codec = MediaCodec(lambda: None)
                result = codec.audio(source + b'\0\0\xff\xff', self.root/'short.wav')
                self.assertIsNotNone(result, codec.audio_reason)
                with wave.open(str(result), 'rb') as audio:
                    self.assertEqual(audio.getnframes(), 960)
                    self.assertTrue(any(audio.readframes(480)))

    def test_desktop_backup(self):
        fixture(self.backup/'db_storage', 12)
        choice = self.picker.inspect(self.backup)
        self.assertFalse(choice['finder'])
        state = self.picker.load(self.service, dict(choice['backups'][0], wxid=USER))
        self.assertFalse(state['library']['live'])
        self.assertEqual(state['library']['profile']['wxid'], USER)
        self.assertEqual(len(self.service.sessions()), 1)
        self.assertEqual(self.service.reconnect(), {'reload': True})
        with self.service.read_archive() as archive:
            self.assertEqual(Path(archive.data.account_dir()), self.backup.resolve())
        with patch('sys.platform', 'darwin'):
            self.assertEqual(app_data_root(), Path.home()/'Library/Application Support/Moect')
            self.assertEqual(self.service.online.install_mode(), 'macos')
            with self.assertRaises(ValueError):
                self.service.online.prepare_apply()

    def test_prefer_decrypted_copy_and_ignore_unreadable_sibling(self):
        db = self.backup/'decrypted'
        fixture(db, 5)
        original = self.backup/'db_storage'
        (original/'message').mkdir(parents=True)
        (original/'session').mkdir()
        (original/'session/session.db').write_bytes(b'unreadable')
        self.select()
        self.assertEqual(Path(self.service.library['root']), db.resolve())
        self.assertEqual(Path(self.service.library['media_dir']), self.backup.resolve())
        with self.assertRaisesRegex(ValueError, '已解密'):
            self.picker.inspect(original)

    def test_malformed_manifest_preserves_current_library(self):
        self.service.demo()
        for malformed in (b'<plist><dict>', plistlib.dumps(['invalid'])):
            (self.backup/'Manifest.plist').write_bytes(malformed)
            with self.assertRaisesRegex(ValueError, '清单损坏'):
                self.picker.inspect(self.backup)
            self.assertTrue(self.service.library['demo'])

    def test_bad_finder_timestamp_does_not_hide_the_session(self):
        account = 'a'*32
        add_account(self.backup, account, 'red')
        shard = _file(self.backup, f'Documents/{account}/DB/message_1.sqlite')
        table = 'Chat_' + hashlib.md5(b'friend').hexdigest()
        with closing(sqlite3.connect(shard)) as db, db:
            db.execute(f"UPDATE {table} SET CreateTime='damaged' WHERE MesLocalID=4")
        self.select()
        with self.service.read_archive() as archive:
            friend = next(row for row in archive.sessions() if row['username'] == 'friend')
            self.assertEqual(friend['last_time'], 1700000002)
            self.assertEqual(len(list(archive.messages('friend'))), 4)

    def test_desktop_catalogs_export_with_local_media(self):
        db = self.backup/'decrypted'
        fixture(db, 5)
        digest = 'a'*32
        sticker = self.backup/'business/emoticon/Persist/aa'/digest
        sticker.parent.mkdir(parents=True)
        Image.new('RGB', (6, 6), 'green').save(sticker, format='PNG')
        xml = (f'<TimelineObject><id>1</id><username>{USER}</username>'
               '<createTime>1700000000</createTime><contentDesc>朋友圈内容</contentDesc></TimelineObject>')
        for name, schema in (
            ('emoticon', "CREATE TABLE kNonStoreEmoticonTable(md5, caption);"
                         "CREATE TABLE kFavEmoticonOrderTable(md5);"
                         f"INSERT INTO kFavEmoticonOrderTable VALUES ('{digest}');"),
            ('sns', "CREATE TABLE SnsTimeLine(tid, user_name, content);"
                    f"INSERT INTO SnsTimeLine VALUES (1,'{USER}','{xml}');"),
            ('favorite', "CREATE TABLE fav_db_item(local_id, type, flag, update_time, content, fromusr, realchatname);"
                         "INSERT INTO fav_db_item VALUES (1,1,0,1700000000,'<favitem><desc>收藏内容</desc></favitem>','','');")):
            (db/name).mkdir()
            with closing(sqlite3.connect(db/name/(name+'.db'))) as con, con:
                con.executescript(schema)
        choice = self.picker.inspect(self.backup)['backups'][0]
        self.picker.load(self.service, dict(choice, wxid=USER))
        for payload in ({'kind':'stickers', 'groups':['favorites'], 'download':False},
                        {'kind':'moments', 'scope':'self'}, {'kind':'favorites', 'articles':False}):
            with self.subTest(kind=payload['kind']), patch.object(self.service.pool, 'submit') as submit:
                self.assertTrue(self.service.account_assets(payload)['available'])
                self.service.export_account(payload)
                run, job, work = submit.call_args.args
                run(job, work)
                self.assertEqual(job['status'], 'completed', job['detail'])
                self.assertEqual(job['count'], 1)
                page = self.service.task_file(job['id'])
                self.assertTrue(page.is_file())
                if payload['kind'] == 'stickers':
                    self.assertTrue(list(page.parent.rglob('*.png')))

    def test_mcp_queries_only_the_selected_finder_account(self):
        add_account(self.backup, 'a'*32, 'red')
        add_account(self.backup, 'b'*32, 'blue')
        self.select()
        tools = create_server(self.service.root)._tool_manager
        status = tools.get_tool('history_status').fn()
        self.assertTrue(status['owner_known'])
        self.assertEqual(tools.get_tool('sync_index').fn()['total'], 8)
        search = tools.get_tool('search_history').fn
        self.assertFalse(search('blue')['items'])
        hits = search('red', direction='incoming', revision=status['revision'])
        self.assertTrue(hits['indexed'])
        self.assertEqual({row['session_id'] for row in hits['items']}, {SESSION, 'friend'})
        counts = tools.get_tool('analyze_history').fn(direction='outgoing')
        self.assertEqual(counts['matched'], 2)
        self.select(1)
        self.assertNotEqual(tools.get_tool('history_status').fn()['revision'], status['revision'])
        self.assertFalse(tools.get_tool('index_status').fn()['indexed'])
        self.assertFalse(search('red')['items'])

    def test_finder_annual_reports_and_html(self):
        add_account(self.backup, 'a'*32, 'red')
        self.select()
        self.service.settings(dict(annual_enabled=True))
        scope = self.service.state()['session_scope']
        options = self.service.call('annual_options', dict(scope=scope))
        self.assertEqual(options['years'], [2023])
        self.assertEqual([f['username'] for f in options['friends']], ['friend'])
        for mode, total in [('personal', 8), ('pair', 4)]:
            with self.subTest(mode=mode):
                report = self.service.call('annual_report', dict(
                    scope=scope, mode=mode, year=2023, session='friend' if mode == 'pair' else None))
                self.assertEqual((report['total'], report['sent'], report['received']),
                                 (total, total // 4, total * 3 // 4))
                saved = self.service.call('annual_export', dict(scope=scope, reportId=report['reportId']))
                html = (self.root/'out'/saved['name']).read_text(encoding='utf-8')
                self.assertIn(f'"total":{total}', html)
                self.assertNotIn('iphone:' + 'a'*32, html)

    def test_finder_readonly_and_attachments(self):
        add_account(self.backup, 'a'*32, 'red')
        before = {p: p.read_bytes() for p in self.backup.rglob('*') if p.is_file()}
        self.select()
        with self.service.read_archive() as archive:
            messages = list(archive.messages(SESSION))
            self.assertEqual([m['local_id'] for m in messages], [1,2,3,4])
            self.assertEqual(messages[0]['sender'], 'Sam')
            self.assertEqual(messages[0]['text'], 'red')
            self.assertTrue(messages[1]['is_sender'])
            self.assertFalse(messages[0]['is_sender'])
            self.assertEqual(messages[0]['server_id'], '9007199254740993')
            self.assertEqual(archive.message_count(SESSION, {'start':1700000001,'end':1700000002}), 2)
            with self.assertRaises(sqlite3.OperationalError):
                archive.data.msg_dbs[0].execute('CREATE TABLE forbidden(id)')
        for index, kind in [(2, 'image'), (3, 'audio')]:
            response = self.service.preview_media(messages[index])
            self.assertTrue(response['url'].startswith('data:'+kind+'/'))
        with open_snapshot(self.service.config_path, only_session='friend') as (_, archive):
            self.assertEqual(archive.message_count('friend', {}), 4)
            self.assertFalse(archive.data.has_messages(SESSION))
        self.assertEqual(self.service.qce_preview({'peer':{'peerUid':SESSION}})['totalCount'], 4)
        for fmt in ('html', 'json', 'jsonl', 'txt', 'md', 'csv', 'xlsx', 'sqlite'):
            with self.subTest(fmt=fmt):
                path = self.export(fmt)
                if fmt == 'sqlite':
                    with closing(sqlite3.connect(path)) as con:
                        self.assertEqual(con.execute('PRAGMA quick_check').fetchone()[0], 'ok')
                        self.assertEqual(con.execute('SELECT COUNT(*) FROM '+message_table(SESSION)).fetchone()[0], 4)
                if fmt == 'html':
                    self.assertTrue(list(path.parent.rglob('*.wav')))
                    self.assertTrue(list(path.parent.rglob('*.png')))
        with zipfile.ZipFile(self.export('html', archiveZip=True)) as archive:
            self.assertIsNone(archive.testzip())
            self.assertEqual(len({p.split('/')[0] for p in archive.namelist()}), 1)
        self.assertEqual(before, {p:p.read_bytes() for p in self.backup.rglob('*') if p.is_file()})

    def test_file_attachments_and_backup_protection(self):
        add_account(self.backup, 'a'*32, 'red', attachments=True)
        self.select()
        path = self.export('html', expected=10)
        self.assertEqual([p.read_bytes() for p in path.parent.rglob('*.PDF')], [b'%PDF synthetic']*2)
        with self.assertRaisesRegex(ValueError, '备份'):
            self.service.set_export_directory(self.backup/'output')
        self.service.config['export_dir'] = str(self.backup)
        with self.assertRaisesRegex(ValueError, '备份'):
            self.service.call('export', {'sessions':['friend']})

    def test_zip_password_with_mock_keychain(self):
        saved = {}
        def store(item, result):
            saved.update(item)
            return 0, None
        sec = SimpleNamespace(kSecClass='class', kSecClassGenericPassword='password',
            kSecAttrService='service', kSecAttrAccount='account', kSecReturnData='return',
            kSecValueData='data', errSecItemNotFound=-1, errSecSuccess=0,
            SecItemCopyMatching=lambda q, r: (0, saved['data']) if saved else (-1, None),
            SecItemAdd=store)
        # Only substitute Security. Rolling back all sys.modules also unloads
        # AES's lazily imported native modes, breaking subsequent ZIP tests.
        previous = sys.modules.get('Security')
        sys.modules['Security'] = sec
        try:
            encrypted = keychain_password(b'test')
            self.assertNotEqual(encrypted, keychain_password(b'test'))
            self.assertEqual(keychain_password(encrypted, True), b'test')
            with self.assertRaises(ValueError):
                keychain_password(encrypted[:-1], True)
            saved.clear()
            with self.assertRaisesRegex(ValueError, '钥匙串'):
                keychain_password(encrypted, True)
        finally:
            if previous is None:
                sys.modules.pop('Security', None)
            else:
                sys.modules['Security'] = previous

    def test_account_isolation(self):
        add_account(self.backup, 'a'*32, 'red')
        add_account(self.backup, 'b'*32, 'blue')
        previews = []
        for index, label in enumerate(('red','blue')):
            self.select(index)
            self.assertFalse(self.service.state()['last_export_available'])
            with self.service.read_archive() as archive:
                messages = list(archive.messages('friend'))
            self.assertEqual(messages[0]['text'], label)
            previews.append(self.service.preview_media(messages[2])['url'])
            self.export('txt')
        self.assertNotEqual(*previews)

    def test_invalid_or_encrypted_source_preserves_current_library(self):
        self.service.demo()
        with self.assertRaises(ValueError):
            self.picker.inspect(self.backup)
        (self.backup/'Manifest.plist').write_bytes(plistlib.dumps({'IsEncrypted':True}))
        with self.assertRaisesRegex(ValueError, '加密'):
            self.picker.inspect(self.backup)
        self.assertTrue(self.service.library['demo'])
