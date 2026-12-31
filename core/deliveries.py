"""Per-task, private receipts. Missing attachments never need another message scan.

Uses wuuud's pending-media references and per-item progress model. Completed
conversation directories are the transaction boundary, not partially written files.
"""
from contextlib import closing, contextmanager
from pathlib import Path
import hashlib
import json
import re
import sqlite3
import threading

from .archive_packaging import archive_files
from .paths import is_link
from .storage import file_digest, snapshot_stamp, file_stamp
from .version import VERSION

_SCHEMA = """
CREATE TABLE IF NOT EXISTS issues (
  account_chat TEXT, title TEXT, anchor TEXT, stamp INTEGER, sender TEXT,
  media TEXT, label TEXT, reason TEXT, identity TEXT
);
CREATE TABLE IF NOT EXISTS files (
  path TEXT PRIMARY KEY, size INTEGER, digest BLOB
);
CREATE TABLE IF NOT EXISTS checkpoints (
  pos INTEGER PRIMARY KEY, dir TEXT, result TEXT
);
"""
_STATES = {'missing','encrypted','unsupported','corrupt','thumbnail'}
_STALE = '聊天快照、导出选项或保存位置已变化，请重新导出。'


def completed_folder(job):
    if job.get('folder') and job.get('status') == 'completed':
        folder = Path(job['folder']).resolve()
        if folder.is_dir():
            return folder
    raise ValueError('导出目录不存在或任务尚未完成')


def _file(root, key):
    if not isinstance(key,str) or not re.fullmatch('[a-f0-9]{32}',key):
        raise ValueError('无效的任务记录。')
    return root / 'task-data' / (key+'.db')


def discard(root, tasks):
    for job in tasks:
        try:
            path = _file(root,job['id'])
            if job.get('_resume') and path.is_file():
                _discard_stage(job, path)
            path.unlink(missing_ok=True)
        except (OSError, ValueError, KeyError, TypeError, sqlite3.Error):
            pass


def _discard_stage(job, path):
    # Only remove files owned by a recorded checkpoint. Never recurse into a
    # user-added directory, or delete a file edited since the task stopped.
    output = Path(job['_resume']['output'])
    stage = output/('.partial_'+job['id'])
    if not stage.is_dir() or is_link(stage) or stage.resolve().parent!=output:
        return
    with closing(sqlite3.connect(path)) as db:
        saved = {r[0] for r in db.execute('SELECT dir FROM checkpoints')}
        for child in stage.iterdir():
            if child.name not in saved or not child.is_dir() or is_link(child):
                continue
            files = _matching_files(db,child,lambda:None)
            if not files:
                continue
            folders = set()
            for rel,_,_ in files:
                target = stage/rel
                target.unlink()
                parent = target.parent
                while parent!=stage:
                    folders.add(parent)
                    parent = parent.parent
            for parent in sorted(folders,key=lambda p:len(p.parts),reverse=True):
                parent.rmdir()
    if not any(stage.iterdir()):
        stage.rmdir()


def _matching_files(db,child,check):
    files = [(child.name+'/'+rel,size,digest) for rel,size,digest in _rows(child,check)]
    expected = db.execute('SELECT * FROM files WHERE substr(path,1,?)=?',(len(child.name)+1,child.name+'/')).fetchall()
    return files if sorted(files)==sorted(expected) else None


def _rows(folder, check, single=None):
    files = [(single,single.stat().st_size)] if single else archive_files(folder,check)
    for path,size in files:
        check()
        if not path.is_file() or is_link(path):
            raise ValueError('归档包含无效链接。')
        yield '' if single else path.relative_to(folder).as_posix(),size,file_digest(path,check)


def fingerprint(library,archive):
    if library.get('finder_account'):
        stamp = [file_stamp(Path(archive.data.root)/'Manifest.db'),
                 *[file_stamp(Path(db.execute('PRAGMA database_list').fetchone()[2])) for db in archive.data.msg_dbs]]
    else:
        stamp = snapshot_stamp(library['root'],partial=True) if library.get('root') and not library.get('demo') else []
    identity = tuple(library.get(k) for k in ('wxid','root','account_dir','finder_account','media_dir',
                                               'excluded_shards','assets_revision','media_revision'))
    return hashlib.sha256(repr((VERSION,identity,stamp)).encode()).hexdigest()


