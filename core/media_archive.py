"""Opt-in image maintenance for completed archives. The UI never supplies a path."""
import hashlib
import time
from pathlib import Path

from . import incremental
from .incremental_media import FAILURES
from .service import export_selection_key

ACTIVE = ('queued', 'running')


def _policy(service, key):
    if (not isinstance(key, str) or not key.startswith('plus-')
            or service.plugins.active.get(key, {}).get('type') != 'media'):
        raise ValueError('请先安装并启用智能媒体归档。')
    return service.plugins.recipe(key)


def _automatic(row):
    return row['targets'] and (row['minutes'] or row['refresh'])


def _targets(service, scope):
    """Pin the archive entry, not its task id (incremental repairs replace that id)."""
    seen = set()
    for job in reversed(service.config['tasks']):
        if (job.get('session_scope') != scope or job.get('kind') != 'export'
                or job['status'] != 'completed' or not job.get('incremental') or job.get('session_failed')
                or job.get('format') not in ('html','json','jsonl') or len(job.get('files', [])) != 1):
            continue
        ids = job.get('_archive_sessions') or [r.get('session') for r in job.get('session_progress') or [job]]
        if not isinstance(ids, list) or not all(isinstance(i,str) and i for i in ids):
            continue
        if not set(ids).isdisjoint(service._hidden_for(scope, ids)):
            continue
        file = job['files'][0]
        entry = Path(file['path'])
        if not entry.is_absolute() or entry in seen:
            continue
        seen.add(entry)
        key = hashlib.sha256(str(entry).encode()).hexdigest()
        yield key, job, entry, frozenset(ids)


