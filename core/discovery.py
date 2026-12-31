"""Cross-chat search and media browsing over the current, visible Moect snapshot."""
from contextlib import closing
from hashlib import sha256
import heapq
import json
from pathlib import Path

from . import mcp_history, storage
from .data import _TIME_ORDER
from .demo import DemoArchive
from wx4.message_schema import message_table
from wx4.reader import normalize_local_type

PAGE = 30
MEDIA = frozenset(('image', 'video', 'file', 'voice', 'emoji', 'link'))
STALE = '快照或筛选范围已变化，请重新搜索。'


def _senders(data, sid):
    # A typical group only needs an ID scan. Decode bodies for missing mappings
    # and Finder backups where the member is embedded in the message itself.
    for shard, db in enumerate(data.msg_dbs):
        table = message_table(data.tables_of(db), data.msg_table_for(sid))
        if not table:
            continue
        rows = data.message_rows(db, table)
        mapping = data._name2id(db)
        unresolved = False
        if mapping:
            for (key,) in db.execute(f'SELECT DISTINCT real_sender_id FROM {rows} '
                                     'WHERE local_type IS NOT 10000 AND local_type IS NOT 10002'):
                if uid := mapping.get(key):
                    yield uid
                else:
                    unresolved = True
            if not unresolved:
                continue
        for raw in db.execute(f'SELECT * FROM {rows}'):
            if mapping.get(raw['real_sender_id']):
                continue
            msg = data.message_fields(raw, mapping, sid, shard, for_stats=True)
            if msg['kind'] != 'system':
                yield msg['sender_wxid']


def _members(service, payload):
    """Use the sender resolution shared by previews and export, including past members."""
    sid = payload.get('session')
    if not isinstance(sid, str) or not sid.endswith('@chatroom'):
        raise ValueError('请选择一个群聊。')
    with service._read_session(sid, payload.get('scope')) as (archive, _):
        data = getattr(archive, 'data', None)
        if data:
            ids = set(data.room_members.get(sid, ())).union(_senders(data, sid))
            names = {uid: data.name_of(uid) for uid in ids if uid and uid != sid}
        else:
            names = {m['sender_wxid']: m['sender'] for m in archive.messages(sid)}
        me = data.wxid if data else 'demo_me'
    return [{'id': uid, 'name': '我' if uid == me else names[uid]}
            for uid in sorted(names, key=lambda uid: (uid != me, names[uid], uid))]


def _signature(*parts):
    return sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()[:32]


def _rows(archive, sid, dates, seek, media, term, tick):
    if isinstance(archive, DemoArchive):
        for row in archive.messages(sid, dates, descending=True, before=list(seek) if seek else None):
            tick()
            yield tuple(row['_cursor']), row
        return
    with closing(archive._raw(sid, descending=True, before=seek, **dates)) as source:
        for key, raw, names in source:
            tick()
            # Plain text may be skipped cheaply. Unknown types can contain appmsg
            # attachments, so leave their classification to the reader.
            if normalize_local_type(raw['local_type']) == 1 and (media or
                    (term and not raw['compress_content'] and isinstance(raw['message_content'], str)
                     and term not in raw['message_content'].casefold())):
                yield key, None
                continue
            # Stats rows have the reader's complete type/text but skip avatar and attachment I/O.
            row = archive.data.message_fields(raw, names, sid, key[1], for_stats=True)
            uid = row['sender_wxid']
            row['sender'] = archive.data.name_of(uid) if uid else ('系统' if row['kind'] == 'system' else '未知发送者')
            yield key, row


def _hit(row, session, scope, pos=0):
    hit = mcp_history.excerpt(row, session, '', pos)
    del hit['direction'], hit['message_id']
    hit['stamp'] = row['create_time']
    hit['id'] = f"{row['shard']}_{row['local_id']}_{row['server_id']}"
    if scope and row['kind'] in ('image', 'voice', 'emoji'):
        hit['media'] = {key: row[key] for key in ('session', 'shard', 'local_id', 'server_id', 'kind')}
        hit['media']['scope'] = scope
    return hit