def request(payload, stamp, output, options, packaging, ids):
    # Serialize normalized switches, never passwords or a moving relative date range.
    from .export_options import export_preferences
    args = export_preferences(options)
    if 'sender_ids' in args:
        args['sender_ids'] = sorted(args['sender_ids'])
    args.update({k:payload[k] for k in ('format','kind','query','start','end','entries') if payload.get(k)})
    if payload.get('timeRange')=='recent':
        from datetime import datetime
        from wx4 import WECHAT_TIME_ZONE
        args['start'] = datetime.fromtimestamp(options['start'], WECHAT_TIME_ZONE).date().isoformat()
    args.update(sessions=ids,archiveZip=bool(packaging.get('zip')),archiveEncrypt=False)
    return dict(args=args,output=str(output),stamp=stamp,theme=options['_theme'])


class Receipt:
    def __init__(self, service, job):
        self.job = job
        self.root = service.root
        self.path = _file(self.root,job['id'])
        self.resume = job.get('_resume')
        self.lock = threading.Lock()

    @contextmanager
    def db(self):
        self.path.parent.mkdir(exist_ok=True)
        with self.lock, closing(sqlite3.connect(self.path)) as db:
            db.executescript(_SCHEMA)
            with db:
                yield db

    def collector(self, session='', name=''):
        return Issues(self,session,name)

    def retire_stage(self):
        # A resumed batch consumes its predecessor. A second pause or cancellation
        # can leave some original, untouched checkpoints behind.
        if self.resume and self.job['status'] in ('interrupted','failed'):
            discard(self.root,[dict(id=self.job['id'],_resume=self.resume)])

    def inherit(self, service, entry):
        prior = next((t for t in reversed(service.config['tasks']) if t.get('incremental')
                      and t.get('receipt')=='folder' and t.get('files')
                      and t['files'][0]['path']==str(entry)),None)
        if not prior:
            return False
        previous = _file(service.root,prior['id'])
        if not previous.is_file():
            return False
        prefix = entry.parent.relative_to(Path(prior['folder'])).as_posix()
        prefix = '' if prefix=='.' else prefix+'/'
        with self.db() as db:
            db.execute('ATTACH DATABASE ? AS prior', (str(previous),))
            db.execute('INSERT INTO issues SELECT * FROM prior.issues')
            db.execute('INSERT INTO files SELECT substr(path,?),size,digest FROM prior.files WHERE substr(path,1,?)=?',
                       (len(prefix)+1,len(prefix),prefix))
        return True

    def advance(self, entry, changes, inherited):
        from .incremental import assets
        base = entry.parent
        if not inherited:
            self.seal(base,lambda:None)
            return
        # Each generation writes one new asset directory per touched session.
        # Keep the original hashes of untouched files, including any that are now missing.
        with self.db() as db:
            pages = {entry,base/'index.html'}
            for row,_,group in changes:
                pages.add(row['path'])
                path = assets(row['path'])/group
                prefix = path.relative_to(base).as_posix()+'/'
                db.executemany('INSERT OR REPLACE INTO files VALUES (?,?,?)',
                               ((prefix+name,size,digest) for name,size,digest in _rows(path,lambda:None)))
            for page in pages:
                db.execute('INSERT OR REPLACE INTO files VALUES (?,?,?)',
                           (page.relative_to(base).as_posix(),page.stat().st_size,file_digest(page,lambda:None)))
            self.job.update(receipt='folder',issue_count=db.execute('SELECT count(*) FROM issues').fetchone()[0])

    def keep_completed(self, staging):
        import shutil
        with self.db() as db:
            saved = {r[0] for r in db.execute('SELECT dir FROM checkpoints')}
        for child in staging.iterdir():
            if child.name not in saved and not is_link(child) and child.is_dir():
                shutil.rmtree(child,ignore_errors=True)

    def completed(self, pos, child, result, check):
        # Commit only after writers have closed. Checkpoints share the final file index.
        with self.db() as db:
            db.executemany('INSERT INTO files VALUES(?,?,?)',
                           ((child.name+'/'+rel,size,digest) for rel,size,digest in _rows(child,check)))
            db.execute('INSERT INTO checkpoints VALUES(?,?,?)',
                       (pos,child.name,json.dumps(dict(result,path=Path(result['path']).relative_to(child).as_posix()))))

    def take(self, previous, pos, child, check):
        prior = previous.path
        if not prior.is_file():
            return
        with previous.db() as db:
            row = db.execute('SELECT dir,result FROM checkpoints WHERE pos=?',(pos,)).fetchone()
            if not row or row[0]!=child.name:
                return
            old = child.parent.parent/('.partial_'+previous.job['id'])/child.name
            if not old.is_dir() or is_link(old.parent) or is_link(old):
                return
            files = _matching_files(db,old,check)
            if not files:
                return
            result = json.loads(row[1])
            target = (child/result['path']).resolve()
            if not target.is_relative_to(child):
                raise ValueError(_STALE)
            result['path'] = str(target)
            uid = previous.resume['args']['sessions'][pos]
            with self.db() as fresh:
                fresh.executemany('INSERT INTO files VALUES(?,?,?)', files)
                fresh.execute('INSERT INTO checkpoints VALUES(?,?,?)',(pos,*row))
                fresh.executemany('INSERT INTO issues VALUES(?,?,?,?,?,?,?,?,?)',
                                  db.execute('SELECT * FROM issues WHERE account_chat=?',(uid,)))
                old.rename(child)
            return result

    def seal(self, folder, check, *, single=None, keep=False):
        with self.db() as db:
            if not keep:
                db.execute('DELETE FROM files')
            db.executemany('INSERT OR REPLACE INTO files VALUES(?,?,?)', _rows(folder,check,single)
                           if not keep else ((f.name,f.stat().st_size,file_digest(f,check))
                                             for f in folder.iterdir() if f.is_file() and not is_link(f)))
            db.execute('DELETE FROM checkpoints')
            self.job['receipt'] = 'file' if single else 'folder'
            self.job['issue_count'] = db.execute('SELECT count(*) FROM issues').fetchone()[0]

    def verify(self, service, check):
        folder = service.task_folder(self.job['id'])
        single = None
        if self.job.get('receipt') in ('annual','file'):
            target = Path(self.job['files'][0]['path'])
            if target.parent!=folder or not target.is_file() or is_link(target):
                return dict(count=1,errors=1,changes=[dict(file=target.name,state='缺失')])
            single = target
            if self.job['receipt']=='annual':
                match = file_digest(target,check).hex()==self.job.get('annual_sha256')
                return dict(count=1,errors=int(not match),changes=[] if match else [dict(file=target.name,state='已变化')])
        if not self.job.get('receipt') or not self.path.is_file():
            raise ValueError('此任务没有导出时的校验记录。')
        with self._reader() as db:
            count = db.execute('SELECT count(*) FROM files').fetchone()[0]
            if not count:
                raise ValueError('未找到原文件清单。')
            db.execute('CREATE TEMP TABLE seen(path TEXT PRIMARY KEY)')
            changes = []
            errors = 0
            def mark(rel, state):
                nonlocal errors
                errors += 1
                if len(changes)<100:
                    changes.append(dict(file=rel or single.name,state=state))
            for rel,size,digest in _rows(folder,check,single):
                ref = db.execute('SELECT size,digest FROM files WHERE path=?',(rel,)).fetchone()
                if not ref:
                    mark(rel,'新增')
                elif ref != (size,digest):
                    mark(rel,'已变化')
                db.execute('INSERT INTO seen VALUES(?)',(rel,))
            for rel, in db.execute('SELECT path FROM files EXCEPT SELECT path FROM seen'):
                mark(rel,'缺失')
            return dict(count=count,errors=errors,changes=changes)

    def _reader(self):
        # Never create a new receipt when the task disappears during a check.
        return closing(sqlite3.connect(self.path.resolve().as_uri() + '?mode=ro', uri=True))

    def issues(self, offset, hidden):
        with self._reader() as db:
            db.row_factory = sqlite3.Row
            db.execute('CREATE TEMP TABLE hidden(uid TEXT PRIMARY KEY)')
            db.executemany('INSERT OR IGNORE INTO hidden VALUES(?)',((uid,) for uid in hidden))
            src = ' FROM issues WHERE account_chat NOT IN (SELECT uid FROM hidden)'
            total, unique = db.execute('SELECT count(*),count(DISTINCT identity)+count(*)-count(identity)'+src).fetchone()
            rows = db.execute('SELECT *'+src+' ORDER BY rowid LIMIT 50 OFFSET ?', (offset,))
            return dict(total=total,unique=unique,items=[dict(row) for row in rows])


