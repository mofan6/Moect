"""One short-lived MCP proposal. Only a matching desktop confirmation may run it."""
from contextlib import closing
from datetime import date
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import time
import uuid

from .archive_packaging import public_options
from .config_file import locked_file
from .exporting import FORMATS
from .paths import atomic_write_bytes, is_link
from .storage import snapshot_stamp

NOTICE = '.mcp-action.json'
_TTL = 120
_MAX = 256 * 1024
_STALE = '请求已失效，可能已处理、超时或当前快照已变化。'
_GROUPS = {'create':'新建分组', 'rename':'重命名分组', 'delete':'删除分组',
           'add':'加入分组', 'remove':'移出分组'}


def _require(ok):
    if not ok:
        raise ValueError('MCP 操作参数无效。')


def _ids(values):
    _require(isinstance(values, list) and 0 < len(values) <= 1000 and
             all(isinstance(s, str) and 0 < len(s) <= 256 and s.isprintable() and s.strip() == s
                 and '/' not in s and '\\' not in s for s in values) and len(set(values)) == len(values))


def _validate(action, args):
    _require(isinstance(args, dict))
    key = args.get('id')
    if action == 'export':
        _require(args.keys() <= {'sessions','format','start','end','sender_ids','exclude_senders','entries','privacy_mode'})
        _ids(args.get('sessions'))
        fmt = args.get('format', 'html')
        _require(isinstance(fmt, str) and fmt in FORMATS)
        for field in ('start','end'):
            if field in args:
                value = args[field]
                _require(isinstance(value, str) and date.fromisoformat(value).isoformat() == value)
        _require(args.get('start','') <= args.get('end','9999-12-31'))
        _require(all(type(args.get(k, False)) is bool for k in ('privacy_mode','exclude_senders')))
        if 'sender_ids' in args:
            _ids(args['sender_ids'])
            _require(len(args['sessions']) == 1 and args['sessions'][0].endswith('@chatroom'))
        else:
            _require(not args.get('exclude_senders'))
        if 'entries' in args:
            entries = args['entries']
            _require(isinstance(entries, dict) and entries.keys() == set(args['sessions']))
            for keys in entries.values():
                _ids(keys)
                _require(all(re.fullmatch(r'[0-9]+_-?[0-9]+_(?:-?[0-9]+)?', k) for k in keys))
        return
    if action == 'collections':
        op = args.get('op')
        _require(isinstance(op,str) and op in _GROUPS)
        fields = {'op'}
        if op in ('create', 'rename'):
            fields.add('name')
            name = args.get('name')
            _require(isinstance(name,str) and name.isprintable() and 0 < len(name.strip()) <= 40)
        if op in ('create','add','remove'):
            fields.add('sessions')
            _ids(args.get('sessions'))
        if op != 'create':
            fields.update(('id','revision'))
            _require(type(args.get('revision')) is int and 0 < args['revision'] < 2**63)
        _require(args.keys() == fields)
        if op == 'create':
            return
    else:
        _require(action in ('task_pause','task_resume') and args.keys() == {'id'})
    _require(isinstance(key,str) and re.fullmatch('[0-9a-f]{32}', key))


def _lock(root):
    return locked_file(root/'.mcp-action.lock', '正在处理另一个 MCP 请求。')


def reset(service):
    if service._config_file.writer:
        try:
            with _lock(service.root):
                (service.root/NOTICE).unlink(missing_ok=True)
        except OSError:
            pass


def _digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def target(library, config, stamps=None):
    if not library or not library.get('root') or library.get('demo') or library.get('excluded_shards'):
        raise ValueError('请先在 Moect 打开完整的聊天快照。')
    keys = ('wxid','root','account_dir','finder_account','imported_at','backup_id','assets_revision','media_revision')
    if stamps is None:
        if library.get('finder_account'):
            from .finder_backup import finder_stamps
            stamps = finder_stamps(library)
        else:
            stamps = snapshot_stamp(library['root'])
    options = public_options(config.get('archive_options'))
    return _digest(([library.get(k) for k in keys], stamps,
                    config.get('hidden_sessions'), config.get('export_dir'), options['zip'], options['encrypt']))


def _read(path):
    try:
        if path.stat().st_size > _MAX or is_link(path):
            return None
        data = json.loads(path.read_bytes())
        if (isinstance(data,dict) and data.keys() == {'action','args','expires','nonce','target'}
                and 0 < data['expires'] - time.time() <= _TTL):
            _validate(data['action'], data['args'])
            return data
    except (OSError, ValueError, TypeError, RecursionError, OverflowError):
        pass
    return None


