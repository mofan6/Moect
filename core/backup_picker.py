"""Bind the import request to a single folder selected in the native dialog."""
import re
from pathlib import Path
from uuid import uuid4


class BackupPicker:
    def __init__(self):
        self.choice = None

    def inspect(self, folder):
        self.choice = None
        root = Path(folder).resolve(strict=True)
        # Do not search recursively across accounts. Prefer the plaintext copy.
        for db in (root, root/'decrypted', root/'db_storage'):
            session = db/'session'/'session.db'
            if not session.is_file() or not (db/'message').is_dir():
                continue
            if not session.resolve().is_relative_to(root) or not (db/'message').resolve().is_relative_to(root):
                continue
            with session.open('rb') as stream:
                if stream.read(16) != b'SQLite format 3\x00':
                    continue
            token = uuid4().hex
            self.choice = token, db, root
            name = root.name if db != root else db.parent.name
            uid = name if re.fullmatch(r'wxid_[a-zA-Z0-9_]{1,187}', name) else ''
            return {'backups': [{'id': token, 'name': root.name, 'wxid': uid}]}
        raise ValueError('未找到可读取的 4.x 备份。请选择包含已解密 session 和 message 目录的文件夹。')

    def load(self, service, payload):
        choice = self.choice
        if not choice or choice[0] != payload.get('id'):
            raise ValueError('备份选择已过期，请重新选择文件夹。')
        uid = payload.get('wxid', '')
        if not isinstance(uid, str) or not re.fullmatch(r'[\w.@-]{0,192}', uid.strip()):
            raise ValueError('请填写本人的账号 UID，或留空。')
        result = service.import_archive(str(choice[1]), media_dir=str(choice[2]), wxid=uid.strip())
        self.choice = None
        return result
