"""MCP views of desktop features. No desktop writer, private paths or arbitrary RPC."""
from __future__ import annotations

import sqlite3
from contextlib import closing, contextmanager
from time import monotonic
from typing import Annotated, Any, Literal

from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from . import deliveries, discovery, discovery_knowledge, mcp_actions, mcp_annual, organizer, sharing
from .data import Archive as BaseArchive
from wx4.reader import Wx4Data

ID = Annotated[str, Field(min_length=1, max_length=256)]
IDs = Annotated[list[ID], Field(min_length=1, max_length=1000)]
Text = Annotated[str, Field(max_length=200)]
Rev = Annotated[str, Field(min_length=1, max_length=64)]
Offset = Annotated[int, Field(ge=0, le=2**31-1)]
Size = Annotated[int, Field(ge=1, le=50)]
Entries = Annotated[dict[ID, IDs], Field(min_length=1, max_length=1000)]
REQUEST = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)


def permissions(saved):
    from .service import session_scope
    scope = session_scope(saved['library'])
    hidden = saved.get('hidden_sessions') or {}
    if not scope or not isinstance(hidden, dict) or not isinstance(hidden.get(scope, []), list):
        raise ToolError('无法核对当前账号的隐藏列表。')
    return dict(scope=scope, hidden=sorted({Wx4Data.msg_table_for(uid) for uid in hidden.get(scope, []) if isinstance(uid, str)}),
                annual=saved.get('annual_enabled') is True, group_annual=saved.get('group_annual_enabled') is True,
                tracking=scope in (saved.get('contact_tracking') or ()))


class Archive(BaseArchive):
    """Apply visibility to old tools, index builds and new tools alike, including local-msg aliases."""
    def __init__(self, library, **kwargs):
        self.hidden = frozenset(library['hidden'])
        super().__init__(library, **kwargs)

    def visible(self, uid):
        return not self.hidden or Wx4Data.msg_table_for(uid) not in self.hidden

    def sessions(self):
        return [row for row in super().sessions() if self.visible(row['username'])]


def page(rows, offset, limit):
    end = offset + limit
    return dict(items=rows[offset:end], total=len(rows), next_offset=end if end < len(rows) else None)


class View:
    """Only the account and sessions checked by the calling MCP connection."""
    def __init__(self, config, settings, library, archive, sessions, allowed):
        self.root, self.config_path = config.parent, config
        self.settings, self.library, self.archive = settings, library, archive
        self.scope, self.version = library['scope'], library['revision']
        self.sessions, self.allowed = sessions, allowed
        self.ids = {s['username'] for s in sessions}

    @contextmanager
    def _read_session(self, session, scope):
        if session not in self.ids:
            raise ValueError('请选择已授权的会话。')
        yield self.archive, self.scope

    def organized(self, changes):
        if self.settings['library'].get('backup_id'):
            raise ValueError('当前备份缺少账号标识，无法确认分组和联系人历史的归属。')
        path = self.root/'organizer'/self.scope/'groups.db'
        if not path.is_file() or (changes and not self.library['tracking']):
            return []
        with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True)) as db:
            db.execute('BEGIN')
            if changes:
                return organizer.read_changes(db, lambda uid: self.archive.visible(uid) and
                                              (not self.allowed or uid in self.ids))
            groups = organizer.read_groups(db, self.ids)
            return [g for g in groups if g['sessions'] or not (self.allowed or self.archive.hidden)]

    def jobs(self):
        for job in reversed(self.settings.get('tasks') or []):
            if job.get('kind') != 'export' or job.get('session_scope') != self.scope or job.get('demo'):
                continue
            if job.get('_backup_id') != self.settings['library'].get('backup_id'):
                continue
            ids = {row['session'] for row in job.get('session_progress', ())}
            if ids and 'added' in job and '_archive_sessions' not in job and (self.allowed or self.archive.hidden):
                continue   # Legacy incremental batches recorded only updated children.
            ids.update(job.get('_archive_sessions', ()))
            if job.get('session'):
                ids.add(job['session'])
            ids.update((job.get('_resume') or {}).get('args', {}).get('sessions', ()))
            # Do not expose titles, filenames or counts from mixed or unscoped tasks.
            if ids and (not ids <= self.ids or len(ids) < (job.get('session_total') or 1)):
                continue
            if not ids and (self.allowed or self.archive.hidden):
                continue
            yield job

    def job(self, key):
        job = next((j for j in self.jobs() if j['id'] == key), None)
        if not job:
            raise ValueError('任务不存在或超出当前授权范围。')
        return job

    def task_folder(self, key):
        return deliveries.completed_folder(self.job(key))

    def propose(self, action, **args):
        if self.allowed and action != 'export':
            raise ToolError('限定会话的客户端不能更改分组或控制批量任务。')
        if action == 'collections' and self.settings['library'].get('backup_id'):
            raise ToolError('当前备份缺少账号标识，无法确认分组归属。')
        payload = {k:v for k,v in args.items() if v is not None}
        try:
            return mcp_actions.submit(self.root, self.settings['library'], action, payload,
                                      expected=self.settings['_mcp_target'])
        except ValueError as exc:
            raise ToolError(str(exc)) from exc
        except (OSError, sqlite3.Error) as exc:
            raise ToolError('无法提交桌面请求，请检查 Moect 是否已打开。') from exc


