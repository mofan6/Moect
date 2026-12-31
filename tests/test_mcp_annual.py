"""Synthetic read-only MCP reports. No desktop service or personal data required."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from core import annual, mcp_annual
from core.data import Archive
from tests.test_annual import SESSION, USER, Wx4Data, start, synthetic_library


class MCPAnnualTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        library = synthetic_library(self.root/'db')
        events = [(10000, '“同事”邀请“朋友”加入了群聊'), (10000, '“同事”退出了群聊'),
                  (10000, '“同事”撤回了一条消息'), (10002, '“同事”拍了拍“朋友”')]
        events.extend((10000, f'你修改群名为“新群名{i}”') for i in range(25))
        events.extend([(1, '示例聚会短语')] * 6)
        with closing(sqlite3.connect(self.root/'db/message/message_1.db')) as db, db:
            sql = f'INSERT INTO {Wx4Data.msg_table_for(SESSION)} VALUES (?,?,?,?,?,?,?,NULL,NULL)'
            db.executemany(sql, [(i,str(i),kind,i,i%2+1,start(2024)+i,text)
                                 for i,(kind,text) in enumerate(events,100)])
            db.execute(sql, (200,'200',10000,200,1,start(2025),'你修改群名为“次年第一天”'))
        self.before = {p:p.read_bytes() for p in self.root.rglob('*.db')}
        self.archive = self.enterContext(closing(Archive(library, cache_root=self.root/'cache')))
        self.rows = {s['username']:s for s in self.archive.sessions()}
        self.allowed = [self.rows[uid] for uid in ('friend', SESSION)]
        forbidden = AssertionError('report must stay within authorized rows and skip rendering/media')
        for obj, method in ((self.archive,'sessions'), (self.archive.avatars,'blob')):
            self.enterContext(patch.object(obj,method,side_effect=forbidden))
        for name in ('core.annual_group._assets','core.group_report.render.render_html','socket.create_connection'):
            self.enterContext(patch(name,side_effect=forbidden))

    def tearDown(self):
        self.assertEqual(self.before, {p:p.read_bytes() for p in self.root.rglob('*.db')})

    def call(self, mode, uid=None, year=2024, phrases=False, sessions=None):
        rows = self.allowed if sessions is None else sessions
        data = mcp_annual.report(self.archive, rows, mode, year, uid, phrases)
        encoded = json.dumps(data, ensure_ascii=False, allow_nan=False)
        for private in (SESSION, USER, 'hidden', 'excluded', 'quoted body', 'private media metadata',
                        'data:image/', '"username"', '"user"', '"pages"'):
            self.assertNotIn(private, encoded)
        return data

    def test_personal_and_pair_share_year_boundaries_and_filter_unauthorized_sessions(self):
        alias = dict(self.rows[SESSION], username='local-msg:'+Wx4Data.msg_table_for(SESSION)[4:])
        rows = [alias, *self.allowed, *(self.rows[k] for k in (USER, 'filehelper', 'gh_publisher'))]
        personal = self.call('personal', sessions=rows)
        self.assertEqual((personal['total'],personal['friends'],personal['groups']), (10,1,1))
        self.assertEqual(self.call('personal', sessions=[])['total'], 0)
        self.assertEqual(self.call('personal', sessions=self.allowed[:1])['total'], 3)
        pair = self.call('pair', 'friend')
        self.assertEqual((pair['total'],pair['activeDays'],pair['timeZone']), (3,2,'UTC+08:00'))
        self.assertEqual(pair['last'], '2024-12-31 23:59')
        self.assertEqual(pair['pair']['mutualDays'], 1)
        self.assertEqual(self.call('pair','friend',year=2021)['total'], 0)

    def test_phrases_are_opt_in_and_only_available_for_group_reports(self):
        group = self.call('group', SESSION)
        self.assertEqual((group['total'],group['overview']['people']), (7,2))
        self.assertNotIn('示例聚会短语', str(group))
        explicit = self.call('group', SESSION, phrases=True)
        self.assertIn(dict(text='示例聚会短语',value=6), explicit['commonPhrases'])
        timeline = self.call('timeline', SESSION, phrases=True)
        self.assertEqual(timeline['eventTotals'], group['eventTotals'])
        self.assertEqual(timeline['timeline']['2024-01-01'], dict(rename=25,join=1,leave=1,revoke=1,pat=1))
        self.assertEqual(len(timeline['renames']), 20)
        self.assertTrue(timeline['renamesTruncated'])
        self.assertEqual(timeline['renames'][-1]['name'], '新群名24')
        self.assertNotIn('示例聚会短语', str(timeline))
        following = self.call('timeline', SESSION, year=2025)
        self.assertEqual((following['total'],following['hasEvents']), (0,True))
        self.assertEqual(following['timeline'], {'2025-01-01':{'rename':1}})

    def test_invalid_scope_mode_or_timeout_never_reads_messages(self):
        with patch.object(self.archive,'messages',side_effect=AssertionError('unexpected scan')):
            for mode, uid in [('pair',SESSION), ('timeline','friend'), ('group',None),
                              ('pair','hidden'), ('personal','hidden'), ('bad',None)]:
                with self.subTest(mode=mode,uid=uid), self.assertRaises(ValueError):
                    self.call(mode, uid)
            with self.assertRaises(ValueError):
                self.call('personal', year=annual.END_YEAR)
            with self.assertRaises(ValueError):
                self.call('group', SESSION, phrases=1)
            with patch.object(annual,'READ_TIMEOUT',0), self.assertRaisesRegex(ValueError,'超时'):
                self.call('personal')
