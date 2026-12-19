"""Synthetic tests for Linux path discovery and SQLCipher key scanning.

No workstation data, real WeChat database or network access is used.
"""
import hashlib
import hmac
import json
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from wx4 import key, paths
from wx4.common import PAGE_SZ, RESERVE_SZ, SALT_SZ


def page_one(enc_key: bytes, salt: bytes) -> bytes:
    page = bytearray(hashlib.sha512(b'synthetic' + salt).digest() * (PAGE_SZ // 64 + 1))
    page = bytearray(page[:PAGE_SZ])
    page[:SALT_SZ] = salt
    mac_salt = bytes(b ^ 0x3A for b in salt)
    mac_key = hashlib.pbkdf2_hmac('sha512', enc_key, mac_salt, 2, dklen=32)
    digest = hmac.new(mac_key, bytes(page[SALT_SZ:PAGE_SZ - RESERVE_SZ + SALT_SZ]), hashlib.sha512)
    digest.update(struct.pack('<I', 1))
    page[PAGE_SZ - 64:] = digest.digest()
    return bytes(page)


class LinuxPathTests(unittest.TestCase):
    def test_xdg_documents_and_account_discovery(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        home = root/'home'
        docs = home/'文档'
        account = docs/'xwechat_files'/'wxid_fixture_abcd'
        (account/'db_storage'/'session').mkdir(parents=True)
        (account/'db_storage'/'message').mkdir(parents=True)
        (home/'.config').mkdir(parents=True)
        (home/'.config'/'user-dirs.dirs').write_text('XDG_DOCUMENTS_DIR="$HOME/文档"\n', encoding='utf-8')
        with patch.object(paths, '_linux_home', return_value=home):
            self.assertEqual(paths.get_xwechat_root(), str((docs/'xwechat_files').resolve()))
            accounts = paths.list_account_dirs()
            self.assertEqual([a['dir_name'] for a in accounts], ['wxid_fixture_abcd'])
            self.assertEqual(accounts[0]['wxid'], 'wxid_fixture')
            selected = paths.selected_account_dirs(account/'db_storage')
            self.assertEqual(selected[0]['db_storage'], str((account/'db_storage').resolve()))


class LinuxKeyScanTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.storage = self.root/'db_storage'
        (self.storage/'session').mkdir(parents=True)
        self.enc_key = bytes(range(32))
        self.salt = bytes(range(16))
        (self.storage/'session'/'session.db').write_bytes(page_one(self.enc_key, self.salt))
        self.extractor = key.KeyExtractor(str(self.storage))
        self.extractor.collect()
        self.salt_hex = self.salt.hex()

    def scan(self, data):
        stats = {'pid': 0, 'needle': 0, 'refs': 0, 'nodes': 0, 'config_objs': 0,
                 'blobs': 0, 'candidates': 0, 'hit': 0}
        self.extractor._linux_scan_buffer(data, stats)
        return stats

    def test_xor_literal_found_at_any_mask_alignment(self):
        literal = f"x'{self.enc_key.hex()}{self.salt_hex}'".encode()
        for align in (0, 7, 31):
            enc = bytes(b ^ key.CONFIG_XOR_MASK[(align + i) % 32] for i, b in enumerate(literal))
            extractor = key.KeyExtractor(str(self.storage))
            extractor.collect()
            stats = {'pid': 0, 'needle': 0, 'refs': 0, 'nodes': 0, 'config_objs': 0,
                     'blobs': 0, 'candidates': 0, 'hit': 0}
            extractor._linux_scan_buffer(b'\x00' * 17 + enc + b'\xff' * 9, stats)
            self.assertIn(self.salt_hex, extractor.keys, align)
            self.assertEqual(stats['hit'], 1)

    def test_plain_literal_and_wrong_key_rejected(self):
        literal = f"x'{self.enc_key.hex()}{self.salt_hex}'".encode()
        stats = self.scan(b'---' + literal + b'---')
        self.assertIn(self.salt_hex, self.extractor.keys)
        self.assertEqual(stats['candidates'], 1)
        # A 64-hex candidate that does not match the page-1 HMAC is ignored.
        bad = key.KeyExtractor(str(self.storage))
        bad.collect()
        bad._linux_scan_buffer(b"x'" + b'11' * 32 + b"'", stats)
        self.assertEqual(bad.keys, {})


if __name__ == '__main__':
    unittest.main()
