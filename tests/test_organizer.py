"""Per-account collections and contact history through the desktop bridge."""
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from core.service import Service
from core.sqlite_export import message_table
from tests.test_core import SESSION, fixture
from tests.test_resources import ASSETS


class OrganizerTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch('core.media_codec.app_data_root', return_value=self.root/'cache'))
        self.start()
        self.original = fixture(self.root/'first', count=4)
        with closing(sqlite3.connect(self.root/'first/session/session.db')) as db, db:
            db.execute("INSERT INTO SessionTable VALUES ('friend',1800000000,1800000000,'')")
        with closing(sqlite3.connect(self.root/'first/message/message_0.db')) as db, db:
            db.execute(f'CREATE TABLE {message_table("friend")} AS SELECT * FROM {message_table(SESSION)} LIMIT 1')
        self.switch(self.original)

    def start(self):
        self.service = Service(ASSETS, self.root/'state')
        self.addCleanup(self.service.shutdown)

    def switch(self, library):
        with self.service.lock:
            self.service._switch_archive(library)
        self.service.call('sessions', {})
        self.scope = self.service.call('state', {})['session_scope']

    def call(self, action, **payload):
        return self.service.call(action, {'scope':self.scope, **payload})

    def update(self, *statements):
        with closing(sqlite3.connect(self.root/'first/contact/contact.db')) as db, db:
            for sql in statements:
                db.execute(sql)
        self.service.call('sessions', {})
        return self.call('contact_changes')['rows']

    def test_collection_edits_validate_revision_and_rollback_rejected_changes(self):
        with self.assertRaises(ValueError):
            self.call('collections', op='create', name='工作', sessions=[])
        first, = self.call('collections', op='create', name=' 工作 ', sessions=[SESSION, SESSION])
        self.assertEqual((first['name'], first['sessions']), ('工作', [SESSION]))
        key = first['id']
        for opts in (dict(op='create', name='工作'), dict(op='create', name=' '),
                     dict(op='add', id=key, revision=first['revision'], sessions=['missing'])):
            with self.assertRaises(ValueError):
                self.call('collections', **{'sessions':['friend'], **opts})
        second, = self.call('collections', op='add', id=key, revision=first['revision'], sessions=['friend'])
        self.assertCountEqual(second['sessions'], [SESSION,'friend'])
        with self.assertRaises(ValueError):
            self.call('collections', op='delete', id=key, revision=first['revision'])
        third, = self.call('collections', op='rename', id=key, revision=second['revision'], name='朋友')
        self.assertEqual(third['name'], '朋友')
        fourth, = self.call('collections', op='remove', id=key, revision=third['revision'], sessions=[SESSION])
        self.assertEqual(fourth['sessions'], ['friend'])
        self.assertEqual(self.call('collections', op='delete', id=key, revision=fourth['revision']), [])
        self.assertEqual({s['username'] for s in self.call('sessions')}, {SESSION, 'friend'})

    def test_tracking_is_opt_in_persists_and_disable_erases_the_baseline_and_changes(self):
        self.assertEqual(self.call('contact_changes'), dict(enabled=False, rows=[]))
        self.assertEqual(self.update("UPDATE contact SET nick_name='星河' WHERE username='friend'"), [])
        initial = self.call('contact_changes', enabled=True)
        self.assertTrue(initial['enabled'])
        self.assertEqual(initial['rows'], [])
        self.assertGreater(initial['baseline'], 0)
        self.service.shutdown()
        self.start()
        rows = self.update("UPDATE contact SET remark='同学' WHERE username='friend'")
        self.assertEqual([(r['event'], r['previous'], r['current']) for r in rows],
                         [('名称变化','同事 · 星河','同学 · 星河')])
        rows = self.update("UPDATE contact SET nick_name='月亮' WHERE username='friend'")
        self.assertEqual([r['current'] for r in rows], ['同学 · 月亮', '同学 · 星河'])
        self.assertEqual(self.update(), rows)
        self.assertEqual(self.call('contact_changes', enabled=False), dict(enabled=False, baseline=0, rows=[]))
        self.update("UPDATE contact SET nick_name='清风' WHERE username='friend'")
        self.assertEqual(self.call('contact_changes', enabled=True), initial)

    def test_hidden_session_disappears_from_both_views_but_restores_with_membership(self):
        original, = self.call('collections', op='create', name='出行', sessions=['friend',SESSION])
        self.call('contact_changes', enabled=True)
        rows = self.update("UPDATE contact SET nick_name='星河' WHERE username='friend'")
        self.assertTrue(rows)
        self.call('set_sessions_hidden', hidden=True, sessions=['friend'])
        self.assertEqual(self.call('collections'), [{**original, 'sessions':[SESSION]}])
        self.assertEqual(self.call('contact_changes')['rows'], [])
        with self.assertRaises(ValueError):
            self.call('collections', op='add', id=original['id'], revision=original['revision'], sessions=['friend'])
        self.call('set_sessions_hidden', hidden=False, sessions=['friend'])
        self.assertEqual(self.call('collections'), [original])
        self.assertEqual(self.call('contact_changes')['rows'], rows)

    def test_same_conversation_in_another_account_cannot_read_or_mutate_prior_records(self):
        old = self.scope
        groups = self.call('collections', op='create', name='工作', sessions=[SESSION])
        self.call('contact_changes', enabled=True)
        rows = self.update("UPDATE contact SET remark='同学' WHERE username='friend'")
        self.switch(dict(fixture(self.root/'other', count=4), wxid='wxid_other'))
        self.assertNotEqual(old, self.scope)
        self.assertEqual(self.call('collections'), [])
        self.assertFalse(self.call('contact_changes')['enabled'])
        for action, opts in (('collections', {}), ('contact_changes', {'enabled':False}),
                             ('collections', dict(op='create', name='个人', sessions=[SESSION]))):
            with self.assertRaises(ValueError):
                self.call(action, scope=old, **opts)
        self.switch(self.original)
        self.assertEqual(self.call('collections'), groups)
        self.assertEqual(self.call('contact_changes')['rows'], rows)

    def test_partial_snapshot_cannot_start_tracking_or_create_false_removals(self):
        partial = dict(fixture(self.root/'partial', count=4), excluded_shards=['message/message_1.db'])
        with closing(sqlite3.connect(self.root/'partial/contact/contact.db')) as db, db:
            db.execute("DELETE FROM contact WHERE username='friend'")
        self.switch(partial)
        with self.assertRaises(ValueError):
            self.call('contact_changes', enabled=True)
        self.assertFalse(self.call('contact_changes')['enabled'])
        self.switch(self.original)
        baseline = self.call('contact_changes', enabled=True)
        self.switch(partial)
        self.assertEqual(self.call('contact_changes'), baseline)
        self.switch(self.original)
        self.assertEqual(self.call('contact_changes'), baseline)
        rows = self.update("DELETE FROM contact WHERE username='friend'",
                           "INSERT INTO contact (id,username,nick_name) VALUES (4,'new_friend','新朋友')")
        self.assertCountEqual([(r['event'], r['current']) for r in rows], [('新出现','新朋友'), ('本次未见','')])
