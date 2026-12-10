"""Read-only MCP server (stdio) for local Moect chat archives.

The desktop UI talks to the archive through a QWebChannel bridge. This module
exposes the same read-only archive to MCP clients over stdin/stdout, so agents
can list sessions and search messages without a GUI, without network access and
without writing to the WeChat databases.

Run: python mcp_server.py [--data-dir PATH] [--archive PATH]
"""
import argparse
import json
import sys
from contextlib import closing
from datetime import datetime
from pathlib import Path

from core.data import Archive, validate_root
from core.demo import DemoArchive
from core.paths import app_data_root
from core.service import options_from
from core.version import VERSION
from wx4 import WECHAT_TIME_ZONE

PROTOCOL_VERSIONS = ('2024-11-05', '2025-03-26', '2025-06-18')
LATEST_PROTOCOL = '2025-06-18'
SEARCH_KINDS = ('all', 'text', 'image', 'voice', 'video', 'file', 'link', 'system')
TEXT_LIMIT = 2000

TOOLS = [
    {'name': 'moect_status',
     'description': '报告 Moect 当前关联的聊天库、账号、会话数量与只读状态。',
     'inputSchema': {'type': 'object', 'properties': {}, 'additionalProperties': False}},
    {'name': 'moect_list_sessions',
     'description': '列出会话（好友与群聊）。可按名称、群名或 wxid 过滤；不提供 query 时按最近活跃排序。',
     'inputSchema': {'type': 'object', 'properties': {
         'query': {'type': 'string', 'description': '匹配会话显示名或 wxid 的关键词'},
         'limit': {'type': 'integer', 'minimum': 1, 'maximum': 200, 'description': '默认 50'}},
         'additionalProperties': False}},
    {'name': 'moect_search_messages',
     'description': '在指定会话或整个聊天库中搜索消息正文与发送者，可按北京时间起止日期及消息类型过滤。结果按时间倒序，cursor 可传给 moect_get_messages 查看上下文。全库搜索必须提供 query 或日期范围。',
     'inputSchema': {'type': 'object', 'properties': {
         'session': {'type': 'string', 'description': '会话 username（来自 moect_list_sessions）；省略则搜索整个聊天库'},
         'query': {'type': 'string', 'description': '关键词，最长 200 字符，不区分大小写'},
         'start': {'type': 'string', 'description': '起始日期 YYYY-MM-DD（北京时间，含当天）'},
         'end': {'type': 'string', 'description': '结束日期 YYYY-MM-DD（北京时间，含当天）'},
         'kind': {'type': 'string', 'enum': list(SEARCH_KINDS), 'description': '默认 all'},
         'limit': {'type': 'integer', 'minimum': 1, 'maximum': 100, 'description': '默认 20'},
         'before': {'type': 'array', 'items': {'type': 'number'}, 'minItems': 3, 'maxItems': 3,
                    'description': '翻页游标 [create_time, shard, local_id]，仅用于单个会话'}},
         'additionalProperties': False}},
    {'name': 'moect_get_messages',
     'description': '读取指定会话中某条消息之前（更早）的一页消息，用于查看搜索结果前后的上下文。省略 before 时返回最近一页。',
     'inputSchema': {'type': 'object', 'properties': {
         'session': {'type': 'string', 'description': '会话 username'},
         'before': {'type': 'array', 'items': {'type': 'number'}, 'minItems': 3, 'maxItems': 3,
                    'description': '游标 [create_time, shard, local_id]'},
         'start': {'type': 'string', 'description': '起始日期 YYYY-MM-DD（北京时间）'},
         'end': {'type': 'string', 'description': '结束日期 YYYY-MM-DD（北京时间）'},
         'kind': {'type': 'string', 'enum': list(SEARCH_KINDS), 'description': '默认 all'},
         'query': {'type': 'string', 'description': '在结果内再按关键词过滤'},
         'limit': {'type': 'integer', 'minimum': 1, 'maximum': 100, 'description': '默认 30'}},
         'required': ['session'], 'additionalProperties': False}},
]


class ToolError(ValueError):
    """A caller-correctable error; reported to the client without a traceback."""


def _bounded(value, default, maximum):
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, int):
        raise ToolError('limit 必须是整数')
    return max(1, min(value, maximum))


def _cursor(value):
    if value is None:
        return None
    if not isinstance(value, list) or len(value) != 3 or not all(
            isinstance(item, (int, float)) and not isinstance(item, bool) for item in value):
        raise ToolError('游标必须是 [create_time, shard, local_id]')
    return value


def _date(value):
    if value is None or value == '':
        return None
    if not isinstance(value, str):
        raise ToolError('日期必须是 YYYY-MM-DD')
    return value


def _time(ts):
    try:
        return datetime.fromtimestamp(ts, WECHAT_TIME_ZONE).strftime('%Y-%m-%d %H:%M:%S')
    except (ValueError, OverflowError, OSError, TypeError):
        return ''


