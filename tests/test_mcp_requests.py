"""FastMCP tools and a real desktop service, sharing only synthetic local data."""
import json
import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from mcp.server.fastmcp.exceptions import ToolError

from core.data import Archive
from core.service import Service
from core.sqlite_export import message_table
from mcp_server import create_server
from tests.test_core import SESSION
from tests.test_resources import ASSETS
from tests.test_sqlite_export import sqlite_fixture


class MCPRequestTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch('core.media_codec.app_data_root',return_value=self.root/'cache'))
        self.enterContext(patch('core.resources.ResourceStore._download', side_effect=AssertionError('offline only')))
        self.s = Service(ASSETS, self.root/'state', desktop=True)
        self.addCleanup(self.s.shutdown)
        self.s.config['export_dir'] = str(self.root/'output')
        self.s.library = self.s.config['library'] = sqlite_fixture(self.root/'fixture')
        with closing(sqlite3.connect(Path(self.s.library['root'])/'message/message_0.db')) as db, db:
            db.execute(f'UPDATE {message_table("friend")} SET message_content=?', ('电话 13812345678',))
        self.s.sessions()
        self.s.save()
        self.scope = self.s.state()['session_scope']
        self.server = create_server(self.s.root)
        self.restricted = create_server(self.s.root, frozenset({'friend'}))

    async def call(self, tool, restricted=False, **args):
        server = self.restricted if restricted else self.server
        _, result = await server.call_tool(tool, args)
        self.assertNotIn(str(self.root), str(result))
        return result

    async def request(self, tool, **args):
        args.setdefault('revision', (await self.call('history_status'))['revision'])
        result = await self.call(tool, **args)
        self.assertEqual(result['status'],'pending')
        self.assertEqual(self.s.state()['mcp_action']['id'],result['id'])
        return result['id']

    def decide(self, key, approve=True):
        return self.s.call('mcp_resolve', dict(id=key, approve=approve))

    def hide(self, uid):
        self.s.call('set_sessions_hidden', dict(scope=self.scope,sessions=[uid],hidden=True))

    def wait_job(self, uid):
        self.s.pool.submit(lambda:None).result(timeout=15)
        return next(t for t in self.s.config['tasks'] if t['id']==uid)

    async def test_restricted_selected_export_matches_redaction_and_file_verification(self):
        source = await self.call('read_messages', restricted=True, session_id='friend')
        message, = source['messages']
        self.assertIn('13812345678', message['text'])
        ids = [message['entry_id']]
        preview = await self.call('preview_redaction', restricted=True, session_id='friend',selected_entries=ids)
        self.assertEqual(preview['items'][0]['text'],'电话 [手机号]')
        args = dict(restricted=True, session_ids=['friend'], entries={'friend':ids},format='json')
        declined = await self.request('request_export', **args)
        self.assertFalse(self.decide(declined, False)['approved'])
        self.assertFalse(self.s.config['tasks'])
        self.assertFalse((self.root/'output').exists())
        key = await self.request('request_export', **args)
        job = self.decide(key)['result']['job']
        task = self.wait_job(job)
        self.assertEqual(task['status'],'completed', task['detail'])
        path = self.s.task_file(job)
        data = json.loads(path.read_bytes())
        self.assertEqual(data['messages'][0]['text'], preview['items'][0]['text'])
        self.assertNotIn('13812345678', str(data))
        self.assertEqual((await self.call('list_exports',restricted=True))['items'][0]['id'],job)
        check = dict(task_id=job,action='verify',restricted=True)
        self.assertEqual((await self.call('inspect_export', **check))['errors'], 0)
        path.write_bytes(b'changed')
        self.assertEqual((await self.call('inspect_export', **check))['errors'], 1)
        self.hide('friend')
        self.assertEqual((await self.call('list_exports',restricted=True))['items'],[])
        with self.assertRaises(ToolError):
            await self.call('inspect_export', **check)

    async def test_group_member_selection_and_missing_attachment_details(self):
        members = await self.call('list_group_members',session_id=SESSION)
        self.assertIn('friend', {m['id'] for m in members['items']})
        messages = await self.call('read_messages',session_id=SESSION)
        entry = next(m['entry_id'] for m in messages['messages'] if m['message_id']=='15')
        key = await self.request('request_export', session_ids=[SESSION],sender_ids=['friend'],
                                 entries={SESSION:[entry]},format='json',privacy_mode=False)
        job = self.decide(key)['result']['job']
        task = self.wait_job(job)
        self.assertEqual((task['status'],task['count']), ('completed',1), task['detail'])
        report = await self.call('inspect_export',task_id=job)
        self.assertEqual(report['total'],1)
        item, = report['items']
        self.assertEqual((item['account_chat'],item['anchor']), (SESSION,entry))
        self.assertNotIn('identity', item)
        self.assertEqual((await self.call('list_exports',restricted=True))['items'],[])
        with self.assertRaises(ToolError):
            await self.call('inspect_export',task_id=job,restricted=True)

    async def test_collection_writes_require_unrestricted_client_and_desktop_consent(self):
        args = dict(op='create',session_ids=['friend'],name='临时分组')
        with self.assertRaises(ToolError):
            await self.request('request_collection_change', restricted=True, **args)
        args['session_ids'].append(SESSION)
        key = await self.request('request_collection_change', **args)
        self.assertEqual((await self.call('list_collections'))['items'],[])
        self.decide(key)
        group, = (await self.call('list_collections',restricted=True))['items']
        self.assertEqual(group['count'],1)
        self.assertEqual((await self.call('list_collections',restricted=True,collection_id=group['id']))['items'],['friend'])
        rename = dict(op='rename',name='出游',collection_id=group['id'],group_revision=group['group_revision'])
        with self.assertRaises(ToolError):
            await self.request('request_collection_change', restricted=True, **rename)
        self.decide(await self.request('request_collection_change', **rename))
        self.assertEqual((await self.call('list_collections'))['items'][0]['name'],'出游')
        self.hide('friend')
        self.assertEqual((await self.call('list_collections',restricted=True))['items'],[])
        self.assertEqual((await self.call('list_collections',collection_id=group['id']))['items'],[SESSION])

    async def test_mixed_permissions_hidden_or_stale_revision_never_reach_desktop(self):
        with self.assertRaises(ToolError):
            await self.request('request_export',restricted=True,session_ids=['friend',SESSION])
        old = (await self.call('history_status'))['revision']
        self.hide(SESSION)
        for tool, args in [('request_export',dict(session_ids=[SESSION])),
                           ('request_export',dict(session_ids=['friend'],output='D:/test')),
                           ('request_export',dict(session_ids=['friend'],privacy_mode='false')),
                           ('request_export',dict(session_ids=['friend'],revision=old)),
                           ('request_collection_change',dict(op='create',name='测试',session_ids=[SESSION])),
                           ('preview_redaction',dict(session_id=SESSION))]:
            with self.subTest(tool=tool), self.assertRaises(ToolError):
                await self.request(tool, **args)
        self.assertIsNone(self.s.state()['mcp_action'])
        self.assertFalse(self.s.config['tasks'])

    async def test_real_batch_pause_and_resume_requires_confirmation_both_times(self):
        started, release = threading.Event(), threading.Event()
        original = Archive.message_count
        def hold(archive, *args, **kwargs):
            started.set()
            if not release.wait(15):
                raise ValueError('synthetic test timed out')
            return original(archive, *args, **kwargs)
        key = await self.request('request_export',session_ids=['friend',SESSION],format='txt')
        with patch.object(Archive,'message_count',hold):
            job = self.decide(key)['result']['job']
            try:
                self.assertTrue(started.wait(5))
                with self.assertRaises(ToolError):
                    await self.request('request_task_action',task_id=job,action='pause',restricted=True)
                key = await self.request('request_task_action',task_id=job,action='pause')
                self.assertFalse(self.s.events[job].is_set())
                self.decide(key)
                self.assertTrue(self.s.events[job].is_set())
            finally:
                release.set()
        self.assertEqual(self.wait_job(job)['status'],'interrupted')
        key = await self.request('request_task_action',task_id=job,action='resume')
        self.assertEqual(len(self.s.config['tasks']),1)
        following = self.decide(key)['result']['job']
        task = self.wait_job(following)
        self.assertEqual((task['status'],task['session_total']), ('completed',2), task['detail'])
        self.assertEqual((await self.call('list_exports',restricted=True))['items'],[])

    async def test_assistant_keeps_chat_filters_inside_authorized_sessions(self):
        args = dict(mode='ask',query='电话',chat='friend',start='2027-01-01T00:00',end='2027-01-31T23:59:59.999999')
        scope = create_server(self.s.root, frozenset({SESSION}))
        with patch('core.discovery_knowledge._api',side_effect=AssertionError('no model needed')):
            hit, = (await self.call('discover_messages', **args))['items']
            self.assertEqual(hit['session_id'],'friend')
            self.assertFalse((await scope.call_tool('discover_messages',args))[1]['items'])
            for extra in (dict(chat='不存在的名称'),dict(sender='未发言的人'),dict(end='2027-01-01T00:00:59.999999')):
                self.assertFalse((await self.call('discover_messages', **(args | extra)))['items'])

    async def test_hidden_aliases_indexes_contacts_and_discovery_are_scoped(self):
        from core import organizer
        signal = '13812345678'
        await self.call('sync_index')
        self.assertEqual(len((await self.call('search_history',query=signal))['items']),1)
        for mode in ('ask','semantic','text'):
            result = await self.call('discover_messages',mode=mode,query=signal,restricted=True)
            self.assertEqual({h['session_id'] for h in result['items']}, {'friend'})
        self.assertFalse((await self.call('contact_changes'))['enabled'])
        self.s.config['contact_tracking']=[self.scope]
        self.s.save()
        with organizer._connect(self.s,self.scope) as db:
            db.executemany('INSERT INTO changes VALUES(?,?,?,?,?)',
                [('friend',1,'名称变化','A','B'), (SESSION,2,'名称变化','C','D')])
        changes = await self.call('contact_changes',restricted=True)
        self.assertEqual([r['previous'] for r in changes['items']],['A'])
        self.hide('friend')
        for mode in ('ask','semantic','text','media'):
            self.assertFalse((await self.call('discover_messages',mode=mode,query=signal,restricted=True))['items'])
        self.assertFalse((await self.call('contact_changes',restricted=True))['items'])
        self.assertFalse((await self.call('search_history',query=signal))['items'])
        self.assertFalse((await self.call('list_conversations',restricted=True))['conversations'])
        for uid in ('friend','local-msg:'+message_table('friend')[4:]):
            with self.assertRaises(ToolError):
                await self.call('read_messages',session_id=uid)

    async def test_reports_and_local_knowledge_respect_opt_in(self):
        args = dict(session_id=SESSION,year=2027)
        for mode in ('group','timeline'):
            with self.assertRaises(ToolError):
                await self.call('annual_report',mode=mode,**args)
        self.s.config.update(group_annual_enabled=True,annual_enabled=True)
        self.s.save()
        for mode in ('group','timeline'):
            with self.assertRaises(ToolError):
                await self.call('annual_report',mode=mode,**args)
            with patch('core.plus_catalog.require_group') as check:
                data=await self.call('annual_report',mode=mode,**args)
                check.assert_called_once_with(self.s.root)
            self.assertEqual(data['mode'],mode)
            with self.assertRaises(ToolError):
                await self.call('annual_report',mode=mode,restricted=True,**args)
        for mode in ('personal','pair'):
            data=await self.call('annual_report',mode=mode,session_id='friend',year=2027,restricted=True)
            self.assertEqual(data['total'],1)
        with patch('core.discovery_knowledge._api',return_value={'models':[{'name':'local','digest':'abc'},
                {'name':'online','digest':'abc','remote_host':'example.invalid'}]}):
            self.assertEqual((await self.call('list_local_models'))['models'],['local'])
            with self.assertRaises(ToolError):
                await self.call('discover_messages',mode='ask',query='电话',model='online')

    async def test_partial_incremental_receipt_does_not_leak_other_conversations(self):
        job = self.s._new_job('export','批量增量更新',session_scope=self.scope,status='completed',
            added=1, session_progress=[dict(session='friend')],session_total=1, receipt='folder')
        for ids in (None, ['friend',SESSION]):
            if ids:
                job['_archive_sessions']=ids
                self.s.save()
            self.assertFalse((await self.call('list_exports', restricted=True))['items'])
            self.assertEqual(len((await self.call('list_exports'))['items']),1)
            with self.assertRaises(ToolError):
                await self.call('inspect_export',task_id=job['id'],restricted=True)
        self.hide(SESSION)
        self.assertFalse((await self.call('list_exports'))['items'])

    async def test_changed_database_cannot_leave_an_approvable_request(self):
        from core import mcp_actions
        submit=mcp_actions.submit
        def replace_then_submit(*args,**kwargs):
            with closing(sqlite3.connect(Path(self.s.library['root'])/'message/message_0.db')) as db, db:
                db.execute(f'UPDATE {message_table("friend")} SET message_content=?',('changed',))
            return submit(*args,**kwargs)
        with patch.object(mcp_actions,'submit',side_effect=replace_then_submit),self.assertRaises(ToolError):
            await self.request('request_export',session_ids=['friend'])
        self.assertFalse((self.s.root/mcp_actions.NOTICE).exists())
