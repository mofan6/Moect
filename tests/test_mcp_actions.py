"""Desktop confirmation must be explicit, exact, single-use and snapshot-bound."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import patch

from core import mcp_actions
from core.service import Service
from tests.test_core import SESSION
from tests.test_resources import ASSETS
from tests.test_sqlite_export import sqlite_fixture


class DesktopActionTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch('core.media_codec.app_data_root',return_value=self.root/'cache'))
        self.enterContext(patch('core.resources.ResourceStore._download',side_effect=AssertionError('offline only')))
        self.s = Service(ASSETS, self.root/'state', desktop=True)
        self.addCleanup(self.s.shutdown)
        self.s.library = self.s.config['library'] = sqlite_fixture(self.root/'fixture')
        self.s.config['export_dir'] = str(self.root/'export')
        self.s.sessions()
        self.s.save()
        self.scope = self.s.state()['session_scope']
        self.path = self.s.root/mcp_actions.NOTICE

    def submit(self, action='export', **payload):
        if action == 'export':
            payload.setdefault('sessions',['friend'])
        return mcp_actions.submit(self.s.root, self.s.library, action, payload)['id']

    def prompt(self, action='export', **payload):
        key = self.submit(action, **payload)
        view = self.s.state()['mcp_action']
        self.assertEqual(view['id'], key)
        self.assertTrue(view['description'])
        return key

    def decide(self, key, approve=True):
        return self.s.call('mcp_resolve', dict(id=key, approve=approve))

    def test_only_confirmed_export_uses_local_directory_and_selection_once(self):
        key = self.submit()
        with self.assertRaises(ValueError):
            self.decide(key)
        self.assertEqual(self.s.state()['mcp_action']['id'], key)
        with self.assertRaises(ValueError):
            self.submit()
        for invalid in (1, 'true', None):
            with self.assertRaises(ValueError):
                self.decide(key, invalid)
        self.assertFalse(self.decide(key, False)['approved'])
        self.assertFalse(self.s.config['tasks'])
        self.assertFalse((self.root/'export').exists())
        key = self.prompt(format='json', entries={'friend':['0_1_9007199254740993']}, privacy_mode=True,
                          start='2027-01-01',end='2027-01-31')
        self.assertIn('隐私脱敏', self.s.state()['mcp_action']['description'])
        with patch.object(self.s.pool,'submit') as scheduler:
            job = self.decide(key)['result']['job']
            with self.assertRaises(ValueError):
                self.decide(key)
            scheduler.assert_called_once()
            run, task, work = scheduler.call_args.args
            run(task, work)
        self.assertEqual((task['status'],task['count']), ('completed',1),task['detail'])
        self.assertTrue(self.s.task_file(job).is_relative_to(self.root/'export'))
        self.assertFalse(self.path.exists())

    def test_rejects_paths_unrelated_options_invalid_ranges_or_senders_before_proposing(self):
        for args in (dict(format='script'),dict(output='D:/abc'),dict(scope=self.scope),
                     dict(allow_remote_media=True),dict(sessions=[]),dict(sessions=['../other']),
                     dict(sender_ids=['u']),dict(exclude_senders=True),dict(privacy_mode=1),
                     dict(start='2024-02-30'),dict(start='2025-01-01',end='2024-01-31'),
                     dict(entries={'friend':['1']}),dict(entries={SESSION:['0_1_1']})):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.submit(**args)
        for action in ('logout','settings','task_pause','task_resume','collections'):
            with self.assertRaises(ValueError):
                self.submit(action, id='../path')
        self.assertFalse(self.path.exists())
        self.s._config_file.close()
        with self.assertRaisesRegex(ValueError,'桌面'):
            self.submit()

    def test_expired_tampered_or_switched_request_cannot_execute(self):
        key = self.prompt()
        now = time.time()
        with patch.object(mcp_actions.time, 'time', return_value=now+500):
            self.assertIsNone(mcp_actions.pending(self.s))
            with self.assertRaises(ValueError):
                self.decide(key)
        changed = json.loads(self.path.read_bytes())
        changed['args']['sessions'] = [SESSION]
        self.path.write_text(json.dumps(changed),encoding='utf-8')
        with self.assertRaises(ValueError):
            self.decide(key)
        mcp_actions.reset(self.s)
        key = self.prompt()
        self.s.library['wxid'] = 'wxid_second'
        with self.assertRaises(ValueError):
            self.decide(key)
        self.assertFalse(self.s.config['tasks'])

    def test_hidden_or_updated_snapshot_invalidates_confirmation(self):
        key = self.prompt(sessions=['friend',SESSION])
        self.s.call('set_sessions_hidden', dict(scope=self.scope, sessions=['friend'],hidden=True))
        self.assertIsNone(mcp_actions.pending(self.s))
        with self.assertRaises(ValueError):
            self.decide(key)
        key = self.prompt(sessions=[SESSION], sender_ids=['friend'], exclude_senders=True)
        self.assertIn('排除', self.s.state()['mcp_action']['description'])
        with closing(sqlite3.connect(Path(self.s.library['root'])/'contact/contact.db')) as db, db:
            db.execute("UPDATE contact SET remark='修改' WHERE username='friend'")
        with self.assertRaises(ValueError):
            self.decide(key)
        self.assertFalse(self.s.config['tasks'])

    def test_collections_only_after_approval_and_revision_checked_again(self):
        key = self.prompt('collections',op='create',name='出游',sessions=[SESSION])
        self.assertFalse((self.s.root/'organizer').exists())
        group, = self.decide(key)['result']
        def edit(op, **kwargs):
            return self.prompt('collections',op=op,id=group['id'],revision=group['revision'],**kwargs)
        for op, extra in [('add',dict(sessions=['friend'])),('rename',dict(name='旅行')),
                          ('remove',dict(sessions=[SESSION]))]:
            group, = self.decide(edit(op, **extra))['result']
        self.assertEqual((group['name'],group['sessions']),('旅行',['friend']))
        stale = edit('delete')
        group, = self.s.call('collections', dict(scope=self.scope,op='rename',name='新名称',
                                                id=group['id'],revision=group['revision']))
        with self.assertRaises(ValueError):
            self.decide(stale)
        self.assertEqual(self.decide(edit('delete'))['result'], [])

    def test_task_actions_recheck_the_whole_batch_including_hidden_sessions(self):
        with patch.object(self.s.pool,'submit'):
            self.s.call('export',dict(sessions=['friend',SESSION],format='txt',archiveZip=False))
        task = self.s.config['tasks'][0]
        task['status'] = 'running'
        key = self.prompt('task_pause',id=task['id'])
        self.assertFalse(self.s.events[task['id']].is_set())
        self.assertTrue(self.decide(key)['result']['ok'])
        self.assertTrue(self.s.events[task['id']].is_set())
        task.update(status='interrupted',pausing=False)
        key = self.prompt('task_resume', id=task['id'])
        self.s.call('set_sessions_hidden', dict(scope=self.scope,sessions=['friend'],hidden=True))
        with self.assertRaises(ValueError):
            self.decide(key)
        self.assertEqual(len(self.s.config['tasks']),1)
        self.s.call('set_sessions_hidden', dict(scope=self.scope,sessions=['friend'],hidden=False))
        with patch.object(self.s.pool,'submit') as scheduler:
            key = self.prompt('task_resume', id=task['id'])
            new = self.decide(key)['result']['job']
            scheduler.assert_called_once()
        self.assertNotEqual(new, task['id'])