def _text(value, limit=TEXT_LIMIT):
    value = value if isinstance(value, str) else ''
    return value if len(value) <= limit else value[:limit] + '…'


def _brief(msg):
    return {'time': msg.get('time_str') or '',
            'sender': msg.get('sender') or '',
            'text': _text(msg.get('text')),
            'type': msg.get('type_name') or '',
            'session': msg.get('session') or '',
            'local_id': msg.get('local_id'),
            'server_id': msg.get('server_id') or '',
            'cursor': msg.get('_cursor')}


class QueryService:
    """Resolve the configured library once and serve bounded read-only queries."""

    def __init__(self, data_dir=None, archive_path=None):
        self.data_dir = Path(data_dir) if data_dir else app_data_root()
        self.archive_path = Path(archive_path) if archive_path else None
        self.library = None
        self._archive = None
        self._sessions = None

    def library_info(self):
        if self.library is None:
            if self.archive_path is not None:
                root = validate_root(self.archive_path)
                self.library = {'root': root, 'wxid': '', 'name': Path(root).name or '本地归档'}
            else:
                config_path = self.data_dir / 'config.json'
                if not config_path.is_file():
                    raise ToolError('未找到 Moect 配置：' + str(config_path)
                                    + '。请先启动 Moect 连接微信或打开备份，或使用 --archive 指定已解密备份。')
                try:
                    saved = json.loads(config_path.read_text(encoding='utf-8'))
                except (OSError, ValueError) as error:
                    raise ToolError('无法读取 Moect 配置：' + str(error)) from error
                library = saved.get('library') if isinstance(saved, dict) else None
                if not isinstance(library, dict) or not any(
                        isinstance(library.get(key), str) for key in ('root', 'account_dir')):
                    raise ToolError('Moect 尚未连接微信或打开备份，请先在桌面端完成一次连接。')
                self.library = library
        return self.library

    def archive(self):
        if self._archive is None:
            library = self.library_info()
            if library.get('demo'):
                self._archive = DemoArchive()
            else:
                self._archive = Archive(library, cache_root=self.data_dir)
        return self._archive

    def close(self):
        if self._archive is not None and not isinstance(self._archive, DemoArchive):
            self._archive.close()
        self._archive = None

    def sessions(self):
        if self._sessions is None:
            self._sessions = [row for row in self.archive().sessions()
                              if isinstance(row.get('username'), str) and row['username']]
        return self._sessions

    def status(self):
        library = self.library_info()
        rows = self.sessions()
        return {'read_only': True, 'network': 'disabled',
                'library': {'name': library.get('name') or Path(library.get('root') or '').name,
                            'root': library.get('root') or '',
                            'wxid': library.get('wxid') or '',
                            'demo': bool(library.get('demo'))},
                'session_count': len(rows),
                'version': VERSION}

    def list_sessions(self, arguments):
        query = str(arguments.get('query') or '').strip().casefold()
        limit = _bounded(arguments.get('limit'), 50, 200)
        rows = self.sessions()
        if query:
            rows = [row for row in rows
                    if query in str(row.get('display') or '').casefold()
                    or query in str(row.get('username') or '').casefold()]
        selected = rows[:limit]
        return {'total': len(rows),
                'sessions': [{'username': row['username'],
                              'name': row.get('display') or row['username'],
                              'is_group': bool(row.get('is_group')),
                              'last_time': _time(row.get('last_time') or row.get('sort_time')),
                              'summary': _text(row.get('summary'), 120)} for row in selected]}

    def _options(self, arguments):
        kind = arguments.get('kind') or 'all'
        if kind not in SEARCH_KINDS:
            raise ToolError('消息类型只支持：' + '、'.join(SEARCH_KINDS))
        return options_from({'query': str(arguments.get('query') or ''),
                             'kind': kind,
                             'start': _date(arguments.get('start')),
                             'end': _date(arguments.get('end'))})

    def _known(self, session):
        if not isinstance(session, str) or not session:
            raise ToolError('session 必须是会话 username')
        if not any(row['username'] == session for row in self.sessions()):
            raise ToolError('会话不存在：' + session)

    def search(self, arguments):
        session = arguments.get('session') or ''
        options = self._options(arguments)
        limit = _bounded(arguments.get('limit'), 20, 100)
        before = _cursor(arguments.get('before'))
        if session:
            self._known(session)
            targets = [session]
        else:
            if before is not None:
                raise ToolError('before 游标只能与单个会话一起使用')
            if not options.get('query').strip() and not options.get('start') and not options.get('end'):
                raise ToolError('全库搜索请提供 query 或 start/end 日期范围')
            targets = [row['username'] for row in self.sessions()]
        results = []
        scanned = 0
        archive = self.archive()
        for name in targets:
            scanned += 1
            with closing(archive.messages(name, options, descending=True,
                                          before=before if name == session else None)) as messages:
                for msg in messages:
                    results.append(_brief(msg))
                    if len(results) >= limit:
                        return {'results': results, 'more': True, 'scanned_sessions': scanned}
        return {'results': results, 'more': False, 'scanned_sessions': scanned}

    def messages(self, arguments):
        session = arguments.get('session') or ''
        self._known(session)
        options = self._options(arguments)
        limit = _bounded(arguments.get('limit'), 30, 100)
        page = self.archive().page(session, options, before=_cursor(arguments.get('before')), limit=limit)
        return {'messages': [_brief(msg) for msg in page['messages']],
                'more': page['more'], 'next_before': page.get('cursor')}

    def call(self, name, arguments):
        if not isinstance(arguments, dict):
            raise ToolError('arguments 必须是 JSON 对象')
        handlers = {'moect_status': lambda: self.status(),
                    'moect_list_sessions': lambda: self.list_sessions(arguments),
                    'moect_search_messages': lambda: self.search(arguments),
                    'moect_get_messages': lambda: self.messages(arguments)}
        if name not in handlers:
            raise ToolError('未知工具：' + str(name) + '。可用：' + '、'.join(handlers))
        return handlers[name]()


