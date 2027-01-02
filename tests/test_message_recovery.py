"""Synthetic group messages and plain images. No live client or network required."""
import base64
import json
import shutil
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from core import media_preview
from core.data import Archive
from core.exporting import export_session
from core.resources import ResourceStore
from tests import test_media_updates as updates
from tests.test_core import SESSION, fixture
from tests.test_resources import ASSETS
from wx4 import WECHAT_TIME_ZONE
from wx4.reader import Wx4Data, _xml


class GroupMessageTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.lib = fixture(self.root/'db', 2)
        self.table = Wx4Data.msg_table_for(SESSION)
        self.enterContext(patch('core.media_codec.app_data_root', return_value=self.root/'cache'))

    def message(self, text, kind=(57 << 32) | 49, compressed=None):
        with closing(sqlite3.connect(self.root/'db/message/message_0.db')) as db, db:
            db.execute(f'UPDATE "{self.table}" SET message_content=?,local_type=?,compress_content=?',
                       (text, kind, compressed))
        with closing(Archive(self.lib)) as a:
            preview = a.numbered_page(SESSION, {}, 1, 2)[0][-1]
            exported = next(a.messages(SESSION, for_export=True))
            self.assertEqual(preview['text'], exported['text'])
            return exported

    def test_declaration_in_wrapper_preserves_reply_and_cdata(self):
        value = ('<msg>\n<?xml version="1.0" encoding="UTF-8"?>\n<appmsg><title><![CDATA[A & B]]></title>'
                 '<type>57</type><refermsg><displayname>昵称</displayname><type>1</type>'
                 '<content><![CDATA[<?xml version="1.0"?> & text]]></content></refermsg></appmsg></msg>')
        msg = self.message(value)
        self.assertEqual((msg['kind'], msg['text']), ('quote', 'A & B'))
        self.assertEqual(msg['extra']['reply']['text'], '<?xml version="1.0"?> & text')
        self.assertEqual(self.message(value, 1)['text'], value)

    def test_forward_is_exported_with_nested_messages(self):
        text = ('<msg><?xml version="1.0"?><appmsg><type>19</type><title>聊天记录</title>'
                '<recorditem><![CDATA[<recordinfo><datalist><dataitem datatype="1">'
                '<datadesc>明细甲</datadesc></dataitem><dataitem datatype="1">'
                '<datadesc>明细乙</datadesc></dataitem></datalist></recordinfo>]]></recorditem></appmsg></msg>')
        self.assertEqual(self.message(text, (19 << 32) | 49)['kind'], 'chatrecord')
        with closing(Archive(self.lib)) as a:
            result = export_session(a, a.sessions()[0], dict(format='html', quickExport=True),
                                    self.root, ASSETS, lambda *_: None, lambda: None)
        folder = Path(result['path']).parent
        page, = folder.glob('forward_*.json')
        self.assertEqual([x['text'] for x in json.loads(page.read_bytes())['messages']], ['明细甲', '明细乙'])

    def test_truncated_reply_only_recovers_complete_outer_title(self):
        msg = self.message('<msg><appmsg><title>外层 & 回复</title><type>57</type><refermsg><content>未结束')
        self.assertEqual((msg['kind'], msg['text']), ('quote', '外层 & 回复'))
        self.assertNotIn('reply', msg['extra'])
        for bad in ('<msg><appmsg><title>未结束', '<msg><appmsg><refermsg><title>内层</title>',
                    '<msg><appmsg><type>5</type><title>其他卡片</title><bad>'):
            self.assertEqual(self.message(bad, 49)['text'], '[应用消息]')
        self.assertIsNone(_xml('<msg><appmsg><title>broken'))

    def test_incomplete_direct_reference_without_subtype_keeps_reply_only(self):
        for subtype, expected in [('', '有回复'), ('<type>5</type>', '[应用消息]')]:
            body = '<msg><appmsg><title>有回复</title>' + subtype + '<refermsg><content>截断'
            self.assertEqual(self.message(body, 49)['text'], expected)

    def test_valid_alternate_column_and_literal_xml_text(self):
        value = '<msg><appmsg><type>57</type><title>有效正文</title></appmsg></msg>'
        self.assertEqual(self.message(value, compressed='<msg><broken')['text'], '有效正文')
        self.assertEqual(self.message(value.replace('有效正文','甲\x01乙'))['text'], '甲乙')
        self.assertEqual(self.message('a < b & c', 1)['text'], 'a < b & c')


