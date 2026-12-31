"""Local account collections and contact observations, adapted from wuuud
conversation_collections and contact_insights. Never write into a chat backup.
"""
from contextlib import closing, contextmanager
import sqlite3
import time
import uuid

_SCHEMA = """
CREATE TABLE IF NOT EXISTS collections (
    id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE, revision INTEGER NOT NULL,
    created_at REAL NOT NULL, updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS collection_members (
    collection_id TEXT NOT NULL REFERENCES collections(id) ON DELETE CASCADE,
    username TEXT NOT NULL, added_at REAL NOT NULL,
    PRIMARY KEY(collection_id, username)
);
CREATE TABLE IF NOT EXISTS contacts (uid TEXT PRIMARY KEY, nick TEXT, remark TEXT);
CREATE TABLE IF NOT EXISTS changes (
    uid TEXT, observed INTEGER, event TEXT, previous TEXT, current TEXT
);
"""

@contextmanager
def _connect(service, scope):
    folder = service.root / 'organizer' / scope
    folder.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(folder / 'groups.db')) as db:
        db.execute('PRAGMA foreign_keys=ON')
        db.executescript(_SCHEMA)
        with db:
            db.execute('BEGIN IMMEDIATE')
            yield db


def collections(service, payload):
    with service.lock:
        scope = service._check_session_scope(payload.get('scope') or '')
        snapshot = service._session_snapshot
        if not scope or not snapshot:
            raise ValueError('请先加载会话列表。')
        hidden = set(service.config['hidden_sessions'].get(scope, ()))
        visible = snapshot.names.keys() - hidden
        action = payload.get('op', 'list')
        key = payload.get('id')
        with _connect(service, scope) as db:
            if action != 'list':
                ids = payload.get('sessions', [])
                if not isinstance(ids, list) or not all(isinstance(v, str) and v in visible for v in ids):
                    raise ValueError('所选会话不可用，请刷新后重试。')
                name = str(payload.get('name') or '').strip()
                if action in ('create','rename'):
                    if not 0 < len(name) <= 40:
                        raise ValueError('分组名称应为 1 至 40 个字符。')
                    if db.execute('SELECT 1 FROM collections WHERE name=? AND id<>?', (name, key or '')).fetchone():
                        raise ValueError('已有同名分组。')
                now = time.time()
                if action == 'create':
                    key = uuid.uuid4().hex
                    db.execute('INSERT INTO collections VALUES(?,?,?,?,?)', (key,name,1,now,now))
                elif not db.execute('UPDATE collections SET revision=revision+1,updated_at=? WHERE id=? AND revision=?',
                                    (now,key,payload.get('revision'))).rowcount:
                    raise ValueError('分组已经变化，请重新打开。')
                if action in ('create','add'):
                    if not ids:
                        raise ValueError('请先勾选要加入的会话。')
                    db.executemany('INSERT OR IGNORE INTO collection_members VALUES(?,?,?)',
                                   ((key,uid,now) for uid in ids))
                elif action == 'remove':
                    db.executemany('DELETE FROM collection_members WHERE collection_id=? AND username=?',
                                   ((key,uid) for uid in ids))
                elif action == 'rename':
                    db.execute('UPDATE collections SET name=? WHERE id=?', (name,key))
                elif action == 'delete':
                    db.execute('DELETE FROM collections WHERE id=?', (key,))
                else:
                    raise ValueError('无效的分组操作。')
            return read_groups(db, visible)


def read_groups(db, visible):
    groups = {k:dict(id=k,name=n,revision=r,sessions=[]) for k,n,r in db.execute(
        'SELECT id,name,revision FROM collections ORDER BY updated_at DESC')}
    for k,uid in db.execute('SELECT collection_id,username FROM collection_members ORDER BY added_at'):
        if uid in visible:
            groups[k]['sessions'].append(uid)
    return list(groups.values())


def read_changes(db, include):
    return [dict(stamp=ts,event=event,previous=prev,current=curr)
            for uid,ts,event,prev,curr in db.execute('SELECT * FROM changes ORDER BY rowid DESC')
            if include(uid)]


def observe(service, scope, library, archive, *, required=False):
    """Take a baseline only after opt-in. An incomplete contact read is never a removal."""
    if not required and scope not in service.config.get('contact_tracking', ()):
        return
    data = getattr(archive, 'data', None)
    if not data or library.get('excluded_shards') or library.get('finder_account'):
        if required:
            raise ValueError('请先打开带完整通讯录的电脑聊天快照。')
        return
    try:
        con = data._contact_con()
        if not con or 'contact' not in data.tables_of(con):
            raise sqlite3.DatabaseError('contact')
        fresh = {uid:(str(c.get('nick_name') or ''),str(c.get('remark') or ''))
                 for uid,c in data.contacts.items()
                 if c.get('_table')=='contact' and uid==c.get('username') and uid!=data.wxid}
        # The reader intentionally tolerates partial cursors. Never count missing rows as changes.
        total = con.execute('SELECT count(*) FROM contact NOT INDEXED').fetchone()[0]
        own = int(data.contacts.get(data.wxid,{}).get('_table')=='contact')
        if not fresh or total != len(fresh)+own:
            raise sqlite3.DatabaseError('contact')
        with _connect(service, scope) as db:
            old = {uid:(nick,remark) for uid,nick,remark in db.execute('SELECT * FROM contacts')}
            if fresh == old:
                return
            if old:
                now = int(time.time())
                events = []
                for uid in sorted(old.keys() | fresh.keys()):
                    before, after = old.get(uid), fresh.get(uid)
                    if before == after:
                        continue
                    def label(value):
                        if value is None:
                            return ''
                        nick,remark = value
                        return (remark+' · '+nick if remark and nick else remark or nick or uid)
                    event = '新出现' if not before else '本次未见' if not after else '名称变化'
                    events.append((uid,now,event,label(before),label(after)))
                db.executemany('INSERT INTO changes VALUES(?,?,?,?,?)', events)
                db.execute('DELETE FROM changes WHERE rowid NOT IN (SELECT rowid FROM changes ORDER BY rowid DESC LIMIT 5000)')
            db.execute('DELETE FROM contacts')
            db.executemany('INSERT INTO contacts VALUES(?,?,?)', ((u,*v) for u,v in fresh.items()))
    except (sqlite3.Error,OSError):
        if required:
            raise ValueError('通讯录暂时无法读取或保存。') from None


def contact_changes(service, payload):
    with service.lock:
        scope = service._check_session_scope(payload.get('scope') or '')
        if not scope or not service.library:
            raise ValueError('请先连接数据。')
        tracked = set(service.config.get('contact_tracking', ()))
        enabled = payload.get('enabled', scope in tracked)
        if type(enabled) is not bool:
            raise ValueError('无效的记录选项。')
        if enabled:
            tracked.add(scope)
        else:
            tracked.discard(scope)
        if not enabled and 'enabled' not in payload:
            return dict(enabled=False, rows=[])
        if enabled and 'enabled' in payload:
            with closing(service.archive()) as archive:
                observe(service,scope,service.library,archive,required=True)
        hidden = set(service.config['hidden_sessions'].get(scope, ()))
        with _connect(service, scope) as db:
            if not enabled:
                db.execute('DELETE FROM contacts')
                db.execute('DELETE FROM changes')
            baseline = db.execute('SELECT count(*) FROM contacts').fetchone()[0]
            rows = read_changes(db, lambda uid: uid not in hidden)
        if 'enabled' in payload:
            service._save_changes(contact_tracking=sorted(tracked))
        return dict(enabled=enabled,baseline=baseline,rows=rows)
