"""Read the WeChat domain of an unencrypted Finder backup in place.

Finder stores the files under content-independent IDs. Keep the original
databases read-only and adapt each Chat_* table to Moect's message projection.
"""
import hashlib
import plistlib
import re
import sqlite3
from contextlib import closing
from functools import lru_cache
from pathlib import Path
from xml.parsers.expat import ExpatError

from .paths import sqlite_stamp
from wx4.reader import Wx4Data, _timestamp, packed_fields, sqlite_text, to_text

DOMAIN = 'AppDomain-com.tencent.xin'
ACCOUNT_DB = re.compile(r'Documents/([0-9a-f]{32})/DB/(?:MM|message_[0-9]+)\.sqlite', re.I)
CHAT = re.compile(r'Chat_([0-9a-f]{32})', re.I)


def _connect(path):
    con = sqlite3.connect(path.as_uri() + '?mode=ro&immutable=1', uri=True)
    con.row_factory = sqlite3.Row
    con.text_factory = sqlite_text
    con.execute('PRAGMA trusted_schema=OFF')
    return con


def _files(root, prefix):
    manifest = root/'Manifest.db'
    if not manifest.is_file() or manifest.is_symlink():
        raise ValueError('请选中单份 iPhone 备份的文件夹，里面应有 Manifest.db。')
    return _catalog(manifest, prefix, sqlite_stamp(manifest))


@lru_cache(maxsize=4)
def _catalog(manifest, prefix, stamp):
    # Reuse only database names. A replaced Finder backup gets a new cache key.
    try:
        with closing(_connect(manifest)) as catalog:
            rows = catalog.execute(
                "SELECT relativePath FROM Files WHERE domain=? AND flags=1 AND relativePath GLOB ? "
                "AND (relativePath LIKE '%.sqlite' OR relativePath LIKE '%/session.db')",
                (DOMAIN, prefix + '/*'))
            return tuple(sorted(row[0] for row in rows if isinstance(row[0], str)))
    except sqlite3.Error as error:
        raise ValueError('无法读取 iPhone 备份目录，请确认备份已完成且未加密。') from error


def finder_stamps(library):
    base = Path(library['root'])
    account = library['finder_account']
    if not isinstance(account, str) or len(account) != 32 or any(c not in '0123456789abcdefABCDEF' for c in account):
        raise ValueError('iPhone 备份账号无效。')
    files = _files(base, 'Documents/' + account)
    paths = [base/'Manifest.db']
    has_chat_db = False
    for name in files:
        path = _file(base, name)
        if ACCOUNT_DB.fullmatch(name):
            if not path or not path.stat().st_size:
                raise ValueError('iPhone 备份缺少消息库。')
            has_chat_db = True
        if path:
            paths.append(path)
    if not has_chat_db:
        raise ValueError('iPhone 备份缺少消息库。')
    return sorted((str(path), sqlite_stamp(path)) for path in paths)


def finder_accounts(root):
    info = root/'Manifest.plist'
    if info.is_file() and not info.is_symlink():
        try:
            with info.open('rb') as stream:
                metadata = plistlib.load(stream)
            if not isinstance(metadata, dict):
                raise ValueError
        except (ValueError, plistlib.InvalidFileException, ExpatError) as error:
            raise ValueError('iPhone 备份清单损坏，请检查备份是否完整。') from error
        if metadata.get('IsEncrypted'):
            raise ValueError('这是一份加密的 iPhone 备份。当前支持未加密的 Finder 备份或已解密的 4.x 备份。')
    return sorted({match[1] for name in _files(root, 'Documents')
                   if (match := ACCOUNT_DB.fullmatch(name))})


def _file(root, relative):
    # Use Apple's file ID scheme. Never open a path supplied by the manifest.
    digest = hashlib.sha1(f'{DOMAIN}-{relative}'.encode()).hexdigest()
    path = root/digest[:2]/digest
    if not path.is_file():
        path = root/digest
    if path.is_file() and not path.is_symlink() and not path.parent.is_symlink():
        return path
    return None


def _contact_names(value):
    if not isinstance(value, bytes):
        return {}
    names = {1: 'nick_name', 2: 'alias', 3: 'remark'}
    return {names[n]: data.decode('utf8', 'replace') for n, data in packed_fields(value)
            if n in names and len(data) <= 1024}


