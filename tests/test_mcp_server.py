"""MCP stdio query surface. Synthetic archive only; never opens a real account."""
import json
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

import mcp_server
from tests.test_core import fixture, SESSION
from wx4 import WECHAT_TIME_ZONE

ROOT = Path(__file__).parent.parent


def call(service, name, arguments=None):
    return mcp_server.respond(service, {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',
                                        'params': {'name': name, 'arguments': arguments or {}}})


def result(response):
    assert 'result' in response, response
    assert not response['result'].get('isError'), response['result']['content'][0]['text']
    return json.loads(response['result']['content'][0]['text'])


class McpServerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.library = fixture(self.root / 'db', count=40)
        self.service = mcp_server.QueryService(archive_path=self.library['root'])
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(self.service.close)

    def test_initialize_negotiates_protocol_and_advertises_only_tools(self):
        response = mcp_server.respond(self.service, {'jsonrpc': '2.0', 'id': 7, 'method': 'initialize',
                                                    'params': {'protocolVersion': '2024-11-05'}})
        self.assertEqual(response['id'], 7)
        self.assertEqual(response['result']['protocolVersion'], '2024-11-05')
        self.assertEqual(response['result']['capabilities'], {'tools': {'listChanged': False}})
        unknown = mcp_server.respond(self.service, {'jsonrpc': '2.0', 'id': 8, 'method': 'initialize',
                                                    'params': {'protocolVersion': '1999-01-01'}})
        self.assertEqual(unknown['result']['protocolVersion'], mcp_server.LATEST_PROTOCOL)
        listed = mcp_server.respond(self.service, {'jsonrpc': '2.0', 'id': 9, 'method': 'tools/list'})
        names = [tool['name'] for tool in listed['result']['tools']]
        self.assertEqual(names, ['moect_status', 'moect_list_sessions',
                                 'moect_search_messages', 'moect_get_messages'])
        for tool in listed['result']['tools']:
            self.assertEqual(tool['inputSchema']['type'], 'object')
        self.assertIsNone(mcp_server.respond(self.service, {'jsonrpc': '2.0', 'method': 'notifications/initialized'}))

    def test_status_reports_read_only_library_without_writing(self):
        data = result(call(self.service, 'moect_status'))
        self.assertTrue(data['read_only'])
        self.assertEqual(data['session_count'], 1)
        self.assertEqual(data['library']['root'], str(Path(self.library['root']).resolve()))
        self.assertFalse((self.root / 'config.json').exists())
        self.assertFalse((self.root / 'app' / 'config.json').exists())

    def test_session_filter_matches_display_name_and_wxid(self):
        data = result(call(self.service, 'moect_list_sessions', {'query': '测试'}))
        self.assertEqual(data['total'], 1)
        self.assertEqual(data['sessions'][0]['username'], SESSION)
        self.assertEqual(data['sessions'][0]['name'], '测试群')
        by_id = result(call(self.service, 'moect_list_sessions', {'query': SESSION.upper()}))
        self.assertEqual([row['username'] for row in by_id['sessions']], [SESSION])
        empty = result(call(self.service, 'moect_list_sessions', {'query': '不存在的会话'}))
        self.assertEqual(empty, {'total': 0, 'sessions': []})

    def test_search_decodes_compressed_body_and_returns_a_paging_cursor(self):
        data = result(call(self.service, 'moect_search_messages',
                           {'session': SESSION, 'query': '压缩关键词'}))
        self.assertEqual(len(data['results']), 1)
        hit = data['results'][0]
        self.assertEqual(hit['text'], '压缩关键词')
        self.assertEqual(hit['sender'], '我')
        self.assertEqual(hit['type'], '文本')
        self.assertEqual(len(hit['cursor']), 3)
        self.assertFalse(data['more'])
        self.assertEqual(data['scanned_sessions'], 1)

    def test_date_range_and_limit_are_inclusive_and_bounded(self):
        first = datetime.fromtimestamp(1800000000, WECHAT_TIME_ZONE).date()
        all_rows = result(call(self.service, 'moect_search_messages',
                               {'session': SESSION, 'query': 'message', 'limit': 100}))
        self.assertEqual(len(all_rows['results']), 37)
        self.assertEqual(all_rows['results'][0]['text'], 'message 39')
        self.assertEqual(all_rows['results'][-1]['text'], 'message 0')
        earliest = first.isoformat()
        before = (first.replace(day=first.day - 1)).isoformat() if first.day > 1 else '2026-12-31'
        self.assertEqual(result(call(self.service, 'moect_search_messages',
                                     {'session': SESSION, 'query': 'message', 'end': before}))['results'], [])
        bounded = result(call(self.service, 'moect_search_messages',
                              {'session': SESSION, 'query': 'message', 'start': earliest, 'limit': 5}))
        self.assertEqual(len(bounded['results']), 5)
        self.assertTrue(bounded['more'])
        self.assertEqual(bounded['results'][0]['text'], 'message 39')

    def test_get_messages_walks_backwards_from_a_cursor(self):
        hit = result(call(self.service, 'moect_search_messages',
                          {'session': SESSION, 'query': 'message 20'}))['results'][0]
        page = result(call(self.service, 'moect_get_messages',
                           {'session': SESSION, 'before': hit['cursor'], 'limit': 3}))
        self.assertEqual([row['text'] for row in page['messages']], ['message 18', 'message 17', 'message 19'])
        self.assertTrue(page['more'])
        self.assertEqual(len(page['next_before']), 3)
        latest = result(call(self.service, 'moect_get_messages', {'session': SESSION, 'limit': 2}))
        self.assertEqual([row['text'] for row in latest['messages']], ['message 37', 'message 39'])
        self.assertTrue(latest['more'])

    def test_global_search_needs_a_query_and_reports_tool_errors(self):
        rejected = call(self.service, 'moect_search_messages', {})
        self.assertTrue(rejected['result']['isError'])
        self.assertIn('query', rejected['result']['content'][0]['text'])
        found = result(call(self.service, 'moect_search_messages', {'query': 'message 7'}))
        self.assertEqual([row['text'] for row in found['results']], ['message 7'])
        self.assertEqual(found['results'][0]['session'], SESSION)
        unknown = call(self.service, 'moect_missing', {})
        self.assertTrue(unknown['result']['isError'])
        bad_kind = call(self.service, 'moect_search_messages', {'session': SESSION, 'kind': 'voice2'})
        self.assertTrue(bad_kind['result']['isError'])
        bad_session = call(self.service, 'moect_get_messages', {'session': 'missing@chatroom'})
        self.assertTrue(bad_session['result']['isError'])
        self.assertEqual(mcp_server.respond(self.service, {'jsonrpc': '2.0', 'id': 2, 'method': 'unknown/method'})
                         ['error']['code'], -32601)

    def test_stdio_round_trip_serves_lines_and_keeps_stdout_clean(self):
        requests = [
            {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': mcp_server.LATEST_PROTOCOL}},
            {'jsonrpc': '2.0', 'method': 'notifications/initialized'},
            {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list'},
            {'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call',
             'params': {'name': 'moect_search_messages',
                        'arguments': {'session': SESSION, 'query': '压缩关键词'}}},
        ]
        payload = '\n'.join(json.dumps(item) for item in requests) + '\n'
        completed = subprocess.run(
            [sys.executable, 'mcp_server.py', '--archive', str(self.library['root']),
             '--data-dir', str(self.root / 'app')],
            input=payload, capture_output=True, text=True, encoding='utf-8', timeout=120, cwd=ROOT)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        lines = [json.loads(line) for line in completed.stdout.splitlines() if line.strip()]
        self.assertEqual([line['id'] for line in lines], [1, 2, 3])
        self.assertEqual(lines[0]['result']['serverInfo']['name'], 'moect-mcp')
        self.assertIn('moect_search_messages', [tool['name'] for tool in lines[1]['result']['tools']])
        hit = json.loads(lines[2]['result']['content'][0]['text'])['results'][0]
        self.assertEqual(hit['text'], '压缩关键词')
        self.assertFalse((self.root / 'app' / 'config.json').exists())


if __name__ == '__main__':
    unittest.main()
