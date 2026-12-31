"""Offline download progress fixtures. No cards, remote traffic or model files."""
import hashlib
import io
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from core import plugins, plugin_access


class Response(io.BytesIO):
    def __init__(self, data, start, size):
        super().__init__(data)
        self.status = 206 if start else 200
        self.getheader = {'Content-Length': str(size - start),
                          'Content-Range': f'bytes {start}-{size-1}/{size}'}.get


class TransferTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.manager = plugins.Plugins(SimpleNamespace(root=self.root, lock=threading.RLock(), _closed=False))
        self.addCleanup(self.manager.close)
        self.key = 'plus-dawn'
        self.data = bytes(range(200))
        self.spec = dict(id=self.key, paid=True, version='1.0.0', files={}, size=len(self.data),
                         sha256=hashlib.sha256(self.data).hexdigest())
        self.part = self.manager.access.path/'partial'/(self.spec['sha256']+'.part')
        self.part.parent.mkdir(parents=True)
        self.part.write_bytes(self.data[:100])
        self.manager.access._server_clock = (10, 0, 0)
        self.manager._apply_plus(1, '', {self.key:self.spec}, plugin_access.Offer(1, 10**11, frozenset([self.key])))

    def row(self):
        return next(item for item in self.manager.snapshot() if item['id'] == self.key)

    def test_byte_rate_ignores_resume_and_retry_offsets(self):
        with patch.object(plugins.time, 'monotonic', side_effect=[2, 2.1, 3, 3.1, 4.1, 4.2, 12]):
            first = plugins._sample_download(None, 100, 200)
            self.assertEqual(first['rate'], 0)
            self.assertIsNone(plugins._sample_download(first, 110, 200))
            second = plugins._sample_download(first, 120, 200)
            self.assertEqual(second['rate'], 20)
            retry = plugins._sample_download(second, 120, 200, True)
            self.assertTrue(retry['retry'])
            self.assertEqual(retry['rate'], 0)
            resumed = plugins._sample_download(retry, 130, 200)
            self.assertEqual(resumed['rate'], 10)
            self.assertEqual(plugins._sample_download(resumed, 0, 200)['rate'], 0)
            self.assertEqual(plugins._sample_download(resumed, 140, 200)['rate'], 0)

    def test_snapshot_drops_stale_rate_and_hides_timer(self):
        row = self.manager.states[self.key]
        row.update(phase='downloading', _transfer=dict(at=2, received=40, total=200, rate=24, retry=False))
        with patch.object(plugins.time, 'monotonic', return_value=8):
            view = self.row()
        self.assertNotIn('_transfer', view)
        self.assertEqual(view['transfer'], dict(received=40, total=200, rate=0, retry=False, stalled=True))
        self.assertEqual(row['_transfer']['rate'], 24)
        row['phase'] = 'cancelling'
        self.assertNotIn('transfer', self.row())

    def test_interrupted_range_retries_then_preserves_partial_until_cache_clear(self):
        mgr = self.manager
        self.assertEqual(self.row()['resumeBytes'], 100)
        snapshots = []
        def fetch(action, packet, start):
            snapshots.append((start, self.row()))
            return Response(self.data[start:start+12], start, len(self.data))
        with patch.object(plugin_access, 'request', side_effect=fetch), \
                patch.object(mgr, '_refresh_plus', return_value=True), \
                patch.object(mgr.access._stop, 'wait', return_value=False):
            mgr.root.mkdir()
            mgr._run(self.key, threading.Event(), None, False, self.spec)
        self.assertEqual([start for start, _ in snapshots], [100, 112, 124])
        for i, (start, row) in enumerate(snapshots):
            self.assertEqual(row['transfer'], dict(received=start, total=200, rate=0, retry=bool(i)))
            self.assertAlmostEqual(row['progress'], start*80/200)
        self.assertEqual(self.row()['phase'], 'error')
        self.assertEqual(self.row()['resumeBytes'], 136)
        self.assertNotIn('transfer', self.row())
        self.assertEqual(mgr.download_cache(clear=True), 136)
        self.assertFalse(self.row().get('resumeBytes'))
        self.assertFalse(self.part.exists())

    def test_server_ignoring_range_resets_progress_before_writing(self):
        output = self.root/'download.zip'
        observed = []
        with patch.object(plugin_access, 'request', return_value=Response(self.data, 0, len(self.data))):
            self.manager.access.download(self.spec, output, lambda *_:None, lambda n,*_:observed.append(n))
        self.assertEqual(observed, [100, 0, 200])
        self.assertEqual(output.read_bytes(), self.data)
        self.assertFalse(self.part.exists())
