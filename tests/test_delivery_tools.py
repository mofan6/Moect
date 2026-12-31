"""Exercise the production export queue with offline multi-chat test fixtures."""
import unittest
from pathlib import Path
from unittest.mock import patch

from core import service
from tests import test_incremental_batch as batch, test_media_updates as media


class DeliveryTests(unittest.TestCase):
    setUp = batch.IncrementalBatchTests.setUp
    export = batch.IncrementalBatchTests.export
    preview = batch.IncrementalBatchTests.preview
    run_job = batch.IncrementalBatchTests.run_job

    def verify(self, task):
        result = self.service.call('task_verify', {'id':task['id']})
        self.assertGreater(result['count'], 0)
        self.assertEqual(result['errors'], 0, result)

    def test_verify_after_changing_removing_and_adding_files(self):
        task = self.export(sessions=list(batch.ROWS))
        self.verify(task)
        folder = self.service.task_folder(task['id'])
        entry = self.service.task_file(task['id'])
        entry.write_bytes(b'edited')
        next(folder.glob('*/index.html')).unlink()
        (folder/'test.js').write_bytes(b'extra')
        result = self.service.call('task_verify', {'id':task['id']})
        self.assertEqual(result['errors'], 3, result)
        self.assertEqual({r['state'] for r in result['changes']},{'已变化','新增','缺失'})

    def test_zip_sqlite(self):
        for fmt in ('html','sqlite'):
            for packed in (True,False):
                with self.subTest(fmt=fmt,packed=packed):
                    job = self.export(sessions=list(batch.ROWS),format=fmt,archiveZip=packed)
                    self.verify(job)
                    if packed:
                        self.service.task_file(job['id']).unlink()
                        result = self.service.call('task_verify',{'id':job['id']})
                        self.assertEqual(result['changes'][0]['state'],'缺失')

    def test_latest_generation_only(self):
        for fmt in ('html','json','jsonl'):
            for sessions in ([batch.SESSION],list(batch.ROWS)):
                with self.subTest(fmt=fmt,batch=len(sessions)>1):
                    task = self.export(sessions=sessions, start=batch.MINUTE,end=batch.MINUTE,format=fmt)
                    self.verify(task)
                    updated = self.run_job('start_incremental', {'token':self.preview(task)['token']})
                    self.assertEqual(updated['status'],'completed', updated['detail'])
                    self.assertNotIn('receipt',task)
                    self.verify(updated)

    def pause(self, **options):
        def interrupt(count, fn, check, on_wait):
            yield fn(0)
            self.service.call('task_pause',{'id':self.service.config['tasks'][-1]['id']})
            check()
        with patch.object(self.service,'_run_export_batch',side_effect=interrupt):
            job = self.run_job('export',dict({'sessions':list(batch.ROWS),'format':'html','archiveZip':False},**options))
        self.assertEqual(job['status'],'interrupted',job['detail'])
        self.assertNotIn('_resume',self.service.public_task(job))
        self.assertTrue(self.service.public_task(job)['can_resume'])
        return job, Path(self.service.config['export_dir'])/('.partial_'+job['id'])

    def resume(self, task, expected):
        with patch('core.service.export_session',wraps=service.export_session) as worker:
            job = self.run_job('task_resume',{'id':task['id']})
        self.assertEqual(job['status'],'completed',job['detail'])
        self.assertEqual(worker.call_count, expected)
        self.assertEqual(job['count'],10)
        self.verify(job)
        with self.assertRaises(ValueError):
            self.service.call('task_resume',{'id':task['id']})

    def test_checkpoints_across_packaging_and_privacy_options(self):
        for values in ({'format':'sqlite'}, {'format':'jsonl','archiveZip':True}, {'privacyMode':True}):
            with self.subTest(**values):
                task, folder = self.pause(**values)
                self.resume(task,2)
                self.assertFalse(folder.exists())

    def test_retry_only_failed_chat(self):
        original = service.export_session
        def fail(archive,session,*args,**kwargs):
            if session['username']=='friend':
                raise ValueError('synthetic unavailable chat')
            return original(archive,session,*args,**kwargs)
        with patch('core.service.export_session',side_effect=fail):
            task = self.export(sessions=list(batch.ROWS))
        self.assertEqual(task['session_failed'],1)
        self.verify(task)
        retried = self.run_job('task_resume',{'id':task['id']})
        self.assertEqual(retried['status'],'completed',retried['detail'])
        self.assertEqual(retried['count'],2)
        self.verify(retried)
        self.verify(task)

    def test_pause_is_retained_when_history_is_full(self):
        self.service.config['tasks'] = [
            dict(id=f'{i:032x}',kind='export',status='completed',finished_at=i+1,title='history')
            for i in range(80)]
        job, folder = self.pause()
        self.assertEqual(len(self.service.config['tasks']),80)
        self.assertIn(job,self.service.config['tasks'])
        self.assertTrue(folder.exists())
        self.resume(job,2)

    def test_pause_resume_after_restart(self):
        self.service.config['library'] = self.service.library
        task, folder = self.pause()
        self.service.shutdown()
        self.service = service.Service(batch.ASSETS,self.root/'state')
        self.addCleanup(self.service.shutdown)
        self.resume(task,2)
        self.assertFalse(folder.exists())

    def test_recover_changed_and_invalidated_checkpoints(self):
        task, folder = self.pause()
        next(folder.glob('*/index.html')).write_bytes(b'edited')
        self.resume(task,3)
        task, folder = self.pause()
        self.service.config['export_dir'] = str(self.root/'other')
        with self.assertRaises(ValueError):
            self.service.call('task_resume',{'id':task['id']})

    def test_discard_owns_only_intact_checkpoints(self):
        job, folder = self.pause()
        self.service.delete_task(job['id'])
        self.assertFalse(folder.exists())
        task, folder = self.pause()
        extra = next(folder.iterdir())/'my-file.txt'
        extra.write_text('user')
        self.service.delete_task(task['id'])
        self.assertEqual(extra.read_text(),'user')

    def test_batch_failure_keeps_completed_chats(self):
        def fail(count, fn, check, on_wait):
            yield fn(0)
            raise OSError('simulated interruption')
        with patch.object(self.service,'_run_export_batch',side_effect=fail):
            job = self.run_job('export',dict(sessions=list(batch.ROWS),format='html',archiveZip=False))
        self.assertEqual(job['status'],'failed')
        self.resume(job,2)


class RepairReceiptTests(unittest.TestCase):
    setUp = media.MediaUpdateTests.setUp
    run_job = media.MediaUpdateTests.run_job
    export = media.MediaUpdateTests.export
    preview = media.MediaUpdateTests.preview
    start = media.MediaUpdateTests.start
    verify = DeliveryTests.verify

    def test_attachment_repaired(self):
        def issues(job):
            rows = self.service.call('task_issues',{'id':job['id']})
            return {r['anchor']:r['reason'] for r in rows['items']}
        self.thumb.write_bytes(media.PNG)
        original = self.export()
        self.assertEqual(issues(original)['0_15_15'],'thumbnail')
        self.full.write_bytes(media.png(48))
        updated = self.start(self.preview(original))
        self.assertEqual(updated['status'],'completed',updated['detail'])
        self.assertNotIn('0_15_15',issues(updated))
        self.verify(updated)