class Issues:
    def __init__(self, owner, session, name):
        self.owner, self.session, self.title = owner, session, name
        self.pending = []

    def flush(self):
        if self.pending:
            with self.owner.db() as db:
                db.executemany('INSERT INTO issues VALUES(?,?,?,?,?,?,?,?,?)',self.pending)
            self.pending.clear()

    def add(self, kind, state, label='', stamp=0, sender='', anchor='', identity=''):
        if state not in _STATES:
            return
        self.pending.append((self.session,self.title,anchor,int(stamp or 0),str(sender or '')[:120],
                             kind,str(label or '')[:200],state,str(kind)+':'+str(identity) if identity else None))
        if len(self.pending)>=256:
            self.flush()

    def repaired(self,msg,record):
        anchor = '_'.join(str(msg.get(k,'')) for k in ('shard','local_id','server_id'))
        with self.owner.db() as db:
            db.execute('DELETE FROM issues WHERE account_chat=? AND anchor=?',(self.session,anchor))
        self(msg,record)

    def __call__(self, msg, record):
        def scan(row):
            resources = row.get('resources',())
            status = row.get('resource_status')
            if status not in _STATES:
                status = next((r.get('status') for r in resources if r.get('status') in _STATES),None)
            if status:
                if status=='missing' and any(r.get('role')=='thumbnail' and r.get('status')=='available' for r in resources):
                    status = 'thumbnail'
                extra = row.get('extra') or {}
                label = next((r['name'] for r in resources if r.get('name')),None) or extra.get('title') or extra.get('filename')
                anchor = '_'.join(str(msg.get(k,'')) for k in ('shard','local_id','server_id'))
                self.add(row['kind'],status,label,msg.get('create_time'),row.get('sender'),anchor,str(extra.get('md5') or ''))
            for child in (row.get('forward') or {}).get('messages',()):
                scan(child)
        scan(record)