class FinderData(Wx4Data):
    def __init__(self, root, account, identity_from=None, only_session=None):
        if not re.fullmatch(r'[0-9a-fA-F]{32}', account):
            raise ValueError('iPhone 备份账号无效。')
        self.base = Path(root).resolve()
        self.prefix = 'Documents/' + account
        self.account = account
        self.files = _files(self.base, self.prefix)
        if getattr(identity_from, 'account', None) != account:
            identity_from = None
        self.target = 'Chat_' + self.msg_table_for(only_session)[4:] if only_session else None
        super().__init__(str(self.base), 'iphone:' + account, account_dir=str(self.base),
                         identity_from=identity_from)

    def _scan_dbs(self, shard_errors=None, excluded_shards=(), listed=()):
        # Finder uses its own manifest and account scope, independent of the desktop shard list.
        for relative in self.files:
            if not ACCOUNT_DB.fullmatch(relative):
                continue
            path = _file(self.base, relative)
            if not path:
                raise ValueError('iPhone 备份不完整，缺少聊天数据库。')
            con = _connect(path)
            self._conns[relative] = con
            self.msg_dbs.append(con)
            views = set()
            # A single preview or batch worker never needs the other chats' views.
            query = "SELECT name FROM sqlite_master WHERE type='table'"
            tables = (con.execute(query + ' AND name=? COLLATE NOCASE', (self.target,))
                      if self.target else con.execute(query))
            for row in tables:
                match = CHAT.fullmatch(row[0])
                if not match:
                    continue
                table = match[0]
                cols = {r[1].lower() for r in con.execute(f'PRAGMA table_info("{table}")')}
                if not {'meslocalid', 'des', 'createtime', 'type', 'message'} <= cols:
                    raise ValueError('这份 iPhone 备份的聊天表结构暂不支持。')
                server = 'MesSvrID' if 'messvrid' in cols else 'NULL'
                view = 'Msg_' + match[1].lower()
                con.execute(f'''CREATE TEMP VIEW "{view}" AS SELECT
                    MesLocalID AS rowid, MesLocalID AS local_id, {server} AS server_id,
                    Type AS local_type, CreateTime AS create_time, Des AS real_sender_id,
                    Message AS message_content FROM main."{table}"''')
                views.add(view)
            self._tables[id(con)] = views

    def _load_contacts(self):
        for relative in self.files:
            if not relative.lower().endswith(('contact.sqlite', '/mm.sqlite', '/session.db')):
                continue
            path = _file(self.base, relative)
            if not path:
                continue
            with closing(_connect(path)) as con:
                tables = {row[0] for row in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                for table, column in (('Friend', 'userName'), ('OpenIMContact', 'userName'),
                                      ('SessionAbstract', 'UsrName'), ('SessionTable', 'sessionId')):
                    if table not in tables:
                        continue
                    cols = {r[1].lower() for r in con.execute(f'PRAGMA table_info("{table}")')}
                    if column.lower() not in cols:
                        continue
                    remark = 'dbContactRemark' if 'dbcontactremark' in cols else 'NULL'
                    for uid, blob in con.execute(f'SELECT {column}, {remark} FROM "{table}"'):
                        if isinstance(uid, str) and 0 < len(uid) <= 256:
                            self.contacts.setdefault(uid, {'username': uid}).update(_contact_names(blob))
        self.me = {'nick_name': 'iPhone · ' + self.account[:8]}

    def sessions(self):
        usernames = {self.msg_table_for(uid): uid for uid in self.contacts}
        rows = {}
        for con in self.msg_dbs:
            for table in self.tables_of(con):
                select = f'SELECT create_time, local_type, message_content FROM "{table}" '
                order = 'ORDER BY create_time DESC, local_id DESC LIMIT 1'
                row = con.execute(select + order).fetchone()
                if not row:
                    continue
                # SQLite sorts damaged text/blob timestamps above every numeric one.
                if isinstance(row[0], (str, bytes)):
                    row = con.execute(select + "WHERE typeof(create_time) IN ('integer','real') " + order).fetchone() or row
                uid = usernames.get(table, 'local-msg:' + table[4:])
                timestamp = _timestamp(row[0])
                if uid in rows and rows[uid]['last_time'] >= timestamp:
                    continue
                display = self.session_display(uid) if table in usernames else '会话 ' + table[4:12]
                rows[uid] = dict(username=uid, display=display, avatar_url='', unread=0,
                                 summary=to_text(row[2])[:120] if row[1] == 1 else '',
                                 last_time=timestamp, sort_time=timestamp, last_type=row[1],
                                 last_sender='', is_group=uid.endswith('@chatroom'))
        return sorted(rows.values(), key=lambda row: row['sort_time'], reverse=True)

    def _name2id(self, con):
        return {}

    def message_fields(self, row, names, session, shard, *, for_export=True, for_stats=False):
        direction = row['real_sender_id']
        sender = self.wxid if direction == 0 else session
        if direction != 0 and session.endswith('@chatroom'):
            prefix = to_text(row['message_content'])[:256].split('\n', 1)[0].rstrip('\r')
            sender = prefix[:-1] if re.fullmatch(r'[\w.@-]+:', prefix) else ''
        msg = super().message_fields(row, {direction: sender}, session, shard,
                                     for_export=for_export, for_stats=for_stats)
        if for_stats:
            # Des identifies incoming group media even when there is no member prefix.
            msg['is_sender'] = (direction == 0) if direction in (0, 1) else None
        return msg

    def media(self, msg):
        if msg.get('_forward_item') or type(msg.get('local_id')) is not int:
            return []
        variants = {'image': ('Img', ('.pic_hd', '.pic', '.pic_thum')),
                    'video': ('Video', ('_raw.mp4', '.mp4')),
                    'voice': ('Audio', ('.aud',))}
        kind = msg.get('kind')
        if kind == 'file':
            suffix = Path(msg.get('extra', {}).get('filename') or '').suffix
            if not re.fullmatch(r'\.[a-zA-Z0-9]{1,16}', suffix):
                suffix = ''
            directory, extensions = 'OpenData', dict.fromkeys((suffix, suffix.lower(), ''))
        elif kind in variants:
            directory, extensions = variants[kind]
        else:
            return []
        session = self.msg_table_for(msg['session'])[4:]
        prefix = f"{self.prefix}/{directory}/{session}/{msg['local_id']}"
        return [(path, suffix if kind == 'file' else ext) for ext in extensions
                if (path := _file(self.base, prefix + ext))]

    def voice_files(self, msg):
        for path, _ in self.media(msg):
            if path.stat().st_size <= 64 * 1024 * 1024:
                yield path.read_bytes()