class DisplayImageTests(unittest.TestCase):
    run_job = updates.MediaUpdateTests.run_job
    export = updates.MediaUpdateTests.export
    preview = updates.MediaUpdateTests.preview
    start = updates.MediaUpdateTests.start

    def setUp(self):
        updates.MediaUpdateTests.setUp(self)
        month = datetime.fromtimestamp(1800000015, WECHAT_TIME_ZONE).strftime('%Y-%m')
        self.folder = self.account/'cache'/month/'Message'/self.table[4:]
        self.temp = self.folder/'ImageTemp'/'15_1800000015_mid_temp_convert'
        self.temp.parent.mkdir(parents=True)
        self.payload = dict(session=SESSION, shard=0, local_id=15, server_id='15')

    def show(self, retry=False):
        with closing(Archive(self.library)) as a:
            return media_preview.preview(a, self.library, dict(self.payload, retry=retry),
                                         self.service.storage_root/'previews', lambda: None)

    def saved(self, task):
        entry = self.service.task_file(task['id'])
        row = next(m for m in updates.archive_rows(entry) if m['server_id'] == '15')
        return row, entry.parent

    def test_display_copy_and_later_upgrade_in_place(self):
        self.temp.write_bytes(updates.png(16))
        with patch('core.resources.stream_media', side_effect=AssertionError('network')):
            visible = self.show()
        self.assertEqual(base64.b64decode(visible['url'].split(',')[1]), updates.png(16))
        self.assertTrue(visible['retryable'])
        self.assertIn('缓存图', visible['notice'])
        first = self.export()
        item, folder = self.saved(first)
        self.assertEqual(item['resources'][0]['quality'], 'cached')
        self.assertEqual((folder/item['resources'][0]['path']).read_bytes(),updates.png(16))
        self.assertFalse(self.preview(first)['choices'])
        self.full.write_bytes(updates.png(50))
        job = self.start(self.preview(first))
        self.assertEqual(job['status'], 'completed', job['detail'])
        row, folder = self.saved(job)
        self.assertEqual((folder/row['resources'][0]['path']).read_bytes(), updates.png(50))
        self.assertEqual(self.show()['notice'], '')
        self.assertFalse(self.preview(job)['choices'])

    def test_only_the_correct_group_time_and_valid_pixels_are_used(self):
        other = self.folder.parent/('d'*32)/'ImageTemp'/self.temp.name
        other.parent.mkdir(parents=True)
        other.write_bytes(updates.png(25))
        self.temp.with_name('15_1800000016_mid_temp_convert').write_bytes(updates.png(32))
        self.temp.write_bytes(b'not a photo')
        initial = self.show()
        self.assertNotIn('url', initial)
        self.assertNotIn('CDN', initial['notice'])
        self.assertIn('本地', initial['notice'])
        with closing(Archive(self.library)) as a, closing(ResourceStore(a.data, SESSION, self.out)) as store:
            row = next(m for m in a.messages(SESSION) if m['local_id']==15)
            self.temp.write_bytes(updates.png(12))
            self.assertFalse(store.enrich(dict(row,server_id='999'))['resources'])
            self.assertFalse(store.enrich(dict(row,_forward_item=True))['resources'])
            self.assertEqual(store.enrich(row)['resources'][0]['source'],'display_cache')
        self.assertEqual(self.saved(self.export(quickExport=True))[0]['resource_status'],'skipped')

    def test_same_second_and_id_in_another_shard_is_ambiguous(self):
        self.temp.write_bytes(updates.png(12))
        with closing(sqlite3.connect(self.source.with_name('message_1.db'))) as db, db:
            db.execute(f'INSERT INTO "{self.table}" VALUES (15, "other", 3, 15, 2, 1800000015, ?, NULL, NULL)',
                       ('<msg><img/></msg>',))
        self.assertNotIn('url', self.show())

    def test_thumbnail_only_and_retry(self):
        thumb = self.folder/'Thumb'/'15_1800000015_thumb.jpg'
        thumb.parent.mkdir()
        thumb.write_bytes(updates.png(6))
        self.assertTrue(self.show()['retryable'])
        self.assertIn('缩略图', self.show()['notice'])
        self.temp.write_bytes(updates.png(35))
        self.assertEqual(base64.b64decode(self.show(retry=True)['url'].split(',')[1]), updates.png(35))
        self.full.write_bytes(updates.png(51))
        self.assertEqual(base64.b64decode(self.show(retry=True)['url'].split(',')[1]), updates.png(51))

    def test_display_cache_does_not_append_metadata_or_downgrade_on_retry(self):
        self.temp.write_bytes(updates.png(30) + b'private cache trailer')
        self.assertEqual(base64.b64decode(self.show()['url'].split(',')[1]), updates.png(30))
        self.temp.write_bytes(updates.png(10))
        self.assertEqual(base64.b64decode(self.show(retry=True)['url'].split(',')[1]), updates.png(30))
        item, folder = self.saved(self.export())
        self.assertEqual((folder/item['resources'][0]['path']).read_bytes(), updates.png(30))

    def test_smaller_display_copy_never_replaces_a_visible_thumbnail(self):
        self.thumb.write_bytes(updates.png(32))
        task = self.export()
        self.temp.write_bytes(updates.png(12))
        self.assertFalse(self.preview(task)['choices'])
        self.assertEqual(base64.b64decode(self.show()['url'].split(',')[1]), updates.png(32))
        item, folder = self.saved(self.export())
        self.assertEqual((folder/item['resources'][0]['path']).read_bytes(), updates.png(32))

    def test_saved_preview_requires_exact_content_and_untampered_file(self):
        self.full.write_bytes(updates.png(42))
        self.assertIn('url', self.show())
        self.full.unlink()
        row, folder = self.saved(self.export())
        item = row['resources'][0]
        self.assertEqual(item['source'], 'preview_cache')
        self.assertEqual((folder/item['path']).read_bytes(), updates.png(42))
        with closing(Archive(self.library,cache_root=self.service.storage_root)) as a:
            m = next(m for m in a.messages(SESSION) if m['local_id']==15)
            self.assertIsNone(media_preview.saved_preview(a.data, SESSION, dict(m,content='changed')))
            self.assertIsNone(media_preview.saved_preview(a.data, 'different', m))
            entry = next((self.service.storage_root/'previews').rglob('preview.json'))
            meta = json.loads(entry.read_bytes())
            target = entry.parent/meta['path']
            target.write_bytes(updates.png(20))
            meta['stamp'] = [target.stat().st_size,target.stat().st_mtime_ns]
            entry.write_text(json.dumps(meta),encoding='utf8')
            self.assertIsNone(media_preview.saved_preview(a.data, SESSION, m))
        self.temp.write_bytes(updates.png(22))
        self.assertEqual(base64.b64decode(self.show(retry=True)['url'].split(',')[1]), updates.png(22))

    def test_refresh_preserves_verified_preview_only_for_the_same_account_and_image(self):
        self.full.write_bytes(updates.png(44))
        self.assertIn('url', self.show())
        self.full.unlink()
        other = self.root/'refreshed'
        shutil.copytree(self.library['root'], other)
        refreshed = dict(self.library, root=str(other), media_revision='new')
        with closing(Archive(refreshed, cache_root=self.service.storage_root)) as archive:
            msg = next(m for m in archive.messages(SESSION) if m['local_id'] == 15)
            response = media_preview.preview(archive, refreshed, self.payload,
                                             self.service.storage_root/'previews', lambda: None)
            self.assertEqual(base64.b64decode(response['url'].split(',')[1]), updates.png(44))
            self.assertEqual(media_preview.saved_preview(archive.data, SESSION, msg), (updates.png(44), 'original'))
            for change in ({'server_id': '0'}, {'server_id': '16'}, {'sender_wxid':'another'},
                           {'create_time':msg['create_time']+1}, {'content':'different'}):
                self.assertIsNone(media_preview.saved_preview(archive.data, SESSION, dict(msg, **change)))
        for identity in ({'wxid':'other'}, {'account_dir':str(self.root/'second')}, {'wxid':''}):
            with closing(Archive(dict(refreshed, **identity), cache_root=self.service.storage_root)) as archive:
                self.assertIsNone(media_preview.saved_preview(archive.data, SESSION, msg))

    def test_quality_summary_follows_incremental_replacement(self):
        first = self.export()
        self.assertEqual(first['resource_summary']['image_missing'], 1)
        self.temp.write_bytes(updates.png(12))
        second = self.start(self.preview(first))
        self.assertEqual(second['status'], 'completed', second.get('detail'))
        self.assertEqual(second['resource_summary'].get('image_missing', 0), 0)
        self.assertEqual(second['resource_summary']['image_cached'], 1)
        self.temp.write_bytes(updates.png(36))
        third = self.start(self.preview(second))
        self.assertEqual(third['status'], 'completed', third.get('detail'))
        row, folder = self.saved(third)
        self.assertEqual((folder/row['resources'][0]['path']).read_bytes(), updates.png(36))
        self.assertFalse(self.preview(third)['choices'])
        self.full.write_bytes(updates.png(80))
        final = self.start(self.preview(third))
        self.assertEqual(final['resource_summary'].get('image_cached',0), 0)
        self.assertEqual(final['resource_summary'],self.export()['resource_summary'])

    def test_normal_thumbnail_and_explicit_image_exclusion_are_distinguished(self):
        self.thumb.write_bytes(updates.png(6))
        task = self.export()
        self.assertEqual(task['resource_summary']['image_thumbnail'], 1)
        self.assertFalse(task['resource_summary'].get('image_missing'))
        excluded = self.export(skipDownloadResourceTypes=['image'])
        self.assertFalse(any(excluded['resource_summary'].get(k) for k in ('image_thumbnail','image_missing','image_cached')))

    def test_saved_preview_remains_preferred_to_low_quality_attachment(self):
        self.full.write_bytes(updates.png(41))
        self.assertIn('url', self.show())
        self.full.unlink()
        (self.images/(self.digest+'_c.png')).write_bytes(updates.png(10))
        row, folder = self.saved(self.export())
        self.assertEqual((folder/row['resources'][0]['path']).read_bytes(),updates.png(41))
        self.assertEqual(row['resources'][0]['quality'],'original')

    def test_regular_cache_file_remains_eligible_for_a_better_copy(self):
        (self.images/(self.digest+'_c.png')).write_bytes(updates.png(18))
        first = self.export()
        self.assertEqual(first['resource_summary'].get('image_cached'), 1)
        self.assertFalse(self.preview(first)['choices'])
        self.full.write_bytes(updates.png(40))
        updated = self.start(self.preview(first))
        self.assertEqual(updated['status'], 'completed', updated.get('detail'))
        row, folder = self.saved(updated)
        self.assertEqual((folder/row['resources'][0]['path']).read_bytes(),updates.png(40))

    def test_missing_then_only_a_thumbnail_then_full_size_without_duplicate_repairs(self):
        first = self.export()
        self.thumb.write_bytes(updates.png(9))
        plan = self.preview(first)
        self.assertEqual(plan['repaired'], 1)
        second = self.start(plan)
        self.assertEqual(second['status'], 'completed', second.get('detail'))
        row, folder = self.saved(second)
        self.assertEqual(row['resource_status'], 'missing')
        self.assertEqual(row['resources'][0]['role'], 'thumbnail')
        self.assertEqual((folder/row['resources'][0]['path']).read_bytes(), updates.png(9))
        self.assertEqual(second['resource_summary'], self.export()['resource_summary'])
        self.assertFalse(self.preview(second)['choices'])
        self.full.write_bytes(updates.png(64))
        final = self.start(self.preview(second))
        self.assertEqual(final['status'], 'completed', final.get('detail'))
        row, folder = self.saved(final)
        self.assertEqual(row['resources'][0]['role'], 'main')
        self.assertNotIn('resource_status', row)
        self.assertEqual(final['resource_summary'], self.export()['resource_summary'])
        self.assertFalse(self.preview(final)['choices'])

    def test_retry_thumbnail_can_fill_blank_archive_once(self):
        first = self.export()
        thumb = self.folder/'Thumb'/'15_1800000015_thumb.jpg'
        thumb.parent.mkdir()
        thumb.write_bytes(updates.png(10))
        self.assertTrue(self.show(retry=True)['retryable'])
        thumb.unlink()
        plan = self.preview(first)
        self.assertEqual(plan['repaired'], 1)
        result = self.start(plan)
        row, folder = self.saved(result)
        self.assertEqual(row['resources'][0]['source'], 'preview_cache')
        self.assertEqual((folder/row['resources'][0]['path']).read_bytes(), updates.png(10))
        self.assertFalse(self.preview(result)['choices'])
