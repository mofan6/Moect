"""One sleeping desktop worker. Exports use the normal queue and archive validators."""
import re
import sys
import threading
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from . import incremental
from .archive_packaging import public_options
from .service import FORMATS, export_selection_key, options_from

ACTIVE = ('queued', 'running')
INTERVALS = (15, 30, 60, 120, 360, 720, 1440)


def next_run(row, now):
    if row['minutes']:
        return int(now + row['minutes'] * 60)
    h, m = map(int, row['at'].split(':'))
    due = datetime.fromtimestamp(now).replace(hour=h, minute=m, second=0, microsecond=0)
    if due.timestamp() <= now:
        due += timedelta(days=1)
    return int(due.timestamp())


def next_interval(due, minutes, now):
    # Keep the original clock slots, skipping missed intervals after sleep or a long export.
    step = 60 * minutes
    if due <= 0:
        return int(now) + step
    return due + max(0, int((now - due) // step) + 1) * step


def settings(data):
    ids = data.get('sessions')
    if not isinstance(ids, list) or not ids or not all(isinstance(x, str) and x for x in ids):
        raise ValueError('至少选择一个会话。')
    name = data.get('name')
    if not isinstance(name, str) or not 0 < len(name.strip()) <= 48:
        raise ValueError('请填写计划名称，最多 48 个字。')
    at, fmt = data.get('at', '22:00'), data.get('format')
    if not isinstance(at, str) or not re.fullmatch(r'(?:[01][0-9]|2[0-3]):[0-5][0-9]', at):
        raise ValueError('请设置有效的执行时间。')
    if not isinstance(fmt, str) or fmt not in FORMATS:
        raise ValueError('请选择导出格式。')
    row = dict(name=name.strip(), sessions=list(dict.fromkeys(ids)), format=fmt, at=at,
               incremental=data.get('incremental') is True)
    for key in ('minutes', 'refresh'):
        n = data.get(key, 0)
        if type(n) is not int or n not in (0, *INTERVALS) and not (key == 'refresh' and n == -1):
            raise ValueError('计划间隔无效。')
        row[key] = n
    for key in ('start', 'end'):
        value = data.get(key, '')
        if not isinstance(value, str) or value and not re.fullmatch(r'\d{4}-\d\d-\d\d(?:T\d\d:\d\d)?', value):
            raise ValueError('时间范围无效。')
        row[key] = value
    options_from(row)
    if row['incremental'] and (fmt not in ('html', 'json', 'jsonl') or row['end']):
        raise ValueError('自动增量仅支持 HTML、JSON、JSONL，结束时间为最新。')
    return row


class Scheduler:
    def __init__(self, service):
        self.s = service
        self.signal = threading.Event()
        self.last_refresh = None
        self.thread = None
        self.running = ''
        self.stopping = False
        self.export_epoch = None
        self._hidden = None
        cfg = service.config
        if cfg.get('close_action') not in ('ask', 'exit', 'background'):
            cfg['close_action'] = 'ask'
        saved = cfg.get('schedules')
        clean = {}
        for key, row in saved.items() if isinstance(saved, dict) else ():
            if not isinstance(row, dict) or not all(isinstance(row.get(k), str) and row[k] for k in ('scope','source')):
                continue
            if row.get('entry') and (not isinstance(row['entry'], str) or not row.get('incremental')):
                continue
            try:
                row.update(settings(row))
                for field in ('next', 'sync'):
                    if type(row.get(field)) is not int or not 0 <= row[field] < 10**11:
                        row[field] = next_run(row, time.time())
                if row.get('id') == key and type(row.get('enabled')) is bool:
                    if not row['enabled'] or not cfg.get('schedule_enabled'):
                        row.pop('queued', None)
                    clean[key] = row
            except (ValueError, TypeError, OverflowError):
                continue
        cfg['schedules'] = clean
        from .media_archive import MediaArchive
        self.media = MediaArchive(self)

    @property
    def rows(self):
        return self.s.config['schedules']

    @property
    def live(self):
        return bool(sys.platform == 'win32' and (self.s.library or {}).get('account_dir')
                    and hasattr(self.s, 'reconnect'))

    def _work_pending(self):
        return (self.s.config['schedule_enabled'] and any(r['enabled'] for r in self.rows.values())
                or self.media.pending())

    def wake(self):
        with self.s.lock:
            if not self.s.config['schedule_enabled']:
                # A quick off/on must not revive a manual request or in-flight export.
                if self.running:
                    self.stopping = True
                for row in self.rows.values():
                    row.pop('queued', None)
            self.signal.set()
            if (self.s._config_file.writer and self._work_pending()
                    and not self.s._closed and not self.thread):
                self.thread = threading.Thread(target=self.loop, name='moect-schedules', daemon=True)
                self.thread.start()

    def stopped(self, key):
        """Hot path from Service._check. Do not touch paths, plugins or disk here."""
        s = self.s
        if (self.running != key or self.stopping or not s.config['schedule_enabled']
                or self.export_epoch != s._library_epoch):
            return True
        # Hidden-session edits replace this mapping. Inspect it only when it changes.
        hidden = s.config['hidden_sessions']
        if self._hidden is not hidden:
            row = self.rows.get(key)
            if not row or not set(row['sessions']).isdisjoint(hidden.get(row['scope'], ())):
                self.stopping = True
                return True
            self._hidden = hidden
        return False

    def current(self):
        source = export_selection_key(self.s.library)
        return [r for r in self.rows.values() if r['source'] == source]

    def check(self, row, *, refreshing=False):
        s = self.s
        if (s._closed or not s.config['schedule_enabled'] or self.rows.get(row['id']) is not row
                or not row['enabled'] or (self.running == row['id'] and self.stopping)
                or row['source'] != export_selection_key(s.library)):
            raise ValueError('计划已暂停或数据来源已切换。')
        s._check_session_scope(row['scope'])
        if not refreshing and s.library.get('excluded_shards'):
            raise ValueError('当前快照不完整，请先恢复完整数据。')
        reason = self.blocked(row)
        if reason:
            raise ValueError(reason)

    @property
    def packaging(self):
        return public_options(self.s.config.get('archive_options'))

    def increment_reason(self):
        if self.packaging['zip']:
            return '压缩包不能增量更新，请关闭会话导出的压缩选项，或改用每次另存。'
        if not incremental.owner(self.s.library or {}):
            return '当前备份缺少账号信息，仅支持每次另存。'
        return ''

    def blocked(self, row):
        scope = row.get('scope')
        if (scope and self.s.config['hidden_sessions'].get(scope)
                and not set(row['sessions']).isdisjoint(self.s._hidden_for(scope, row['sessions']))):
            return '计划中的会话已隐藏，请修改计划或恢复会话。'
        if row['refresh'] and not self.live:
            return '当前来源无法自动刷新，请编辑计划并使用现有快照。'
        if row['incremental']:
            return self.increment_reason()
        options = self.packaging
        if row.get('protection') in ('zip','encrypt') and not options[row['protection']]:
            return '压缩或加密已关闭。请恢复原设置，或编辑计划确认新的保存方式。'
        if options['encrypt'] and not options['has_password']:
            return '请先在会话导出中设置压缩包密码。'
        return ''

    def status(self):
        scheduled = bool(self.running or self.s.config['schedule_enabled'] and
                         any(r['enabled'] for r in self.current()))
        automatic, checking = self.media.activity()
        status = dict(action=self.s.config['close_action'], planned=scheduled or automatic,
                      busy=checking or any(t['status'] in ACTIVE for t in self.s.config['tasks']))
        if automatic:
            status.update(media=True, scheduled=scheduled)
        return status

    def call(self, action, data):
        with self.s.lock:
            if action == 'close_status':
                return self.status()
            if not self.s.config['schedule_enabled']:
                raise ValueError('请在插件页启用定时导出。')
            scope = self.s._check_session_scope(data.get('scope') or '')
            source = export_selection_key(self.s.library)
            if not source:
                raise ValueError('请先连接数据。')
            if data.get('sourceKey', source) != source:
                raise ValueError('数据来源已更换，请重新打开计划。')
            if action != 'schedule_list':
                self.change(action, data, source, scope)
            reason = self.increment_reason()
            return dict(live=self.live, canIncrement=not reason, incrementReason=reason, sourceKey=source,
                        plans=[dict({k:v for k,v in r.items() if k not in ('entry','source','scope')},
                                    running=self.running == r['id'], linked=bool(r.get('entry')), blocked=self.blocked(r))
                               for r in self.current()])

    def change(self, action, data, source, scope):
        key = data.get('id')
        old = self.rows.get(key) if isinstance(key, str) else None
        if (not old and (key or action != 'schedule_save')) or old and old['source'] != source:
            raise ValueError('未找到该计划，请刷新。')
        if old and key == self.running:
            raise ValueError('计划执行中，请稍后操作。')
        now = time.time()
        rows = self.rows.copy()
        if action == 'schedule_delete':
            del rows[key]
        elif action == 'schedule_save':
            row = settings(data)
            if old and old.get('queued'):
                raise ValueError('计划已排队，请先暂停计划或等待完成。')
            reason = self.blocked(row)
            if reason:
                raise ValueError(reason)
            options = self.packaging
            row['protection'] = 'encrypt' if options['encrypt'] else 'zip' if options['zip'] else ''
            snapshot = self.s._session_snapshot
            if not snapshot or not set(row['sessions']).issubset(snapshot.names):
                raise ValueError('请刷新会话后再保存。')
            if not set(row['sessions']).isdisjoint(self.s._hidden_for(scope, row['sessions'])):
                raise ValueError('计划中有已隐藏的会话，请重新选择。')
            key = key or uuid.uuid4().hex
            same = (old and data.get('rebuild') is not True and set(old['sessions']) == set(row['sessions'])
                    and all(old[k] == row[k] for k in ('format','incremental','start','end')))
            same_time = old and old['minutes'] == row['minutes'] and (row['minutes'] or old['at'] == row['at'])
            same_refresh = old and old['refresh'] == row['refresh']
            row.update(id=key, scope=scope, source=source, enabled=old['enabled'] if old else True,
                       next=old['next'] if same_time else next_run(row, now),
                       sync=old['sync'] if same_refresh else int(now), entry=old.get('entry') if same else None)
            if same:
                row.update({k:old[k] for k in ('last','message','error') if k in old})
            if same_refresh:
                row.update({k:old[k] for k in ('refreshed','refreshError') if k in old})
            rows[key] = row
        elif action == 'schedule_toggle':
            rows[key] = dict(old, enabled=not old['enabled'], queued=False, next=next_run(old, now), sync=int(now))
        elif action == 'schedule_run' and old['enabled']:
            if old.get('queued'):
                raise ValueError('计划已排队，无需重复执行。')
            self.check(old, refreshing=bool(old['refresh']))
            rows[key] = dict(old, queued=True)
        else:
            raise ValueError('操作无效，请先启用计划。')
        self.s._save_changes(schedules=rows)
        self.wake()

    def loop(self):
        while True:
            self.signal.clear()
            with self.s.lock:
                if self.s._closed or not self._work_pending():
                    self.thread = None
                    return
            try:
                wait = self.tick() if self.s.config['schedule_enabled'] and self.rows else 60
                if wait > 0.1:
                    wait = min(wait, self.media.tick())
            except OSError:
                # A temporarily unwritable config must not spin or kill the desktop worker.
                wait = 60
            self.signal.wait(wait)

    @staticmethod
    def advance(row, now):
        row['queued'] = False
        if row['next'] <= now:
            row['next'] = next_interval(row['next'], row['minutes'], now) if row['minutes'] else next_run(row, now)

    def published(self, row, detail, entry, *, failed):
        now = time.time()
        self.advance(row, now)
        if row['incremental'] and entry:
            row['entry'] = entry
        row.update(last=int(now), message=detail, error=failed)

    def tick(self):
        s = self.s
        with s.lock:
            if (s._closed or s._maintenance or getattr(s,'_updating',False) or not s.config['schedule_enabled']
                    or any(t['status'] in ACTIVE for t in s.config['tasks'])):
                return 5
            plans = [r for r in self.current() if r['enabled']]
            def due(r):
                if r.get('queued'):
                    return 0
                return min(r['next'], r['sync']) if r['refresh'] > 0 else r['next']
            row = min(plans, key=due, default=None)
            now = time.time()
            if not row or due(row) > now:
                return min(30, due(row)-now) if row else 30
            export = bool(row.get('queued')) or row['next'] <= now
            refresh = row['refresh'] == -1 or (row['refresh'] > 0 and (
                row['sync'] <= now or row.get('queued') or row.get('refreshError')
                or (s.library or {}).get('excluded_shards')))
            self.running = row['id']
            self.stopping = False
        result = {}
        try:
            if refresh:
                self.refresh(row)
                result.update(refreshed=int(self.last_refresh[1] if self.last_refresh else time.time()), refreshError='')
            if export:
                with s.lock:
                    self.check(row)
                    self.export_epoch = s._library_epoch
                    self._hidden = s.config['hidden_sessions']
                job = self.export(row)
                if job and job.get('session_failed'):
                    raise ValueError('部分会话未导出，请查看任务记录。')
                if job and row['incremental']:
                    if not job.get('incremental') or not row.get('entry'):
                        raise ValueError('未能关联完整增量归档，请检查任务记录。')
                result.update(last=int(time.time()), message=job['detail'] if job else '没有新增消息', error=False)
        except Exception as exc:
            reason = str(exc)[:160] if isinstance(exc, ValueError) else '处理失败，请检查数据来源与导出目录。'
            if export:
                result.update(last=int(time.time()), message=reason, error=True)
            if refresh and 'refreshed' not in result:
                result['refreshError'] = reason
        finally:
            with s.lock:
                self.running = ''
                self.export_epoch = self._hidden = None
                self.stopping = False
                now = time.time()
                if export:
                    self.advance(row, now)
                if refresh and row['refresh'] > 0:
                    result['sync'] = next_interval(row['sync'], row['refresh'], now)
                row.update(result)
                if not s._closed:
                    s.save()
        return 0.1

    def wait(self, request):
        s = self.s
        with s.lock:
            job = next((t for t in s.config['tasks'] if t['id'] == request.get('job')), None)
        if not job:
            raise ValueError('任务未能启动，请检查当前数据来源。')
        while job['status'] in ACTIVE and not s._closed:
            self.signal.wait(0.5)
            self.signal.clear()
        if job['status'] != 'completed':
            raise ValueError(job.get('detail') or '任务未完成。')
        return job

    def refresh(self, row):
        with self.s.lock:
            self.check(row, refreshing=True)
            # Plans due together share the same successfully refreshed snapshot.
            if self.last_refresh:
                epoch, finished = self.last_refresh
                due = min(row['sync'], row['next']) if row['refresh'] > 0 else row['next']
                if (not row.get('queued') and due and due <= finished and epoch == self.s._library_epoch
                        and not self.s.library.get('excluded_shards')):
                    return
            request = self.s.reconnect()
            if request.get('job'):
                self.s._startup_reconnect_done = True
        self.wait(request)
        with self.s.lock:
            self.check(row)
            self.last_refresh = (self.s._library_epoch, time.time())

    def export(self, row):
        s = self.s
        if not row.get('entry'):
            return self.wait(s.export(dict(settings(row), scope=row['scope']), schedule=row))
        with s.lock:
            self.check(row)
            epoch, library = s._library_epoch, dict(s.library)
            saved = Path(row['entry'])
            output = s.config['export_dir']
        if not saved.is_file() or not saved.resolve().is_relative_to(Path(output).resolve()):
            raise ValueError('归档已移动或导出目录已更改，请恢复原位置或在编辑计划时选择重新建档。')

        def check():
            if s._closed or s._library_epoch != epoch or self.stopped(row['id']):
                raise ValueError('快照已变化或计划已暂停。')

        with s.read_archive(library) as archive:
            path = incremental.locate(saved.parent)
            plan = incremental.inspect(path, library, archive, check)
        with s.lock:
            self.check(row)
            check()
            if output != s.config['export_dir']:
                raise ValueError('导出目录已更改，请检查计划。')
            if (plan['entry'] != saved or plan['format'] != row['format'] or
                    {r['manifest']['session'] for r in plan['rows']} != set(row['sessions'])):
                raise ValueError('原归档的文件、格式或会话已变化，请编辑计划并选择重新建档。')
            if not incremental.selected(plan, 'after'):
                return None
            plan['epoch'] = epoch
            request = s._start_incremental(plan, 'after', schedule=row)
        return self.wait(request)
