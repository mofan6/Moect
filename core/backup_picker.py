"""Bind the import request to a single folder selected in the native dialog."""
import re
from pathlib import Path
from uuid import uuid4

from .data import desktop_backup_root


class BackupPicker:
    def __init__(self):
        self.choice = None

    def inspect(self, folder):
        self.choice = None
        root = Path(folder).resolve(strict=True)
        db = desktop_backup_root(root)
        token = uuid4().hex
        self.choice = token, db, root
        name = root.name if db != root else db.parent.name
        uid = name if re.fullmatch(r'wxid_[a-zA-Z0-9_]{1,187}', name) else ''
        return {'backups': [{'id': token, 'name': root.name, 'wxid': uid}]}

    def load(self, service, payload):
        choice = self.choice
        if not choice or choice[0] != payload.get('id'):
            raise ValueError('备份选择已过期，请重新选择文件夹。')
        uid = payload.get('wxid', '')
        if not isinstance(uid, str) or not re.fullmatch(r'[\w.@-]{0,192}', uid.strip()):
            raise ValueError('请填写本人的账号 UID，或留空。')
        result = service.import_archive(str(choice[1]), media_dir=str(choice[2]), wxid=uid.strip(),
                                        confirm_partial=payload.get('confirm_partial', ''))
        if 'partial' not in result:
            self.choice = None
        return result
