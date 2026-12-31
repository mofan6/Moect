"""Exercise real scheduled exports with synthetic account data. No external services."""
import json
import sqlite3
import tempfile
import time
import unittest
from contextlib import closing
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from core.schedules import next_run
from core.service import Service
from tests.test_core import SESSION
from tests.test_resources import ASSETS, media_fixture, MP4
from wx4.reader import Wx4Data


class ScheduleTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.enterContext(patch('core.media_codec.app_data_root',return_value=self.root/'codec'))
        self.enterContext(patch('core.resources.ResourceStore._download',return_value=None))
        self.library = media_fixture(self.root/'sample')
        self.s = Service(ASSETS, self.root/'settings')
        self.addCleanup(self.s.shutdown)
        self.s.library = self.s.config['library'] = self.library
        self.s.config['export_dir'] = str(self.root/'out')
        self.s.sessions()
        self.assertEqual(self.s.call('close_status',{})['action'],'ask')
        state = self.s.settings({'schedule_enabled':True,'close_action':'exit'})
        self.data = dict(scope=state['session_scope'],name='归档',sessions=[SESSION],
                         format='html',incremental=True,minutes=60)
        self.worker = self.s.scheduler

    def append(self, number, body='new message', kind=1, stamp=None):
        table = Wx4Data.msg_table_for(SESSION)
        source = Path(self.library['root'])/'message'/'message_0.db'
        with closing(sqlite3.connect(source)) as db, db:
            db.execute(f'INSERT INTO "{table}" VALUES (?,?,?,?,?,?,?,NULL,NULL)',
                       (number,str(number),kind,number,2,stamp or 1800000000+number,body))

    def create(self, **changes):
        row = self.s.call('schedule_save',{**self.data,**changes})['plans'][-1]
        self.key = dict(id=row['id'],scope=self.data['scope'])
        return row

    def execute(self):
        self.s.call('schedule_run',self.key)
        self.worker.tick()
        row = self.worker.rows[self.key['id']]
        self.assertFalse(row.get('error'),row)
        self.assertGreater(row['next'],time.time())
        return row

    def test_queue_increment_and_no_duplicate_or_preview_interference(self):
        for fmt in ('html','json','jsonl'):
            with self.subTest(fmt=fmt):
                self.create(format=fmt,start='2026-01-01')
                first = self.execute()
                entry = Path(first['entry'])
                self.assertTrue(entry.is_file())
                self.s._incremental={'token':'manual'}
                self.append(100+len(self.worker.rows))
                self.assertEqual(self.execute()['entry'],str(entry))
                self.assertEqual(self.s.config['tasks'][-1]['added'],1)
                self.assertEqual(self.s._incremental,{'token':'manual'})
                before = len(self.s.config['tasks'])
                self.assertEqual(self.execute()['message'],'没有新增消息')
                self.assertEqual(len(self.s.config['tasks']),before)
                self.assertFalse(self.s.config['last_export_selections'])

    def test_full_export_range_and_switches(self):
        self.create(format='txt',incremental=False,start='2026-01-01',end='2029-01-01')
        self.execute()
        self.assertTrue(self.s.config['tasks'][-1]['title'].startswith('定时导出'))
        self.assertTrue(self.worker.status()['planned'])
        self.s.settings({'schedule_enabled':False})
        self.assertFalse(self.worker.status()['planned'])
        self.s.settings({'schedule_enabled':True})
        self.s.call('schedule_toggle',self.key)
        self.assertFalse(self.worker.status()['planned'])
        self.s.call('schedule_delete',self.key)
        self.assertFalse(self.worker.rows)

    def test_remember_and_prevent_account_mix(self):
        self.create()
        with patch.object(self.s,'library',dict(self.library,wxid='somebody-else')):
            self.assertFalse(self.worker.current())
            with self.assertRaises(ValueError):
                self.s.call('schedule_run',self.key)
        self.s.shutdown()
        restored=Service(ASSETS,self.root/'settings')
        self.addCleanup(restored.shutdown)
        self.assertEqual(restored.call('close_status',{}),dict(planned=True,busy=False,action='exit'))
        restored.settings({'close_action':'ask'})
        self.assertEqual(restored.state()['close_action'],'ask')

    def test_invalid_and_hidden_sessions_do_not_export(self):
        for patch_data in [dict(minutes=1),dict(at='25:01'),dict(end='2024-05-01'),
                           dict(format='txt'),dict(sessions=['unknown'])]:
            with self.assertRaises(ValueError):
                self.create(**patch_data)
        self.create()
        self.s.call('schedule_run',self.key)
        self.s.config['hidden_sessions'][self.data['scope']]=[SESSION]
        plan=self.s.call('schedule_list',self.data)['plans'][0]
        self.assertIn('已隐藏',plan['blocked'])
        self.worker.tick()
        self.assertTrue(self.worker.rows[self.key['id']]['error'])
        self.assertFalse(self.s.config['tasks'])

    def test_disable_then_immediately_reenable_does_not_publish_inflight_export(self):
        self.create()
        finish = self.s._finish_export_files
        def toggle(*_):
            self.s.settings({'schedule_enabled':False})
            self.s.settings({'schedule_enabled':True})
        def pause(*args, **kwargs):
            toggle()
            return finish(*args, **kwargs)
        self.s.call('schedule_run', self.key)
        toggle()
        self.worker.tick()
        self.assertFalse(self.s.config['tasks'])
        self.s.call('schedule_run', self.key)
        with patch.object(self.s, '_finish_export_files', side_effect=pause) as final:
            self.worker.tick()
            final.assert_called_once()
        self.assertEqual(self.s.config['tasks'][-1]['status'], 'cancelled')
        self.assertFalse(list((self.root/'out').iterdir()))
        entry = Path(self.execute()['entry'])
        original = entry.read_bytes()
        self.append(113)
        self.s.call('schedule_run', self.key)
        with patch('core.incremental.recheck', side_effect=toggle) as guard:
            self.worker.tick()
            guard.assert_called_once()
        self.assertEqual(self.s.config['tasks'][-1]['status'], 'cancelled')
        self.assertEqual(entry.read_bytes(), original)
        self.execute()
        self.assertEqual(self.s.config['tasks'][-1]['added'], 1)

    def test_hide_session_or_switch_account_during_scheduled_publish(self):
        self.create()
        finish = self.s._finish_export_files
        def apply(*args, **kwargs):
            before_write()
            return finish(*args, **kwargs)
        for before_write in (lambda:self.s.set_sessions_hidden(dict(scope=self.key['scope'],sessions=[SESSION],hidden=True)),
                             lambda:self.s.logout()):
            self.s.call('schedule_run',self.key)
            with patch.object(self.s,'_finish_export_files',side_effect=apply) as final:
                self.worker.tick()
                final.assert_called_once()
            self.assertEqual(self.s.config['tasks'][-1]['status'],'cancelled')
            self.assertFalse(list((self.root/'out').iterdir()))
            if self.s.library:
                self.s.set_sessions_hidden(dict(scope=self.key['scope'],sessions=[SESSION],hidden=False))

    def test_no_overwrite_when_archive_gone(self):
        self.create()
        entry=Path(self.execute()['entry'])
        entry.unlink()
        self.s.call('schedule_run',self.key)
        self.worker.tick()
        self.assertTrue(self.worker.rows[self.key['id']]['error'])
        self.assertFalse(entry.exists())
        self.assertEqual(len(self.s.config['tasks']),1)

    def test_refresh_failure_never_exports_stale_snapshot(self):
        with patch.object(type(self.worker),'live',True),patch.object(self.s,'reconnect',create=True,side_effect=ValueError('离线')):
            self.create(refresh=30)
            self.s.call('schedule_run',self.key)
            self.worker.tick()
            self.assertEqual(self.worker.rows[self.key['id']]['message'],'离线')
            self.assertFalse(self.s.config['tasks'])

    def test_manual_run_keeps_schedule_and_queued_can_be_paused(self):
        planned = self.create()['next']
        row = self.worker.rows[self.key['id']]
        row['next'] = planned - 90
        queued = self.s.call('schedule_run', self.key)['plans'][0]
        self.assertTrue(queued['queued'])
        with self.assertRaisesRegex(ValueError, '排队'):
            self.s.call('schedule_run', self.key)
        with self.assertRaisesRegex(ValueError, '排队'):
            self.s.call('schedule_save', {**self.data, **self.key})
        self.s.call('schedule_toggle', self.key)
        self.worker.tick()
        self.assertFalse(self.s.config['tasks'])
        self.s.call('schedule_toggle', self.key)
        self.worker.rows[self.key['id']]['next'] = planned - 90
        after = self.execute()
        self.assertFalse(after['queued'])
        self.assertEqual(after['next'], planned - 90)
        self.assertEqual(len(self.s.config['tasks']), 1)

    def test_edit_keeps_export_and_refresh_clocks_until_explicit_rebuild(self):
        with patch.object(type(self.worker), 'live', True), patch.object(self.worker, 'refresh'):
            self.create(refresh=15)
            old = self.execute()
            old['next'] -= 120
            old['sync'] -= 120
            patch_data = dict(self.data, **self.key, name='新名称', refresh=15)
            self.s.call('schedule_save', patch_data)
            saved = self.worker.rows[self.key['id']]
            for key in ('entry', 'message', 'last', 'refreshed', 'next', 'sync'):
                self.assertEqual(saved[key], old[key], key)
            self.s.call('schedule_save', dict(patch_data, rebuild=True))
            self.assertIsNone(self.worker.rows[self.key['id']]['entry'])
            rebuilt = self.execute()
            self.assertNotEqual(old['entry'], rebuilt['entry'])
            self.assertTrue(Path(old['entry']).is_file())

    def test_due_refresh_recovers_without_exporting_stale_data(self):
        with patch.object(type(self.worker), 'live', True), patch.object(self.worker, 'refresh',
                side_effect=[ValueError('暂时离线'), None]) as refresh:
            self.create(refresh=30)
            row = self.worker.rows[self.key['id']]
            row.update(last=100, message='此前的导出失败', error=True)
            self.worker.tick()
            self.assertEqual(row['refreshError'], '暂时离线')
            self.assertEqual(row['message'], '此前的导出失败')
            self.assertFalse(self.s.config['tasks'])
            self.assertGreater(row['sync'], time.time())
            row['next'] = int(time.time()) - 9
            due = row['next']
            self.worker.tick()
            self.assertEqual(refresh.call_count, 2)
            self.assertEqual(row['next'], due + 3600)
            self.assertFalse(row['refreshError'])
            self.assertFalse(row['error'])
            self.assertTrue(Path(row['entry']).is_file())

    def test_partial_snapshot_may_refresh_but_must_be_complete_before_export(self):
        with patch.object(type(self.worker), 'live', True), patch.object(
                self.s, 'reconnect', create=True, return_value={'job':'synthetic'}) as reconnect:
            self.create(refresh=-1)
            self.library['excluded_shards'] = ['omitted']
            with patch.object(self.worker, 'wait'):
                self.s.call('schedule_run', self.key)
                self.worker.tick()
            self.assertTrue(self.worker.rows[self.key['id']]['error'])
            self.assertFalse(self.s.config['tasks'])
            wait = self.worker.wait
            def refresh(request):
                if request['job'] == 'synthetic':
                    self.library.pop('excluded_shards')
                    return
                return wait(request)
            with patch.object(self.worker, 'wait', side_effect=refresh):
                self.execute()
            self.assertEqual(reconnect.call_count, 2)
            self.assertEqual(len(self.s.config['tasks']), 1)

    def test_source_token_rejects_a_different_backup_of_same_account(self):
        first = self.s.call('schedule_list', self.data)['sourceKey']
        with patch.object(self.s, 'library', dict(self.library, account_dir='', root=str(self.root/'other'))):
            self.assertEqual(self.s.state()['session_scope'], self.data['scope'])
            with self.assertRaisesRegex(ValueError, '数据来源'):
                self.create(sourceKey=first)
            self.assertFalse(self.worker.rows)

    def test_zip_and_encryption_changes_require_confirmation(self):
        self.s.config['archive_options'] = dict(zip=True, encrypt=True, protected_password='synthetic')
        self.create(incremental=False)
        self.s.config['archive_options'] = dict(zip=True)
        with self.assertRaisesRegex(ValueError, '加密已关闭'):
            self.s.call('schedule_run', self.key)
        self.s.call('schedule_save', dict(self.data, **self.key, incremental=False))
        self.execute()
        self.assertTrue(self.s.config['tasks'][-1]['compressed'])
        self.s.config['archive_options'] = {}
        with self.assertRaisesRegex(ValueError, '压缩'):
            self.s.call('schedule_run', self.key)
        self.assertEqual(len(self.s.config['tasks']), 1)

    def test_scheduled_sqlite_no_match_is_not_failure_or_manual_resume(self):
        from tests.test_sqlite_export import sqlite_fixture
        self.library = sqlite_fixture(self.root/'batch')
        self.s.config['library'] = self.s.library = self.library
        self.s.sessions()
        self.create(scope=self.s.state()['session_scope'], format='sqlite', incremental=False,
                    sessions=[SESSION,'friend'], start='2027-01-15T16:01')
        self.key['scope'] = self.s.state()['session_scope']
        with patch('core.deliveries.request', side_effect=AssertionError('unexpected manual resume')):
            result = self.execute()
        self.assertIn('1 个会话无匹配消息', result['message'])
        self.assertEqual(self.s.config['tasks'][-1]['session_failed'], 0)
        self.assertFalse(self.s.config['last_export_selections'])

    def test_moved_archive_requires_explicit_rebuild(self):
        self.create()
        entry = Path(self.execute()['entry'])
        before = entry.read_bytes()
        self.s.config['export_dir'] = str(self.root/'another')
        self.s.call('schedule_run', self.key)
        self.worker.tick()
        self.assertIn('重新建档', self.worker.rows[self.key['id']]['message'])
        self.assertEqual(entry.read_bytes(), before)
        self.s.call('schedule_save', dict(self.data, **self.key, rebuild=True))
        after = Path(self.execute()['entry'])
        self.assertTrue(after.is_relative_to(self.root/'another'))
        self.assertEqual(entry.read_bytes(), before)

    def test_daily_calculation(self):
        today=datetime(2026,12,31,23,40)
        self.assertEqual(next_run(dict(minutes=0,at='23:40'),today.timestamp()),datetime(2027,1,1,23,40).timestamp())

    def test_desktop_timer_runs_without_render_loop(self):
        self.create(incremental=False,format='csv')
        self.s.call('schedule_run',self.key)
        self.s.shutdown()
        desktop=Service(ASSETS,self.root/'settings',desktop=True)
        self.addCleanup(desktop.shutdown)
        deadline=time.monotonic()+15
        row=desktop.scheduler.rows[self.key['id']]
        while not row.get('last') and time.monotonic()<deadline:
            time.sleep(.05)
        self.assertTrue(row.get('last') and not row.get('error'),row)
        self.assertEqual(len(desktop.config['tasks']),1)

    def card(self, meta, typ=51):
        return (f'<appmsg><type>{typ}</type><title>分享</title><finderFeed><nickname>创作者</nickname>'
                '<desc>看海</desc><mediaList><media>'+meta+'</media></mediaList></finderFeed></appmsg>')

    def test_channel_video_and_false_matches(self):
        digest='b'*32
        self.append(81,'<msg>'+self.card(f'<type>4</type><md5>{digest}</md5>')+'</msg>',49)
        self.append(82,'<msg>'+self.card(f'<mediaType>4</mediaType><thumbmd5>{digest}</thumbmd5><url>https://example.com/{digest}.mp4</url>',62)+'</msg>',49)
        self.append(83,'<msg>'+self.card(f'<mediaType>2</mediaType><md5>{digest}</md5>')+'</msg>',49)
        self.append(84,'<msg><appmsg><type>62</type><title>甲拍了拍乙</title><pat/></appmsg></msg>',49)
        self.append(85,'<msg><appmsg><type>51</type><finderLive/></appmsg></msg>',49)
        self.create(format='json',incremental=False)
        self.execute()
        path=Path(self.s.config['tasks'][-1]['files'][0]['path'])
        data=json.loads(path.read_text(encoding='utf8'))
        messages={int(x['server_id']):x for x in data['messages']}
        found=messages[81]
        self.assertEqual(found['kind'],'video')
        self.assertIn('创作者',found['text'])
        self.assertIn('看海',found['text'])
        clip=found['resources'][0]
        self.assertEqual((clip['status'],clip['kind']),('available','video'))
        self.assertEqual((path.parent/clip['path']).read_bytes(),MP4)
        self.assertEqual(messages[82]['resource_status'],'missing')
        self.assertIn('视频号',messages[82]['resource_notice'])
        self.assertNotIn('example.com/'+digest,json.dumps(messages[82]))
        self.assertEqual([messages[i]['kind'] for i in (83,84,85)],['appmsg','system','live'])

    def test_favorite_channel_playback(self):
        import hashlib
        from core.favorites import parse_favorite, FavoriteResources
        from core.resources import ResourceStore
        digest=hashlib.md5(MP4).hexdigest()
        root=Path(self.library['account_dir'])/'business/favorite/data'
        root.mkdir(parents=True)
        (root/'clip.mp4').write_bytes(MP4)
        item=parse_favorite(dict(type=20,local_id=1,update_time=1,realchatname='',fromusr='',
             content='<favitem>'+self.card(f'<type>4</type><md5>{digest}</md5>').removeprefix('<appmsg>').removesuffix('</appmsg>')+'</favitem>'))
        block=item['blocks'][0]
        self.assertEqual(block['kind'],'video')
        out=self.root/'favorite'
        out.mkdir()
        with self.s.read_archive(self.library) as archive, closing(ResourceStore(archive.data,'',out)) as store:
            FavoriteResources(store,self.library).resolve(block)
        self.assertEqual(block['resources'][0]['kind'],'video')

    def test_batch_link_is_independent_of_history(self):
        from tests.test_sqlite_export import sqlite_fixture
        self.library=sqlite_fixture(self.root/'multi')
        self.s.config['library']=self.s.library=self.library
        self.s.sessions()
        self.data.update(scope=self.s.state()['session_scope'])
        self.create(sessions=[SESSION,'friend'])
        path=self.execute()['entry']
        # Selecting the same conversations via a collection may reverse the order.
        self.s.call('schedule_save',{**self.data,**self.key,'sessions':['friend',SESSION]})
        self.assertEqual(self.worker.rows[self.key['id']]['entry'],path)
        self.s.delete_task(self.s.config['tasks'][-1]['id'])
        self.append(150,stamp=1800000900)
        self.assertEqual(self.execute()['entry'],path)
        self.assertEqual(self.s.config['tasks'][-1]['added'],1)

    def test_refresh_runs_independently_and_busy_jobs_defer(self):
        with patch.object(type(self.worker),'live',True),patch.object(self.worker,'refresh') as refresh:
            self.create(refresh=15)
            task=self.s._new_job('export','manual')
            self.worker.tick()
            refresh.assert_not_called()
            self.s.cancel(task['id'])
            self.worker.tick()
            refresh.assert_called_once()
            self.assertEqual(len(self.s.config['tasks']),1)
            self.assertGreater(self.worker.rows[self.key['id']]['sync'],time.time()+850)

    def test_compressed_archives_do_not_silently_turn_into_clear_incremental_exports(self):
        self.create()
        self.s.call('schedule_run',self.key)
        self.s.config['archive_options']={'zip':True,'encrypt':True}
        self.worker.tick()
        self.assertTrue(self.worker.rows[self.key['id']]['error'])
        self.assertFalse(self.s.config['tasks'])

    def test_object_id_only_matches_one_video_in_channels_cache(self):
        key = '12345678912345'
        feed=self.card('<type>4</type>').replace('<finderFeed>',f'<finderFeed><objectId>{key}</objectId>')
        self.append(91,'<msg>'+feed+'</msg>',49)
        root=Path(self.library['account_dir'])
        (root/'msg/video'/(key+'.mp4')).write_bytes(MP4)
        self.create(format='json',incremental=False)
        def last_clip():
            self.execute()
            file=Path(self.s.config['tasks'][-1]['files'][0]['path'])
            return next(m for m in json.loads(file.read_text(encoding='utf-8'))['messages'] if str(m['server_id'])=='91')
        self.assertEqual(last_clip()['resource_status'],'missing')
        folder = root/'cache/finder/video'
        folder.mkdir(parents=True)
        clip=folder/(key+'.mp4')
        clip.write_bytes(b'not a movie')
        self.assertEqual(last_clip()['resource_status'],'missing')
        clip.write_bytes(MP4)
        self.assertEqual(last_clip()['resources'][0]['kind'],'video')

    def test_refresh_is_shared_for_simultaneous_plans(self):
        with patch.object(type(self.worker),'live',True),patch.object(self.s,'reconnect',create=True,
                return_value={'job':'synthetic'}) as reconnect,patch.object(self.worker,'wait'):
            self.create(refresh=15)
            self.create(refresh=15,name='另一份计划')
            self.worker.tick()
            self.worker.tick()
            reconnect.assert_called_once()
            self.assertTrue(all(r.get('refreshed') for r in self.worker.rows.values()))

    def test_migration_keeps_source_bound_plan(self):
        before=dict(self.library,account_dir='')
        self.s.library=self.s.config['library']=before
        self.s.sessions()
        self.data.update(scope=self.s.state()['session_scope'])
        self.create()
        after=dict(before,root=str(self.root/'moved'))
        self.s.library=self.s.config['library']=after
        self.assertFalse(self.worker.current())
        self.s.relocate_session_preferences(before)
        self.assertEqual(self.worker.current()[0]['id'],self.key['id'])

    def test_direct_media_only_and_skip_video(self):
        url='https://video.weixin.qq.com/clip.mp4'
        self.append(89,'<msg>'+self.card('<type>4</type><url>'+url+'</url>')+'</msg>',49)
        self.append(90,'<msg>'+self.card('<type>4</type><url>'+url+'?protected</url><decodeKey>unavailable</decodeKey>')+'</msg>',49)
        clip=self.root/'clip.mp4'
        clip.write_bytes(MP4)
        from core.resources import ResourceStore
        with self.s.read_archive(self.library) as archive:
            cards=[m for m in archive.messages(SESSION) if str(m['server_id']) in ('89','90')]
            self.assertEqual(len(cards),2)
            out=self.root/'downloads'
            out.mkdir()
            with closing(ResourceStore(archive.data,SESSION,out)) as store, patch.object(store,'_download',return_value=clip) as fetch:
                found={str(m['server_id']):store.enrich(m.copy()) for m in cards}
                self.assertEqual(found['89']['resources'][0]['kind'],'video')
                self.assertEqual(found['90']['resource_status'],'missing')
                self.assertEqual([c.args[0] for c in fetch.call_args_list],[url])
                store.skipped={'video'}
                self.assertEqual(store.enrich(cards[0])['resource_status'],'skipped')
                self.assertEqual(fetch.call_count,1)