def register(server, access, date_range, read_only):
    @server.tool(annotations=read_only)
    def annual_report(mode: Literal['personal','pair','group','timeline'], year: int, session_id: ID | None = None,
                      phrases: bool = False, revision: Rev | None = None) -> dict[str, Any]:
        """按北京时间读取已启用的个人、双人、群聊年报或群时间线。除个人外须指定会话。群原文短语默认关闭。"""
        with access(revision, [session_id] if session_id else None) as view:
            group = mode in ('group','timeline')
            if not view.library['group_annual' if group else 'annual']:
                raise ValueError('请先在插件页启用'+('群聊年报。' if group else '个人与双人年报。'))
            if group:
                from .plus_catalog import require_group
                grant = require_group(view.root)
            data = mcp_annual.report(view.archive, view.sessions, mode, year, session_id, phrases)
            if group:
                grant.require_group()
            return dict(data, revision=view.version)

    @server.tool(annotations=read_only)
    def list_local_models() -> dict[str, Any]:
        """仅列出本机 Ollama 的本地模型，不下载或调用云模型。"""
        try:
            return dict(models=discovery_knowledge.models())
        except ValueError as exc:
            raise ToolError(str(exc)) from exc

    @server.tool(annotations=read_only)
    def discover_messages(mode: Literal['text','media','semantic','ask'], query: Text = '',
                          session_ids: IDs | None = None, chat: Text = '', sender: Text = '',
                          kind: Literal['all','image','video','file','voice','emoji','link','text','quote','system','chatrecord'] = 'all',
                          start: Text | None = None, end: Text | None = None,
                          embedding: Text = '', model: Text = '',
                          cursor: Annotated[list[Rev], Field(min_length=4, max_length=4)] | None = None,
                          revision: Rev | None = None) -> dict[str, Any]:
        """全局搜索、媒体库、语义检索、知识库问答。chat 和 sender 分别按会话和发送人的名称或 ID 筛选。每页最多 30 条。
        text/media 用返回的 cursor 翻页，结果 id 可供选择性导出。semantic/ask 可选本机向量模型，
        ask 的 model 用于生成带来源的回答，省略模型只检索原文。日期按北京时间含首尾。
        """
        if (embedding and mode not in ('semantic','ask')) or (model and mode != 'ask'):
            raise ToolError('请在语义检索或知识库中选择相应模型。')
        dates = date_range(start, end)
        with access(revision, session_ids) as view:
            payload = dict(mode=mode, query=query, chat=chat, sender=sender, kind=kind, cursor=cursor, embedding=embedding, model=model)
            state = dict(scanned=0, done=0, revision=view.version)
            deadline = monotonic()+900
            def check():
                if monotonic() > deadline:
                    raise ValueError('检索超时，请缩小日期或会话范围。')
            data = discovery.query_snapshot(view, view.archive, view.library, payload, view.scope, state,
                                            check, view.sessions, dates)
            for hit in data['items']:
                hit.pop('media', None)
            return dict(data, revision=view.version)

    @server.tool(annotations=read_only)
    def list_group_members(session_id: ID, query: Text = '', offset: Offset = 0, limit: Size = 30,
                           revision: Rev | None = None) -> dict[str, Any]:
        """获取群成员和历史发言人。返回的 id 可用于导出时筛选成员。"""
        with access(revision, [session_id]) as view:
            members = discovery._members(view, dict(session=session_id))
            term = query.strip().casefold()
            rows = [m for m in members if term in (m['id']+' '+m['name']).casefold()]
            return dict(page(rows, offset, limit), revision=view.version)

    @server.tool(annotations=read_only)
    def list_collections(collection_id: ID | None = None, offset: Offset = 0, limit: Size = 30,
                         revision: Rev | None = None) -> dict[str, Any]:
        """分页列出会话分组及可见数量。指定 collection_id 时分页返回该组内的会话 ID。"""
        with access(revision) as view:
            groups = view.organized(False)
            if collection_id is None:
                rows = [dict(id=g['id'], name=g['name'], group_revision=g['revision'], count=len(g['sessions'])) for g in groups]
            else:
                group = next((g for g in groups if g['id'] == collection_id), None)
                if not group:
                    raise ValueError('分组不存在或超出授权范围。')
                rows = group['sessions']
            return dict(page(rows, offset, limit), revision=view.version)

    @server.tool(annotations=read_only)
    def contact_changes(offset: Offset = 0, limit: Size = 30, revision: Rev | None = None) -> dict[str, Any]:
        """读取用户在当前账号主动开启的联系人变化记录。本次未见不能证明对方删除了好友。"""
        with access(revision) as view:
            return dict(page(view.organized(True), offset, limit), enabled=view.library['tracking'], revision=view.version)

    @server.tool(annotations=read_only)
    def preview_redaction(session_id: ID, sender_ids: IDs | None = None, exclude_senders: bool = False,
                          selected_entries: IDs | None = None, start: Text | None = None, end: Text | None = None,
                          revision: Rev | None = None) -> dict[str, Any]:
        """按导出规则预览最多六条脱敏文本。可按日期、群成员和消息 entry_id 筛选。"""
        with access(revision, [session_id]) as view:
            rows = sharing.preview_sample(view, dict(session=session_id, sender_ids=sender_ids,
                exclude_senders=exclude_senders, selectedEntries=selected_entries, start=start, end=end))
            return dict(items=rows, revision=view.version)

    @server.tool(annotations=read_only)
    def list_exports(offset: Offset = 0, limit: Size = 30, revision: Rev | None = None) -> dict[str, Any]:
        """列出当前账号授权范围内的导出任务，不返回本机路径。"""
        fields = ('id','title','format','category','status','count','issue_count','receipt','session_total')
        with access(revision) as view:
            jobs = [{k:j[k] for k in fields if k in j} for j in view.jobs()]
            return dict(page(jobs, offset, limit), revision=view.version)

    @server.tool(annotations=read_only)
    def inspect_export(task_id: ID, action: Literal['issues','verify'] = 'issues', offset: Offset = 0,
                       revision: Rev | None = None) -> dict[str, Any]:
        """分页读取缺失附件明细或按原始清单校验归档。校验大文件可能耗时。仅接受 list_exports 的任务 ID。"""
        with access(revision) as view:
            job = view.job(task_id)
            if job.get('status') != 'completed':
                raise ValueError('任务尚未完成。')
            receipt = deliveries.Receipt(view, job)
            if action == 'verify':
                return dict(receipt.verify(view, lambda: None), revision=view.version)
            result = dict(items=[], total=0, unique=0)
            if job.get('issue_count'):
                result = receipt.issues(offset, ())
                for item in result['items']:
                    item.pop('identity', None)
            end = offset + len(result['items'])
            return dict(result, next_offset=end if end < result['total'] else None, revision=view.version)

    @server.tool(annotations=REQUEST)
    def request_export(session_ids: IDs, revision: Rev,
                       format: Literal['html','json','jsonl','txt','csv','md','xlsx','sqlite'] = 'html',
                       privacy_mode: bool = True, sender_ids: IDs | None = None, exclude_senders: bool = False,
                       entries: Entries | None = None, start: Text | None = None, end: Text | None = None) -> dict[str, Any]:
        """用户明确要求后向桌面发起导出，需用户确认。默认脱敏。日期 YYYY-MM-DD。
        entries 为每个会话 ID 到 entry_id 数组的映射。批量导出填写多个会话，成员筛选只用于单个群。
        """
        with access(revision, session_ids) as view:
            if entries is not None and entries.keys() != view.ids:
                raise ValueError('所选消息与会话不一致。')
        return view.propose('export', sessions=session_ids, format=format, privacy_mode=privacy_mode,
                            sender_ids=sender_ids, exclude_senders=exclude_senders, entries=entries, start=start, end=end)

    @server.tool(annotations=REQUEST)
    def request_collection_change(op: Literal['create','rename','add','remove','delete'], revision: Rev,
                                  collection_id: ID | None = None, group_revision: int | None = None,
                                  name: Text | None = None, session_ids: IDs | None = None) -> dict[str, Any]:
        """请求桌面确认更改分组。新建需名称和会话，已有分组需其 id 和 group_revision。删除仅移除分组。"""
        with access(revision, session_ids) as view:
            if op != 'create' and not any(g['id']==collection_id and g['revision']==group_revision for g in view.organized(False)):
                raise ValueError('分组已变化或不可用，请重新查询。')
        return view.propose('collections', op=op, id=collection_id, revision=group_revision, name=name, sessions=session_ids)

    @server.tool(annotations=REQUEST)
    def request_task_action(task_id: ID, action: Literal['pause','resume'], revision: Rev) -> dict[str, Any]:
        """请求桌面确认暂停或继续批量导出。是否可执行以 Moect 当前任务状态为准。"""
        with access(revision) as view:
            job = view.job(task_id)
            eligible = job.get('_resume') and (job['status'] in ('queued','running') if action == 'pause'
                else job['status'] in ('failed','interrupted') or job.get('session_failed'))
            if not eligible:
                raise ValueError('当前任务不能暂停或继续。')
        return view.propose('task_'+action, id=task_id)