def query_snapshot(service, archive, library, payload, scope, state, check, sessions, dates):
    mode = payload.get('mode', 'text')
    kind = payload.get('kind', 'all')
    if mode not in ('text', 'media', 'semantic', 'ask') or kind not in MEDIA | {'all', 'text', 'quote', 'system', 'chatrecord'}:
        raise ValueError('搜索类型无效。')
    query, sender, chat = (str(payload.get(k) or '').strip() for k in ('query', 'sender', 'chat'))
    if max(map(len, (query, sender, chat))) > 200:
        raise ValueError('请输入 200 个字以内的搜索条件。')
    media, ranked = mode == 'media', mode in ('semantic', 'ask')
    if not query and not media:
        raise ValueError('请输入要查找的内容。')
    folded, sender, chat = query.casefold(), sender.casefold(), chat.casefold()
    demo = isinstance(archive, DemoArchive)

    def stamps():
        if demo:
            return ()
        if library.get('finder_account'):
            return [storage.file_stamp(Path(archive.data.root)/'Manifest.db'),
                    *[storage.file_stamp(Path(db.execute('PRAGMA database_list').fetchone()[2]))
                      for db in archive.data.msg_dbs]]
        return storage.snapshot_stamp(library['root'], partial=True)

    source = stamps()
    sessions = sorted((s for s in sessions if chat in (s['display']+' '+s['username']).casefold()),
                      key=lambda s: (-s['sort_time'], s['username']))
    check()
    state.update(total=len(sessions), partial=bool(library.get('excluded_shards')))
    token = _signature(scope, state['revision'], source, mode, kind, folded, sender, chat, dates,
                       [s['username'] for s in sessions])
    cursor, before, ts = payload.get('cursor'), None, None
    if cursor is not None:
        if (ranked or not isinstance(cursor, list) or len(cursor) != 4 or cursor[0] != token or
                not all(isinstance(x, str) and x.isdecimal() and len(x) <= 19 and int(x) < (1<<63)
                        for x in cursor[1:])):
            raise ValueError(STALE)
        before = tuple(map(int, cursor[1:]))
        if demo:
            if before[0] >= len(sessions):
                raise ValueError(STALE)
            ts = next((m['create_time'] for m in archive.messages(sessions[before[0]]['username'])
                       if (m['shard'], m['local_id']) == before[1:]), None)
            if ts is None:
                raise ValueError(STALE)
        else:
            ts = mcp_history._boundary(archive.data, sessions, before)

    hits = []
    if ranked:
        from .discovery_knowledge import Retrieval
        retrieval = Retrieval(service, scope, query, payload, check, state)

    def tick():
        state['scanned'] += 1
        if state['scanned'] % 256 == 0:
            check()

    for index, session in enumerate(sessions):
        check()
        seek = None
        if before:
            pivot, shard, local_id = before
            if index != pivot:
                shard = (1 if demo else len(archive.data.msg_dbs)) if index < pivot else -1
            seek = ts, shard, local_id
        with closing(_rows(archive, session['username'], dates, seek, media, '' if ranked else folded, tick)) as rows:
            for (stamp, shard, lid), row in rows:
                order = (_TIME_ORDER[type(stamp)], stamp, index, shard, lid)
                if not ranked and len(hits) > PAGE and order <= hits[0][0]:
                    break
                if not row or (media and row['kind'] not in MEDIA) or (kind != 'all' and row['kind'] != kind):
                    continue
                if sender and sender not in (row['sender']+' '+row['sender_wxid']).casefold():
                    continue
                if ranked:
                    if row['kind'] in ('text', 'quote', 'link', 'file', 'chatrecord') and row['text'].strip():
                        retrieval.add(row, session, _hit)
                    continue
                pos = row['text'].casefold().find(folded)
                if pos < 0:
                    continue
                hit = _hit(row, session, None if demo else scope, pos)
                if len(hits) > PAGE:
                    heapq.heapreplace(hits, (order, hit))
                else:
                    heapq.heappush(hits, (order, hit))
        state['done'] += 1
    if ranked:
        result = retrieval.finish()
    else:
        hits.sort(reverse=True)
        # Preserve int64 row IDs across JavaScript and bind pages to one search scope.
        cursor = [token, *map(str, hits[PAGE-1][0][2:])] if len(hits) > PAGE else None
        result = {'items': [hit for _, hit in hits[:PAGE]], 'cursor': cursor}
    check()
    if source != stamps():
        raise ValueError(STALE)
    return dict(result, partial=state['partial'], scanned=state['scanned'], total=len(sessions))


def call(service, action, payload):
    if action == 'discovery_members':
        return _members(service, payload)
    if action == 'discovery_models':
        from .discovery_knowledge import models
        return models()
    with service.lock:
        current = getattr(service, '_discovery', None)
        if action in ('discovery_cancel', 'discovery_progress'):
            if not current or current['request'] != payload.get('request'):
                return {}
            if action == 'discovery_cancel':
                service._discovery = None
                return {}
            return current.copy()
        if action != 'discovery_query':
            raise ValueError('未知搜索操作。')
        scope = service._check_session_scope(payload.get('scope'))
        if not scope:
            raise ValueError('请先连接微信或打开备份。')
        library = dict(service.library)
        hidden = tuple(service.config['hidden_sessions'].get(scope, ()))
        state = service._discovery = dict(request=payload.get('request'), scanned=0, done=0, total=0,
                                           revision=service._assets_revision())

    def check():
        with service.lock:
            if service._closed or service._discovery is not state:
                raise ValueError('搜索已取消。')
            if (state['revision'] != service._assets_revision() or scope != service._check_session_scope()
                    or hidden != tuple(service.config['hidden_sessions'].get(scope, ()))):
                raise ValueError(STALE)

    try:
        from .service import options_from
        options = options_from({k: payload.get(k) for k in ('start', 'end')})
        dates = {k: options[k] for k in ('start', 'end') if k in options}
        with service.read_archive(library) as archive:
            rows = archive.sessions()
            with service.lock:
                excluded = set(service._hidden_for(scope, (s['username'] for s in rows)))
            visible = (s for s in rows if s['username'] not in excluded)
            result = query_snapshot(service, archive, library, payload, scope, state, check, visible, dates)
        check()
        return result
    finally:
        with service.lock:
            if getattr(service, '_discovery', None) is state:
                service._discovery = None