def submit(root, library, action, payload, *, expected=None):
    _validate(action, payload)
    root = Path(root)
    try:
        with locked_file(root/'.config.lock', ''):
            raise ValueError('请先打开 Moect 桌面窗口。')
    except BlockingIOError:
        pass
    with _lock(root):
        config = json.loads((root/'config.json').read_text(encoding='utf-8-sig'))
        if not isinstance(config,dict) or config.get('library') != library:
            raise ValueError(_STALE)
        current = target(library, config)
        if expected is not None and current != expected:
            raise ValueError(_STALE)
        path = root/NOTICE
        old = _read(path)
        if old and old['target'] == current:
            raise ValueError('已有请求在等待桌面确认。')
        notice = dict(action=action, args=payload, target=current, expires=time.time()+_TTL, nonce=uuid.uuid4().hex)
        encoded = json.dumps(notice, ensure_ascii=False).encode()
        _require(len(encoded) <= _MAX)
        atomic_write_bytes(path, encoded)
        return dict(id=_digest(notice), status='pending', expires=notice['expires'])


def _description(service, scope, action, args):
    ids = args.get('sessions', [])
    snapshot = service._session_snapshot
    if not snapshot or snapshot.root != service.library['root']:
        raise ValueError(_STALE)
    if action == 'collections':
        op = args['op']
        title = _GROUPS[op]
        name = args.get('name','').strip()
        if op != 'create':
            # A pending request must not even initialize an organizer database.
            path = service.root/'organizer'/scope/'groups.db'
            with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True)) as db:
                row = db.execute('SELECT name FROM collections WHERE id=? AND revision=?',
                                 (args['id'],args['revision'])).fetchone()
                if not row:
                    raise ValueError(_STALE)
                name = row[0] + (' → '+name if name else '')
                if op in ('delete','rename'):
                    ids = [r[0] for r in db.execute('SELECT username FROM collection_members WHERE collection_id=?',
                                                    (args['id'],))]
        description = f'「{name}」'
    elif action == 'export':
        title = '导出会话'
        details = [args.get('format','html').upper(), '隐私脱敏' if args.get('privacy_mode') else '未脱敏，包含可用附件']
        options = public_options(service.config.get('archive_options'))
        if options['zip']:
            details.append('加密压缩包' if options['encrypt'] else '压缩包')
        if 'start' in args or 'end' in args:
            details.append(args.get('start','最早')+' 至 '+args.get('end','最新'))
        if 'sender_ids' in args:
            details.append(('排除' if args.get('exclude_senders') else '仅限')+str(len(args['sender_ids']))+' 位发言人')
        if 'entries' in args:
            details.append(f"已选 {sum(map(len,args['entries'].values()))} 条消息")
        description = ' · '.join(details)+'。保存到 '+service.config['export_dir']
    else:
        job = next((t for t in service.config['tasks'] if t['id']==args['id']),None)
        pause = action == 'task_pause'
        if not job or job.get('session_scope')!=scope or not service.public_task(job).get('can_pause' if pause else 'can_resume'):
            raise ValueError(_STALE)
        ids = job['_resume']['args']['sessions']
        title = '暂停导出' if pause else '继续导出'
        description = job['title']+' · '+job['id'][:8]
    if set(ids).intersection(service._hidden_for(scope,ids)) or not set(ids).issubset(snapshot.names):
        raise ValueError(_STALE)
    if ids:
        names = '、'.join(snapshot.names[k][:32] for k in ids[:3])
        description += f'。涉及 {len(ids)} 个会话，包括「{names}」'
    return dict(title='MCP 请求'+title, description=description)


def pending(service):
    with service.lock:
        writer = service._config_file.writer
        if service._closed or not writer or writer.closed or not service.library or not service._session_snapshot:
            return None
        data = _read(service.root/NOTICE)
        if not data:
            return None
        key = _digest(data)
        previous = getattr(service, '_mcp_action', None)
        try:
            scope = service._check_session_scope()
            if previous and previous[0] == key and previous[1] != service._library_epoch:
                return None
            if data['target'] != target(service.library, service.config):
                return None
            view = dict(id=key, **_description(service, scope, data['action'], data['args']))
            service._mcp_action = (key, service._library_epoch, view)
            return view.copy()
        except (ValueError, OSError, sqlite3.Error, KeyError, TypeError):
            return None


def resolve(service, payload):
    _require(isinstance(payload,dict) and payload.keys() == {'id','approve'} and type(payload['approve']) is bool)
    with service.lock, _lock(service.root):
        path = service.root/NOTICE
        data = _read(path)
        key = payload['id']
        previous = getattr(service, '_mcp_action', None)
        if not data or key != _digest(data) or not previous or previous[:2] != (key, service._library_epoch):
            raise ValueError(_STALE)
        # Consume before dispatch, including on rejection or failed validation.
        path.unlink()
        service._mcp_action = (key, None, None)
        if not payload['approve']:
            return dict(ok=True,approved=False)
        writer = service._config_file.writer
        if service._closed or not writer or writer.closed or data['target'] != target(service.library, service.config):
            raise ValueError(_STALE)
        scope = service._check_session_scope()
        action, args = data['action'], data['args']
        if previous[2] != dict(id=key, **_description(service, scope, action, args)):
            raise ValueError(_STALE)
        result = service.call(action, dict(args, scope=scope))
        return dict(ok=True, approved=True, result=result)