def respond(service, message):
    """Return the JSON-RPC response for one client message, or None for notifications."""
    if not isinstance(message, dict) or not isinstance(message.get('method'), str):
        return {'jsonrpc': '2.0', 'id': None,
                'error': {'code': -32600, 'message': '无效的 JSON-RPC 请求'}}
    method = message['method']
    params = message.get('params')
    if 'id' not in message:
        return None
    request_id = message.get('id')
    try:
        if method == 'initialize':
            asked = params.get('protocolVersion') if isinstance(params, dict) else None
            return {'jsonrpc': '2.0', 'id': request_id, 'result': {
                'protocolVersion': asked if asked in PROTOCOL_VERSIONS else LATEST_PROTOCOL,
                'capabilities': {'tools': {'listChanged': False}},
                'serverInfo': {'name': 'moect-mcp', 'version': VERSION},
                'instructions': '只读查询本机 Moect 归档。先用 moect_list_sessions 找会话，再用 moect_search_messages 搜索。'}}
        if method == 'ping':
            return {'jsonrpc': '2.0', 'id': request_id, 'result': {}}
        if method == 'tools/list':
            return {'jsonrpc': '2.0', 'id': request_id, 'result': {'tools': TOOLS}}
        if method == 'tools/call':
            if not isinstance(params, dict) or not isinstance(params.get('name'), str):
                return {'jsonrpc': '2.0', 'id': request_id,
                        'error': {'code': -32602, 'message': 'tools/call 缺少工具名'}}
            try:
                result = service.call(params['name'], params.get('arguments') or {})
            except Exception as error:
                return {'jsonrpc': '2.0', 'id': request_id, 'result': {
                    'content': [{'type': 'text', 'text': str(error)[:500] or '查询失败'}],
                    'isError': True}}
            return {'jsonrpc': '2.0', 'id': request_id, 'result': {
                'content': [{'type': 'text', 'text': json.dumps(result, ensure_ascii=False)}]}}
        return {'jsonrpc': '2.0', 'id': request_id,
                'error': {'code': -32601, 'message': '不支持的方法：' + method}}
    except Exception as error:
        return {'jsonrpc': '2.0', 'id': request_id,
                'error': {'code': -32603, 'message': str(error)[:300] or '内部错误'}}


def serve(service, reader, writer, verbose=False):
    for line in reader:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except ValueError:
            response = {'jsonrpc': '2.0', 'id': None,
                        'error': {'code': -32700, 'message': '无法解析 JSON'}}
        else:
            response = respond(service, message)
        if response is None:
            continue
        writer.write(json.dumps(response, ensure_ascii=False) + '\n')
        writer.flush()
        if verbose:
            print('mcp:', message.get('method') if isinstance(message, dict) else '?',
                  file=sys.stderr, flush=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description='Moect 只读 MCP 查询服务（stdio）')
    parser.add_argument('--data-dir', help='Moect 用户数据目录，默认 %%LOCALAPPDATA%%\\Moect')
    parser.add_argument('--archive', help='已解密备份目录，覆盖配置中的聊天库')
    parser.add_argument('--verbose', action='store_true', help='把请求日志写到 stderr')
    args = parser.parse_args(argv)
    for stream in (sys.stdin, sys.stdout):
        try:
            stream.reconfigure(encoding='utf-8')
        except (AttributeError, ValueError):
            pass
    service = QueryService(data_dir=args.data_dir, archive_path=args.archive)
    try:
        serve(service, sys.stdin, sys.stdout, verbose=args.verbose)
    finally:
        service.close()
    return 0


if __name__ == '__main__':
    sys.exit(main())
