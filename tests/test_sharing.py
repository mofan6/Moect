"""Synthetic round trips through the same calls used by the desktop dialogs."""
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from core.exporting import FORMATS
from core.service import Service, options_from
from core.sqlite_export import message_table
from tests.test_core import SESSION, USER
from tests.test_resources import ASSETS, media_fixture


class SharingTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch('core.media_codec.app_data_root', return_value=self.root/'cache'))
        self.enterContext(patch('core.resources.ResourceStore._download', side_effect=AssertionError('offline only')))
        self.service = Service(ASSETS, self.root/'state')
        self.addCleanup(self.service.shutdown)
        self.service.library = media_fixture(self.root)
        self.service.config['export_dir'] = str(self.root/'output')
        with closing(sqlite3.connect(self.root/'db/contact/contact.db')) as db, db:
            db.execute("UPDATE contact SET remark='陈落云',nick_name='小落云' WHERE username='friend'")
            db.execute("INSERT INTO contact (id,username,remark) VALUES (4,'wxid_second','陈落云')")
        with closing(sqlite3.connect(self.root/'db/message/message_0.db')) as db, db:
            db.execute("INSERT INTO Name2Id VALUES ('wxid_second')")
            db.execute(f'UPDATE {message_table(SESSION)} SET message_content=? WHERE local_id=1',
                       ('陈落云和小落云的电话 13812345678',))
            shared = ('<msg><appmsg><type>19</type><title>私密标题</title><recorditem><![CDATA['
                      '<recordinfo><datalist><dataitem datatype="1"><sourcename>陈落云</sourcename>'
                      '<datadesc>陈落云 secret@example.org</datadesc></dataitem></datalist></recordinfo>'
                      ']]></recorditem></appmsg></msg>')
            db.execute(f'INSERT INTO {message_table(SESSION)} VALUES (18,"42882133924255",49,18,3,1800000018,?,NULL,NULL)',
                       (shared,))

    def export(self, fmt, *, status='completed', **kwargs):
        args = dict(sessions=[SESSION], format=fmt, archiveZip=False)
        with patch.object(self.service.pool,'submit') as submit:
            self.service.call('export', {**args,**kwargs})
        run, job, work = submit.call_args.args
        run(job, work)
        self.assertEqual(job['status'], status, job['detail'])
        return job

    def assert_private(self, folder):
        private = [SESSION,USER,'wxid_second','陈落云','小落云','合成昵称','synthetic_alias','13812345678',
                   'fixture.pdf','测试群','私密标题','secret@example.org','42882133924255','wx_fixture','gh_fixture']
        for file in folder.rglob('*'):
            if not file.is_file():
                continue
            self.assertNotIn(file.suffix, ('.pdf','.mp4','.png'))
            self.assertNotEqual(file.name,'resource-report.jsonl')
            if file.suffix in ('.xlsx','.zip'):
                with ZipFile(file) as archive:
                    content = b'\n'.join(name.encode()+archive.read(name) for name in archive.namelist())
            else:
                content = file.read_bytes()
            for term in private:
                self.assertNotIn(term, str(file))
                self.assertFalse(term.encode() in content, (term, file.name))

    def test_all_formats_use_redacted_output_and_never_attach_originals(self):
        for fmt in sorted(FORMATS):
            with self.subTest(fmt=fmt):
                job = self.export(fmt, privacyMode=True, allowRemoteMedia=True, voiceTranscription='both')
                self.assertEqual(job['count'],9)
                self.assertFalse(job.get('incremental'))
                self.assert_private(Path(job['folder']))
                if fmt in ('html','json','jsonl'):
                    with self.assertRaises(ValueError):
                        self.service.preview_incremental(folder=Path(job['folder']))

    def test_shared_batch_hides_names_in_zip_and_merged_sqlite(self):
        with closing(sqlite3.connect(self.root/'db/session/session.db')) as db, db:
            db.execute("INSERT INTO SessionTable VALUES ('friend',1800000000,1800000000,'')")
        with closing(sqlite3.connect(self.root/'db/message/message_0.db')) as db, db:
            db.execute(f'CREATE TABLE {message_table("friend")} AS SELECT * FROM {message_table(SESSION)} LIMIT 1')
        for fmt in ('html','sqlite'):
            job = self.export(fmt,sessions=[SESSION,'friend'],privacyMode=True,archiveZip=(fmt=='html'))
            self.assertEqual(job['count'],10)
            self.assert_private(Path(job['folder']))
        with closing(sqlite3.connect(self.service.task_file(job['id']))) as db:
            self.assertCountEqual(db.execute('SELECT username FROM SessionTable').fetchall(),
                                  [('share_1@chatroom',), ('share_2',)])

    def test_same_display_name_is_not_the_same_person(self):
        member = ['wxid_second']
        for exclude, expected in ((False,1),(True,8)):
            opts = dict(senderIds=member, excludeSenders=exclude)
            result = self.service.qce_preview({'peer':{'peerUid':SESSION}, 'filter':opts, 'limit':3})
            self.assertEqual(result['totalCount'], expected)
            self.assertTrue(all((row['senderUid'] in member)!=exclude for row in result['messages']))
            job = self.export('json', **opts)
            self.assertEqual(job['count'], expected)
            self.assertFalse(job['incremental'])
            doc = json.loads(self.service.task_file(job['id']).read_bytes())
            self.assertTrue(all((row['sender_wxid'] in member)!=exclude for row in doc['messages']))
            with self.assertRaises(ValueError):
                self.service.preview_incremental(folder=Path(job['folder']))

    def test_preview_redacts_keywords_and_selected_messages_only(self):
        entries = ['0_1_1']
        preview = self.service.call('share_preview',dict(session=SESSION,selectedEntries=entries))
        self.assertEqual(len(preview),1)
        self.assertEqual(preview[0]['text'],'成员A和成员A的电话 [手机号]')
        job = self.export('json', entries={SESSION:entries}, privacyMode=True, query='陈落云')
        self.assertEqual(job['count'],1)
        self.assert_private(Path(job['folder']))
        rows = json.loads(self.service.task_file(job['id']).read_bytes())['messages']
        self.assertEqual(rows[0]['text'],preview[0]['text'])
        self.export('txt', entries={SESSION:[*entries,'0_2_missing']}, status='failed')
        self.export('txt', senderIds=['missing'], status='failed')

    def test_invalid_selection_and_incremental_default(self):
        for opts in ({'senderIds':'bad'},{'senderIds':['']},{'excludeSenders':1},{'privacyMode':'yes'}):
            with self.assertRaises(ValueError):
                options_from(opts)
        self.assertEqual(options_from({}),options_from({'privacyMode':False,'senderIds':[]}))
        self.assertEqual(options_from({}),options_from({'senderIds':None,'excludeSenders':None}))
        job = self.export('html', includeSystemMessages=False)
        self.assertTrue(job['incremental'])
        self.assertEqual(self.service.preview_incremental(job['id'])['added'],0)
