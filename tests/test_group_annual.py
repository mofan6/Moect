"""Group recap integration and the additional wrapped metrics on fictional data."""
import json
import shutil
import sqlite3
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path

from core import annual, annual_stats
from core.group_report import events, stats
from core.service import Service
from core.plugin_access import Offer, GROUP_REPORT
from tests.test_annual import SESSION, Wx4Data, start, synthetic_library


ROOT = Path(__file__).resolve().parents[1]


class GroupAnnualTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        svc = self.svc = Service(ROOT/'ui', self.root/'state')
        self.addCleanup(svc.shutdown)
        svc.plugins.access._server_clock = time.time(), time.time(), time.monotonic()
        svc.plugins.access.offer = Offer(1, int(time.time()) + 3600, frozenset([GROUP_REPORT]))
        svc.library = svc.config['library'] = synthetic_library(self.root/'db')
        svc.config['export_dir'] = str(self.root/'out')
        self.scope = svc.state()['session_scope']
        svc.sessions()
        self.request = dict(mode='group', session=SESSION, scope=self.scope, year=2024)

    def add(self, rows, year=2024, session=SESSION):
        with closing(sqlite3.connect(self.root/'db/message/message_1.db')) as db, db:
            db.executemany(f'INSERT INTO "{Wx4Data.msg_table_for(session)}" VALUES (?,?,?,?,?,?,?,NULL,NULL)',
                           [(i, str(i), kind, i, sender, start(year)+i, text)
                            for i, (kind, sender, text) in enumerate(rows, 500)])

    def test_offer_expiry_preserves_choices_files_and_personal_reports(self):
        svc = self.svc
        svc.settings(dict(group_annual_enabled=True,annual_enabled=True))
        current = svc.call('annual_report', self.request)
        export = dict(scope=self.scope, reportId=current['reportId'])
        saved = svc.call('annual_export', export)
        path = self.root/'out'/saved['name']
        content = path.read_bytes()
        person = svc.call('annual_report', dict(self.request,mode='personal'))
        svc.plugins.access.offer = Offer(1, int(time.time()), frozenset([GROUP_REPORT]))
        self.assertFalse(svc.state()['group_annual_enabled'])
        self.assertTrue(svc.config['group_annual_enabled'])
        self.assertNotIn('groups',svc.call('annual_options',dict(scope=self.scope)))
        with self.assertRaisesRegex(ValueError,'激活'):
            svc.settings(dict(group_annual_enabled=True))
        for action,params in [('annual_report',self.request),('annual_export',export)]:
            with self.assertRaisesRegex(ValueError,'激活'):
                svc.call(action,params)
        self.assertEqual(path.read_bytes(),content)
        self.assertTrue(svc.call('annual_export',dict(scope=self.scope,reportId=person['reportId'])))
        svc.plugins.access.offer = Offer(1, int(time.time()) + 10, frozenset([GROUP_REPORT]))
        self.assertTrue(svc.state()['group_annual_enabled'])

    def test_independent_switch_visibility_and_stale_report(self):
        svc = self.svc
        with self.assertRaisesRegex(ValueError, '启用群聊年报'):
            svc.call('annual_report', self.request)
        svc.settings(dict(group_annual_enabled=True))
        choices = svc.call('annual_options', dict(scope=self.scope))
        self.assertEqual(choices['friends'], [])
        self.assertEqual(choices['years'], [2024, 2021])
        self.assertEqual([g['username'] for g in choices['groups']], [SESSION])
        with self.assertRaisesRegex(ValueError, '未隐藏的群聊'):
            svc.call('annual_report', dict(self.request, session='friend'))
        with self.assertRaisesRegex(ValueError, '启用个人与双人年报'):
            svc.call('annual_report', dict(self.request, mode='personal'))
        current = svc.call('annual_report', self.request)
        export = dict(scope=self.scope, reportId=current['reportId'])
        with self.assertRaisesRegex(ValueError, '仅支持 HTML'):
            svc.call('annual_save', export)
        svc.settings(dict(group_annual_enabled=False))
        svc.settings(dict(group_annual_enabled=True))
        with self.assertRaisesRegex(ValueError, '失效'):
            svc.call('annual_export', export)
        svc.call('set_sessions_hidden', dict(scope=self.scope, hidden=True, sessions=[SESSION]))
        self.assertEqual(svc.call('annual_options', dict(scope=self.scope))['groups'], [])
        with self.assertRaisesRegex(ValueError, '未隐藏的群聊'):
            svc.call('annual_report', self.request)

    def test_event_history_and_escaped_offline_export(self):
        svc = self.svc
        self.add([(10000, 2, '“同事”修改群名为“春日群”'),
                  (10000, 2, '你修改群名为“好天气”'),
                  (10000, 2, '“同事”邀请“朋友”加入了群聊'),
                  (10000, 2, '“同事”退出了群聊'),
                  (10000, 2, '“同事”撤回了一条消息'),
                  (10002, 2, '“同事”拍了拍“朋友”')] +
                 [(1, i%2 + 1, ('私有短语</script><img>', '周末碰面', '老地方')[i%3]) for i in range(18)])
        svc.settings(dict(group_annual_enabled=True))
        report = svc.call('annual_report', self.request)
        self.assertEqual(report['total'], 19)
        self.assertTrue(report['hasEvents'])
        escaped = '私有短语&lt;/script&gt;&lt;img&gt;'
        self.assertIn(escaped, report['pages'])
        for name in ('春日群', '好天气', '入群通知', '离群通知', '拍一拍', '撤回', 'nav-history'):
            self.assertIn(name, report['pages'])
        report['pages'] = '不可信前端数据'
        shutil.copytree(ROOT/'frontend'/'src'/'annual', self.root/'ui-qce'/'annual')
        svc.assets = self.root/'ui'
        result = svc.call('annual_export', dict(scope=self.scope, reportId=report['reportId']))
        self.assertEqual(result['name'], '2024年群聊年报 - 测试群.html')
        task = svc.state()['tasks'][0]
        self.assertEqual(task['category'], 'annual')
        page = svc.task_file(task['id']).read_text(encoding='utf-8')
        raw = page.split('<script type="application/json" id="data">')[1].split('</script>')[0]
        self.assertNotIn('<', raw)
        data = json.loads(raw)
        self.assertEqual(data['report']['total'], 19)
        self.assertIn(escaped, data['report']['pages'])
        for secret in ('不可信前端数据', 'wxid_', SESSION, '<img>', '</script>'):
            self.assertNotIn(secret, str(data))

    def test_single_common_phrase_and_no_empty_chapter(self):
        self.svc.settings(dict(group_annual_enabled=True))
        self.add([(1, 2, '围炉煮茶')] * 5)
        report = self.svc.call('annual_report', self.request)
        self.assertIn('围炉煮茶', report['pages'])
        sparse = self.svc.call('annual_report', dict(self.request, year=2021))
        self.assertNotIn('pg-phrases', sparse['pages'])

    def test_event_only_group_year_kept_separate(self):
        self.add([(10000, 2, '你修改群名为“刚成立”')], year=2016)
        self.svc.settings(dict(group_annual_enabled=True, annual_enabled=True))
        choices = self.svc.call('annual_options', dict(scope=self.scope))
        self.assertIn(2016, choices['groups'][0]['years'])
        self.assertNotIn(2016, choices['years'])
        report = self.svc.call('annual_report', dict(self.request, year=2016))
        self.assertEqual(report['total'], 0)
        self.assertTrue(report['hasEvents'])
        self.assertIn('刚成立', report['pages'])

    def test_wrapped_metrics_in_real_pair_stream(self):
        self.add([(34, 1, '<msg><voicemsg voicelength="5600" /></msg>'),
                  (34, 2, '<msg><voicelength>18</voicelength></msg>'),
                  (50, 1, '通话时长 01:02:03'), (50, 2, '未接听 通话时长 15:01'),
                  (1, 1, '甲'*1700), (47, 1, '[表情]')], session='friend')
        self.svc.settings(dict(annual_enabled=True))
        report = self.svc.call('annual_report', dict(self.request, session='friend', mode='pair'))
        self.assertEqual(report['calls'], dict(count=1, seconds=3723, longest=3723))
        a, b = report['styles']
        self.assertEqual((a['voiceSeconds'], b['voiceSeconds']), (6, 18))
        self.assertEqual((a['longest'], a['paper']['sheets'], a['stickers']), (1700, 2, 1))
        self.assertNotIn('甲甲', str(report))