class MediaArchive:
    """Share the desktop scheduler and the serial export queue. No filesystem watcher."""
    def __init__(self, scheduler):
        self.clock = scheduler
        self.s = scheduler.s
        self.queued = set()
        self.running = self.job = None
        self.stopping = False
        self.progress = ''
        saved = self.s.config.get('media_archives')
        rows = {}
        for key, row in saved.items() if isinstance(saved, dict) else ():
            if (isinstance(row, dict) and isinstance(row.get('plugin'), str) and isinstance(row.get('source'),str)
                    and key == row['plugin'] + '/' + row['source'] and isinstance(row.get('targets'),list)
                    and all(isinstance(t,str) for t in row['targets'])
                    and type(row.get('refresh')) is bool and type(row.get('minutes')) is int
                    and (not row['minutes'] or 15 <= row['minutes'] <= 10080)
                    and type(row.get('next')) is int and 0 <= row['next'] < 10**11):
                if not self.s.plugins.states.get(row['plugin'], {}).get('installed'):
                    row.update(minutes=0, refresh=False, next=0)
                rows[key] = row
        self.s.config['media_archives'] = rows

    @property
    def rows(self):
        return self.s.config['media_archives']

    def suspend(self, plugin, *, uninstall=False):
        # Called under the service lock in the install/switch transaction. Never do
        # filesystem work here. The startup check also covers manual file removal.
        for key,row in self.rows.items():
            if row['plugin'] != plugin:
                continue
            self.queued.discard(key)
            if self.running == key:
                self.stopping = True
            if uninstall:
                row.update(minutes=0, refresh=False, next=0)

    def relocate(self, before, after):
        self.s.config['media_archives'] = {
            row['plugin'] + '/' + after if row['source'] == before else key:
            dict(row, source=after) if row['source'] == before else row for key,row in self.rows.items()
        }
        self.queued.intersection_update(self.rows)

    def pending(self):
        # Refresh-only plans start the shared worker on the snapshot event.
        return self.queued or any(r['minutes'] and r['targets'] for r in self.rows.values())

    def _current(self):
        lib = self.s.library or {}
        source = export_selection_key(lib)
        if source and not lib.get('excluded_shards'):
            for key, row in self.rows.items():
                if row['source'] == source and row['targets'] and self.s.plugins.enabled(row['plugin']):
                    yield key, row

    def activity(self):
        """Close confirmation must include work before an export task exists."""
        current = dict(self._current())
        checking = bool(self.running or not self.queued.isdisjoint(current))
        wanted = {token for row in current.values() if _automatic(row) for token in row['targets']}
        automatic = bool(wanted and any(t in wanted for t,*_ in _targets(self.s, incremental.owner(self.s.library))))
        return automatic, checking

    def refreshed(self):
        # Keep manual checks queued behind a same-account refresh. Drop stale requests.
        current = dict(self._current())
        self.queued.intersection_update(current)
        self.queued.update(key for key,row in current.items() if row['refresh'])
        if self.queued:
            self.clock.wake()

    def call(self, action, data):
        s = self.s
        with s.lock:
            plugin = data.get('id')
            policy = _policy(s, plugin)
            scope = incremental.owner(s.library or {})
            source = export_selection_key(s.library)
            reason = ''
            if not scope or not source:
                reason = '请先连接原账号或打开带账号信息的聊天快照。'
            elif s.library.get('excluded_shards'):
                reason = '当前快照不完整，已暂停。请先恢复完整快照。'
            if reason:
                if action != 'plus_media_list':
                    raise ValueError(reason)
                return dict(reason=reason)
            if data.get('scope') != scope or data.get('source') not in (None, source):
                raise ValueError('数据来源已切换，请重新打开智能媒体归档。')
            key = plugin + '/' + source
            row = self.rows.get(key, {})
            choices = {token:(job,entry,ids) for token,job,entry,ids in _targets(s,scope)}
            running = self.running == key
            if action == 'plus_media_stop':
                self.queued.discard(key)
                if running:
                    self.stopping = True
                    if self.job:
                        s.cancel(self.job)
            elif action in ('plus_media_run','plus_media_save'):
                if running or key in self.queued:
                    raise ValueError('正在检查，请等待完成或先停止。')
                ids = data.get('targets')
                every = data.get('minutes')
                refresh = data.get('refresh')
                if (data.get('source') != source or not isinstance(ids,list)
                        or any(not isinstance(t,str) or t not in choices for t in ids)
                        or len(ids) != len(set(ids)) or type(refresh) is not bool
                        or type(every) is not int or every and every not in policy['intervals']):
                    raise ValueError('所选归档或检查间隔已变化，请重新打开。')
                if not ids and (action == 'plus_media_run' or every or refresh):
                    raise ValueError('请先选择需要补图的归档。')
                due = int(time.time()) + every * 60 if every else 0
                row = dict(plugin=plugin, source=source, targets=ids[:], minutes=every, refresh=refresh,
                           next=due, last=row.get('last'), message=row.get('message',''), error=row.get('error',False))
                updated = dict(self.rows)
                if ids:
                    updated[key] = row
                else:
                    updated.pop(key,None)
                s._save_changes(media_archives=updated)
                if action == 'plus_media_run':
                    self.queued.add(key)
                self.clock.wake()
            elif action != 'plus_media_list':
                raise ValueError('不支持的媒体归档操作。')
            entries = []
            for token,(job,entry,ids) in choices.items():
                name = job['files'][0]['name']
                if job.get('media_archive'):
                    name = name.removeprefix('智能媒体归档 · ')
                entries.append(dict(key=token, name=name, folder=entry.parent.name,
                                    format=job['format'], count=job.get('count',0), sessions=len(ids),
                                    created=job.get('created_at','')))
            return dict(entries=entries, source=source, targets=[k for k in row.get('targets',[]) if k in choices],
                        intervals=policy['intervals'], defaultInterval=policy['defaultInterval'],
                        minutes=row.get('minutes',0), refresh=row.get('refresh', False),
                        next=row.get('next',0), last=row.get('last'), message=row.get('message',''),
                        error=row.get('error',False), running=running or key in self.queued,
                        progress=('正在停止…' if self.stopping else self.progress) if running else '等待空闲…')

    def tick(self):
        s = self.s
        with s.lock:
            if s._closed or self.running or not self.pending():
                return 60
            current = dict(self._current())
            self.queued.intersection_update(current)
            if not current:
                return 60
            if (s._maintenance or s._updating or self.clock.running or s.plugins.operation
                    or any(t['status'] in ACTIVE for t in s.config['tasks'])):
                return 5 if self.queued else 30
            now = time.time()
            due = 60
            for key,row in current.items():
                if key in self.queued or row['minutes'] and row['next'] <= now:
                    break
                if row['minutes']:
                    due = min(due, row['next']-now)
            else:
                return due
            self.queued.discard(key)
            self.running, self.stopping = key, False
            epoch = s._library_epoch
            self.progress = '正在核对归档…'
        total = checked = failed = 0
        reason = ''
        try:
            with s.lock:
                policy = _policy(s,row['plugin'])
                version = s.plugins.active[row['plugin']]['version']
                if row['minutes'] and row['minutes'] not in policy['intervals']:
                    raise ValueError('检查间隔已更新，请重新设置。')
                targets = {t:(job,entry,ids) for t,job,entry,ids in _targets(s,incremental.owner(s.library))}
            for i, token in enumerate(row['targets'], 1):
                with s.lock:
                    if self.stopping or s._closed or epoch != s._library_epoch:
                        break
                    self.progress = f"检查第 {i} / {len(row['targets'])} 份归档…"
                try:
                    if token not in targets:
                        raise ValueError('部分任务已移除或会话已隐藏，请重新选择。')
                    total += self._repair(row, epoch, version, *targets[token])
                    checked += 1
                except (ValueError, OSError) as exc:
                    failed += 1
                    reason = str(exc) if isinstance(exc,ValueError) else '请检查归档位置和磁盘权限。'
                    if not s.plugins.enabled(row['plugin']):
                        break
        except Exception as exc:
            failed += 1
            reason = str(exc) if isinstance(exc,ValueError) else '无法完成检查，请核对插件和归档状态。'
        finally:
            with s.lock:
                stop = self.stopping or s._closed or epoch != s._library_epoch
                self.running = self.job = None
                self.stopping = False
                now = int(time.time())
                note = f'已检查 {checked} 份归档，补齐 {total} 张图片。'
                if stop:
                    note = '检查已停止。' + note
                elif failed:
                    note += f'有 {failed} 项未完成。' + reason[:120]
                row.update(last=now, next=now + row['minutes']*60 if row['minutes'] else 0,
                           message=note, error=bool(failed and not stop))
                if not s._closed:
                    s.save()
        return 0.1

    def _repair(self, row, epoch, version, task, entry, ids):
        s = self.s
        def guard():
            with s.lock:
                if (self.stopping or s._closed or s._library_epoch != epoch or s._maintenance or s._updating
                        or not s.library or s.library.get('excluded_shards')
                        or self.rows.get(self.running) is not row):
                    raise ValueError('检查已停止或快照已变化。')
                s.plugins._require(row['plugin'])
                if s.plugins.active[row['plugin']]['version'] != version:
                    raise ValueError('插件已更新，请重新检查。')
                if not ids.isdisjoint(s._hidden_for(task['session_scope'],ids)):
                    raise ValueError('已跳过包含隐藏会话的归档。')
                if not task.get('incremental') or task not in s.config['tasks']:
                    raise ValueError('任务记录已变化，已跳过此归档。')
        with s.lock:
            guard()
            library = dict(s.library)
            if s.task_file(task['id']) != entry:
                raise ValueError('归档位置已变化，请恢复原位置。')
            summary = task.get('resource_summary')
            if summary and not any(summary.get(key) for key in (*FAILURES, 'image_cached', 'image_thumbnail', 'image_missing')):
                return 0
        with s.read_archive(library) as archive:
            path = incremental.locate(entry.parent)
            plan = incremental.inspect(path, library, archive, guard, images_only=True)
        with s.lock:
            guard()
            if (plan['entry'] != entry or plan['format'] != task['format']
                    or {r['manifest']['session'] for r in plan['rows']} != ids):
                raise ValueError('归档与原任务不一致，请重新选择。')
            if not incremental.selected(plan,'both'):
                return 0
            plan['epoch'] = epoch
            request = s._start_incremental(plan, 'both', media_guard=guard)
            self.job = request['job']
        try:
            return self.clock.wait(request)['repaired']
        finally:
            with s.lock:
                self.job = None
