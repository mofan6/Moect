"""Reproduce portable installs reusing the same per-user storage selection."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import storage
from core.service import Service


class CacheLocationTests(unittest.TestCase):
    def setUp(self):
        self.work = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.profile = self.work/'profile'
        self.profile.mkdir()
        self.cache = self.work/'custom'/'MoectData'
        self.marker = self.cache/'.moect-storage.json'
        self.config = self.profile/'config.json'
        self.config.write_text(json.dumps({'storage_id':'test-owner', 'storage_dir':str(self.cache),
                                           'library':{'root':str(self.cache/'archives'/'old')}}), 'utf-8')

    def start(self):
        service = Service(Path(__file__).resolve().parents[1]/'ui', self.profile)
        self.addCleanup(service.shutdown)
        return service

    def restore_marker(self):
        self.cache.mkdir(parents=True, exist_ok=True)
        self.marker.write_text('{"owner":"test-owner"}', encoding='utf-8-sig')

    def test_missing_recreated_and_unowned_keep_existing_data(self):
        service = self.start()
        self.assertIn('找不到原缓存目录', service.storage_warning)
        info = service.get_storage_info()
        self.assertEqual(info['unavailable_path'], str(self.cache))
        self.assertFalse(info['roots'])
        self.assertFalse(self.cache.exists())
        self.cache.mkdir(parents=True)
        old = self.cache/'keep.txt'
        old.write_bytes(b'untouched')
        self.assertIn('标记已丢失', service.get_storage_info()['warning'])
        self.assertFalse(self.marker.exists())
        self.marker.write_text('{', encoding='utf-8')
        self.assertIn('标记已损坏', service.get_storage_info()['warning'])
        self.marker.write_text('{"owner":"someone-else"}', encoding='utf-8')
        self.assertIn('不匹配', service.get_storage_info()['warning'])
        with self.assertRaisesRegex(ValueError, '不匹配'):
            service.storage_job('storage_cleanup')
        self.assertTrue(service.library)
        self.assertEqual(old.read_bytes(), b'untouched')
        self.assertEqual(json.loads(self.marker.read_bytes())['owner'], 'someone-else')

    def test_reset_removes_override_and_survives_restart(self):
        self.cache.mkdir(parents=True)
        old = self.cache/'archive.db'
        old.write_bytes(b'test backup')
        service = self.start()
        self.assertTrue(service.storage_warning)
        with patch.object(service, 'save', side_effect=OSError('busy')), self.assertRaises(OSError):
            service.reset_storage()
        self.assertEqual(service.config['storage_dir'], str(self.cache))
        self.assertTrue(service.library)
        with patch.object(service, '_schedule_storage_check'):
            state = service.call('storage_reset', {})
        self.assertFalse(state['storage_warning'])
        self.assertIsNone(state['library'])
        self.assertNotIn('storage_dir', json.loads(self.config.read_bytes()))
        service.shutdown()
        reopened = self.start()
        self.assertEqual(reopened.storage_root, self.profile)
        self.assertFalse(reopened.storage_warning)
        self.assertEqual(old.read_bytes(), b'test backup')
        self.assertFalse(self.marker.exists())

    def test_changed_disk_does_not_expose_managed_snapshot_or_block_external_backup(self):
        import mcp_server
        from mcp.server.fastmcp.exceptions import ToolError
        from tests.test_core import SESSION, fixture
        self.restore_marker()
        snapshot = fixture(self.cache/'archives'/'old', count=12)
        service = self.start()
        service.library = service.config['library'] = snapshot
        service.save()
        self.marker.write_text('{"owner":"another"}', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, '不匹配'):
            with service.read_archive():
                self.fail('unexpected read')
        with self.assertRaisesRegex(ToolError, '缓存位置'):
            mcp_server.snapshot(service.config_path)
        external = fixture(self.work/'backup', count=8)
        with service.read_archive(external) as archive:
            self.assertEqual(archive.message_count(SESSION, {}), 8)
        self.restore_marker()
        with service.read_archive() as archive:
            self.assertEqual(archive.message_count(SESSION, {}), 12)
        with mcp_server.open_snapshot(service.config_path) as (_, archive):
            self.assertEqual(archive.message_count(SESSION, {}), 12)

    def test_recheck_waits_for_readers_and_preserves_library(self):
        service = self.start()
        original = service.library
        self.restore_marker()
        with service.cache_access():
            self.assertTrue(service.get_storage_info()['warning'])
            self.assertEqual(service.storage_root, self.profile)
        self.assertFalse(service.get_storage_info()['warning'])
        self.assertEqual(service.storage_root, self.cache)
        self.assertIs(service.library, original)
        self.assertEqual(service._storage_epoch, 1)
        service.get_storage_info()
        self.assertEqual(service._storage_epoch, 1)

    def test_permission_error_and_unsafe_links_are_not_treated_as_missing(self):
        self.restore_marker()
        service = self.start()
        with patch.object(Path, 'read_text', side_effect=PermissionError('private filename')):
            _, warning = storage.configured_location(service)
        self.assertIn('权限', warning)
        self.assertNotIn('private filename', warning)
        with patch.object(storage, 'is_link', return_value=True):
            _, warning = storage.configured_location(service)
            self.assertIn('外部链接', warning)
        with patch.object(storage, 'is_link_stat', return_value=True):
            _, warning = storage.configured_location(service)
            self.assertIn('标记异常', warning)
        self.assertTrue(self.marker.is_file())

    def test_recheck_never_uses_a_relative_cache_override(self):
        service = self.start()
        service.config['storage_dir'] = 'relative'
        self.assertIn('路径无效',service.get_storage_info()['warning'])
        self.assertEqual(service.storage_root, self.profile)

    def test_connection_rechecks_without_visiting_settings(self):
        service = self.start()
        service.accounts['test'] = {'dir_name':'local'}
        with patch.object(service, '_submit_jobs') as submit:
            with self.assertRaisesRegex(ValueError,'找不到原缓存目录'):
                service.connect('test')
            submit.assert_not_called()
            self.assertEqual(service.config['tasks'], [])
            self.restore_marker()
            result = service.connect('test')
            submit.assert_called_once()
            self.assertTrue(result['job'])
        self.assertEqual(service.storage_root, self.cache)
        self.assertFalse(service.storage_warning)

    def test_location_removed_after_launch_blocks_new_connection(self):
        self.restore_marker()
        service = self.start()
        self.assertFalse(service.storage_warning)
        service.accounts['test'] = {'dir_name':'local'}
        self.marker.unlink()
        with patch.object(service, '_submit_jobs') as submit, self.assertRaisesRegex(ValueError,'标记已丢失'):
            service.connect('test')
        submit.assert_not_called()
        self.assertFalse(self.marker.exists())
        self.assertTrue(service.library)