class GroupAnnualStatsTests(unittest.TestCase):
    def test_group_counts_missing_identity_and_repeated_lines(self):
        ctx = stats.GroupContext(SESSION)
        t = start(2024)
        messages = [stats.Message(t+i, sender, 'text', '同一句') for i, sender in
                    enumerate(['a', 'b', 'c', '', 'a', 'b', 'c'])]
        result = stats.compute(messages, ctx, phrases_enabled=True)
        self.assertEqual(result['overview']['total'], 7)
        self.assertEqual(result['overview']['people'], 3)
        self.assertEqual(result['overview']['chars'], 21)
        self.assertEqual(result['repeats'], [dict(text='同一句', runs=2)])
        self.assertEqual(len(set(row['name'] for row in result['talkers'])), 3)

    def test_join_template_and_voice_limits(self):
        event = events.parse_system_event(
            '<template><![CDATA[你邀请$names$加入了群聊]]></template>'
            '<link name="names"><member><username>a</username>'
            '<nickname>张三</nickname></member></link>', '')
        self.assertEqual(event.join.members, [('a', '张三')])
        self.assertTrue(event.join.inviter_self)
        for duration in ('-1', '0', '60001', '9999999', '1' * 9000):
            self.assertEqual(annual._audio_seconds(dict(kind='voice',
                             content=f'<voicemsg voicelength="{duration}"/>')), 0)

    def test_midnight_title_and_new_topics(self):
        peer = dict(username='x', display='好友', is_group=False)
        rows = [dict(create_time=start(2024)+n, kind='emoji', is_sender=n%2==0) for n in range(106)]
        rows.append(dict(create_time=start(2024)+3750, kind='text', is_sender=False))
        pair = annual_stats.build_report(2024, [(peer, iter(rows))], 'pair')
        self.assertEqual(pair['pair']['openers'], [1, 1])
        self.assertEqual(pair['styles'][0]['persona'], '午夜斗图王')
        report = annual_stats.build_report(2024, [(peer, iter(rows))], 'personal')
        self.assertEqual(report['nightFriend']['count'], 107)
        self.assertEqual(report['bestFriend']['count'], 52)
