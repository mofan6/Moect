"""Synthetic cross-session search, media, and loopback model contract tests."""
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from core import discovery, discovery_knowledge as knowledge
from core.service import Service, session_scope
from tests.test_core import fixture, SESSION, USER
from wx4.reader import Wx4Data


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.s = Service(Path('ui'), self.root/'state')
        self.addCleanup(self.s.shutdown)
        self.lib = fixture(self.root/'fixture', count=68)
        self.s.library = self.s.config['library'] = self.lib
        self.s.save()
        self.scope = session_scope(self.lib)
        with closing(sqlite3.connect(self.root/'fixture/session/session.db')) as db, db:
            db.execute("INSERT INTO SessionTable VALUES ('friend',1800000000,1800000000,'')")
        for shard in (0,1):
            with closing(sqlite3.connect(self.root/f'fixture/message/message_{shard}.db')) as db, db:
                group, friend = map(Wx4Data.msg_table_for, (SESSION, 'friend'))
                db.execute(f'UPDATE "{group}" SET create_time=1800000000')
                db.execute(f'CREATE TABLE "{friend}" AS SELECT * FROM "{group}"')
                if shard == 0:
                    db.execute(f"""UPDATE "{friend}" SET local_type=3, message_content='[图片]'
                                   WHERE local_id=1""")
                    db.execute(f"""UPDATE "{friend}" SET message_content='周六在地铁站九点集合'
                                   WHERE local_id=3""")

    def search(self, **args):
        return self.s.call('discovery_query',dict(scope=self.scope, **args))

    def test_members_are_actual_ids(self):
        members = self.s.call('discovery_members', {'session':SESSION, 'scope':self.scope})
        self.assertEqual({m['id'] for m in members}, {USER, 'friend'})
        self.assertEqual(members[0], {'id':USER,'name':'我'})
        with self.assertRaises(ValueError):
            self.s.call('discovery_members', {'session':'friend'})

    def test_historical_members_without_sender_map(self):
        with closing(sqlite3.connect(self.root/'fixture/message/message_0.db')) as db, db:
            table = Wx4Data.msg_table_for(SESSION)
            db.execute(f'UPDATE "{table}" SET real_sender_id=NULL, message_content=? WHERE local_id=1',
                       ('wxid_former:\n早上好',))
        members = self.s.call('discovery_members', {'session':SESSION, 'scope':self.scope})
        self.assertIn('wxid_former', {m['id'] for m in members})

    def test_duplicate_timestamps_across_shards_and_sessions(self):
        result = self.search(query='message')
        pages, ids = 0, []
        while True:
            pages += 1
            ids.extend((item['session_id'],item['id']) for item in result['items'])
            if not result['cursor']:
                break
            self.assertLess(pages, 10)
            result = self.search(query='message',cursor=result['cursor'])
        with self.s.read_archive() as archive:
            expected = {(m['session'],f"{m['shard']}_{m['local_id']}_{m['server_id']}")
                        for uid in ('friend', SESSION) for m in archive.messages(uid) if 'message' in m['text']}
        self.assertEqual(set(ids), expected)
        self.assertEqual(len(ids),len(expected))

    def test_page_rejects_changed_scope_and_backup(self):
        cursor = self.search(query='message')['cursor']
        with self.assertRaises(ValueError):
            self.search(query='other',cursor=cursor)
        self.s.config['hidden_sessions'][self.scope] = ['friend']
        with self.assertRaises(ValueError):
            self.search(query='message',cursor=cursor)
        self.assertFalse(self.search(mode='media')['items'])
        self.assertFalse(self.search(mode='ask',query='地铁站')['items'])
        self.s.config['hidden_sessions'][self.scope] = [SESSION]
        with self.assertRaises(ValueError):
            self.s.call('discovery_members', {'session':SESSION})
        with self.assertRaises(ValueError):
            self.s.call('discovery_query',{'scope':'wrong','query':'message'})

    def test_media_anchors_and_filters(self):
        row, = self.search(mode='media',kind='image',sender='我')['items']
        self.assertEqual(row['id'],'0_1_1')
        self.assertEqual(row['media']['scope'],self.scope)
        self.assertEqual(row['media']['session'],'friend')
        self.assertFalse(self.search(mode='media',chat=SESSION)['items'])
        self.assertFalse(self.search(mode='media',end='2020-12-01')['items'])
        self.assertFalse(self.search(query='地铁',kind='image')['items'])
        self.assertEqual(len(self.search(query='地铁',kind='text')['items']),1)

    def test_extended_appmsg_and_compressed_text_fallback(self):
        with closing(sqlite3.connect(self.root/'fixture/message/message_0.db')) as db, db:
            table = Wx4Data.msg_table_for('friend')
            db.execute(f'UPDATE "{table}" SET local_type=11001, message_content=? WHERE local_id=1',
                       ('<msg><appmsg><type>6</type><title>计划.pdf</title></appmsg></msg>',))
            db.execute(f'UPDATE "{table}" SET compress_content=? WHERE local_id=3', ('换了集合地点',))
        hit, = self.search(mode='media',kind='file',query='计划')['items']
        self.assertEqual(hit['id'], '0_1_1')
        self.assertEqual(len(self.search(query='换了集合地点')['items']), 1)

    def test_offline_without_model_and_partial_notice(self):
        self.lib['excluded_shards'] = ['message/message_8.db']
        with patch.object(knowledge,'_api',side_effect=AssertionError('no model selected')):
            result = self.search(mode='ask',query='周六的集合地点')
            self.assertFalse(result['vector'])
            self.assertTrue(result['partial'])
            self.assertEqual(result['items'][0]['excerpt'],'周六在地铁站九点集合')
            self.assertFalse(result['claims'])

    def test_local_model_hybrid_citations_and_cache(self):
        batches = []
        def api(path, body=None):
            if path=='tags':
                return {'models':[dict(name=m,digest=m) for m in ('alpha','embed','alpha:cloud')]}
            if path=='show':
                return {'capabilities':['completion' if body['model']=='alpha' else 'embedding']}
            if path=='embed':
                texts = body['input']
                batches.append(texts)
                return {'embeddings':[[1.,0.] if '集合' in text or '接头' in text else [0.,1.] for text in texts]}
            self.assertEqual(path,'chat')
            self.assertIn('九点集合',body['messages'][1]['content'])
            self.assertNotIn('测试群',body['messages'][1]['content'])
            return {'message':{'content':json.dumps({'claims':[
                {'text':'见面地点在地铁站。','sources':[1]},
                {'text':'“未知引文”','sources':[1]},
                {'text':'缺少引用','sources':[]},
                {'text':'错误引用','sources':[87]}
            ]})}}
        self.s.config['hidden_sessions'][self.scope] = [SESSION]
        with patch.object(knowledge,'_api',side_effect=api):
            self.assertEqual(self.s.call('discovery_models',{}),['alpha','embed'])
            params=dict(mode='ask',query='接头',embedding='embed',model='alpha')
            result = self.search(**params)
            self.assertEqual(result['items'][0]['excerpt'],'周六在地铁站九点集合')
            self.assertEqual(len(result['claims']),1)
            self.assertEqual(result['claims'][0]['sources'],[1])
            self.assertGreater(len(batches),1)
            batches.clear()
            self.search(**params)
            self.assertEqual(batches,[['接头']])
            with self.assertRaises(ValueError):
                self.search(mode='ask',query='接头',model='alpha:cloud')

    def test_loopback_only_and_reject_redirects(self):
        with patch.object(knowledge,'HTTPConnection') as conn:
            conn.return_value.getresponse.return_value.status=307
            with self.assertRaises(ValueError):
                self.s.call('discovery_models',{})
            conn.assert_called_once_with('127.0.0.1',11434,timeout=2)
            self.assertEqual(conn.return_value.request.call_count,1)

    def test_changed_snapshot_after_query_is_rejected(self):
        with patch.object(discovery.storage,'snapshot_stamp',side_effect=[[1],[2]]):
            with self.assertRaisesRegex(ValueError,'变化'):
                self.search(query='message')

    def test_cancel_and_new_snapshot_do_not_publish_stale_answers(self):
        with patch.object(knowledge.Retrieval,'finish',side_effect=lambda:self.s.call('discovery_cancel',{'request':'job'})):
            with self.assertRaisesRegex(ValueError,'取消'):
                self.search(request='job',query='message',mode='ask')
        self.assertEqual(self.s.call('discovery_progress', {'request':'job'}), {})

    def test_demo_does_not_request_media_from_real_account(self):
        self.s.demo()
        items=self.s.call('discovery_query',{'mode':'media'})['items']
        self.assertTrue(items)
        self.assertTrue(all('media' not in item for item in items))