def call(service, action, payload):
    key = payload.get('id')
    with service.lock:
        job = next((t for t in service.config['tasks'] if t['id']==key),None)
        if not job:
            raise ValueError('任务不存在。')
        receipt = Receipt(service,job)
        if action == 'task_pause':
            if job.get('_resume') and job['status']=='running' and not job.get('publishing'):
                job['pausing'] = True
                service.events[key].set()
                return {'ok':True}
            raise ValueError('任务已进入最后整理阶段。')
        if action == 'task_issues':
            scope = service._check_session_scope(job.get('session_scope'))
            hidden = service.config['hidden_sessions'].get(scope,())
        if action == 'task_resume':
            data = job.get('_resume')
            if not data or job['status'] not in ('interrupted','failed','completed'):
                raise ValueError('任务无法继续。')
            scope = service._check_session_scope(job['session_scope'])
            library = dict(service.library or {})
            if not library or str(Path(service.config['export_dir']).resolve())!=data['output']:
                raise ValueError(_STALE)
            args = dict(data['args'],scope=scope)
            if job['status']=='completed':
                args['sessions'] = [s['session'] for s in job['session_progress'] if s['status']=='failed']
                if not args['sessions']:
                    raise ValueError('没有需要重试的会话。')
                if 'entries' in args:
                    args['entries'] = {k:args['entries'][k] for k in args['sessions']}
    if action=='task_issues':
        if job.get('status')!='completed' or not job.get('issue_count') or not receipt.path.is_file():
            return dict(total=0, unique=0, items=[])
        return receipt.issues(max(0,int(payload.get('offset',0))),hidden)
    if action=='task_verify':
        return receipt.verify(service,lambda: None)
    if action=='task_resume':
        return service.export(args,previous=receipt)
    raise ValueError('不支持的归档操作。')
