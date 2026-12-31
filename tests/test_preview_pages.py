"""Direct page jumps in synthetic conversations and the shared page picker."""
import sqlite3
import time
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import expect

from core.data import Archive
from core.incremental_source import SourceCheck
from tests.test_core import SESSION, fixture


class PreviewPageTests(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.db = Path(root)/'db'
        self.archive = self.enterContext(closing(Archive(fixture(self.db, count=213))))

    def test_numbered_pages_match_descending_order_across_shards_and_tied_times(self):
        for options in ({}, {'start':1800000002, 'end':1800000041}, {'query':'message 1'}, {'query':'missing'}):
            with self.subTest(options=options):
                expected = [m['server_id'] for m in self.archive.messages(SESSION, options, descending=True)]
                for offset in range(0, len(expected) + 17, 17):
                    rows, count = self.archive.numbered_page(SESSION, options, offset // 17 + 1, 17)
                    self.assertEqual(count, len(expected))
                    self.assertEqual([m['server_id'] for m in rows], expected[offset:offset+17])

    def test_retained_session_still_uses_latest_valid_time_and_can_be_previewed(self):
        table = self.archive.data.msg_table_for(SESSION)
        with closing(sqlite3.connect(self.db/'session/session.db')) as con, con:
            con.execute('DELETE FROM SessionTable')
            con.execute('INSERT INTO SessionTable VALUES (?,?,?,?)', ('friend', 100, b'bad', 'text'))
        with closing(sqlite3.connect(self.db/'message/message_0.db')) as con, con:
            con.execute(f'UPDATE "{table}" SET create_time=? WHERE local_id=1', (b'bad',))
        rows = self.archive.data.sessions()
        self.assertEqual([(r['username'],r['sort_time']) for r in rows], [(SESSION,1800000053), ('friend',100)])
        self.assertTrue(self.archive.has_session(SESSION))
        self.assertEqual(self.archive.numbered_page(SESSION, {}, 1, 1)[0][0]['create_time'], 0)

    def test_invalid_times_keep_export_numbered_pages_and_integer_cursors_in_sync(self):
        table = self.archive.data.msg_table_for(SESSION)
        times = [None, None, None, -1, 0, 0, 1.5, 4102444800, 'bad', b'bad']
        for shard in range(2):
            with closing(sqlite3.connect(self.db/'message'/f'message_{shard}.db')) as con, con:
                con.execute(f'DELETE FROM "{table}" WHERE local_id > ?', (len(times),))
                con.executemany(f'UPDATE "{table}" SET create_time = ? WHERE local_id = ?',
                                [(times[i], i+1) for i in range(shard, len(times), 2)])
        check = SourceCheck()
        rows = list(self.archive.messages(SESSION, for_export=True, source_check=check))
        self.assertEqual([m['local_id'] for m in rows], [1, 3, 2, 4, 5, 6, 7, 8, 9, 10])
        self.assertEqual([m['create_time'] for m in rows], [0, 0, 0, -1, 0, 0, 1.5, 4102444800, 0, 0])
        self.assertEqual(list(self.archive.messages(SESSION, source_check=SourceCheck(check.checkpoint()))), [])
        cursor = None
        for page, expected in enumerate(reversed(rows), 1):
            numbered, total = self.archive.numbered_page(SESSION, {}, page, 1)
            self.assertEqual(total, len(times))
            result = self.archive.page(SESSION, before=cursor, limit=1)
            cursor = result['cursor']
            self.assertTrue(all(type(value) is int for value in cursor))
            for actual in (numbered, result['messages']):
                self.assertEqual([m['local_id'] for m in actual], [expected['local_id']])
                self.assertEqual(actual[0]['create_time'], expected['create_time'])

    def test_jump_to_last_partial_page_only_reads_the_tail(self):
        raw, read = self.archive._raw, []
        def track(*args):
            with closing(raw(*args)) as stream:
                for item in stream:
                    read.append(item[0])
                    yield item
        with patch.object(self.archive, '_raw', track):
            rows, count = self.archive.numbered_page(SESSION, {}, 5, 50)
        self.assertEqual((len(read), len(rows), count), (13, 13, 213))


class PreviewPageUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import sys
        from playwright.sync_api import sync_playwright
        runtime = sync_playwright().start()
        cls.addClassCleanup(runtime.stop)
        cls.browser = runtime.chromium.launch(channel='msedge' if sys.platform == 'win32' else None)
        cls.addClassCleanup(cls.browser.close)

    def wait_for_state(self, predicate):
        # Playwright's wait_for_function uses eval in the renderer, which this
        # build forbids. Poll only our synthetic bridge without relaxing the CSP.
        deadline = time.monotonic()+8
        while not self.page.evaluate(predicate):
            if time.monotonic() >= deadline:
                self.fail(f"Bridge condition timed out: {predicate}, page errors: {self.errors}")
            self.page.evaluate('() => new Promise(requestAnimationFrame)')

    def setUp(self):
        from urllib.parse import urlsplit
        ui = Path(__file__).resolve().parents[1]/'ui-qce'
        self.page = self.browser.new_page(viewport={'width':960, 'height':640},
                                          timezone_id='America/New_York', reduced_motion='reduce')
        self.addCleanup(self.page.close)
        self.errors = []
        self.page.on('pageerror', lambda error: self.errors.append(str(error)))

        def serve(route):
            path = (ui/urlsplit(route.request.url).path.lstrip('/')).resolve()
            if path.is_relative_to(ui) and path.is_file():
                return route.fulfill(path=path)
            route.abort()

        self.page.route('**/*', serve)
        self.page.add_init_script("""
          Object.defineProperty(navigator, 'platform', {value:'MacIntel'});
          window.__payloads=[];
          const online={configured:false,initial_check_done:true,revision:0,announcements:[],download:{status:'idle'}};
          const state={theme:'light',accent:'violet',appearance:{},accents:[],tasks:[],online,
            session_sort:{field:'lastActivity',order:'desc'},library:{name:'Synthetic',profile:{},live:false,demo:false}};
          const sessions=[{username:'friend',display:'普通好友',category:'friend',last_time:1800000000,avatar_url:'',summary:''}];
          const replies={state,sessions,tutorial_status:{seen:true},online_status:online,online_check:online,
            archive_preferences:{zip:false,encrypt:false,has_password:false},storage_info:{bytes:0,roots:[]}};
          window.pywebview={api:{invoke:async(action,payload)=>{
            if(action==='export')window.__payloads.push(payload);
            return {result:structuredClone(replies[action] || {ok:true})};
          }}};
        """)
        self.page.goto('https://moect.test/index.html')
        self.wait_for_state('window.__ready && window.__wce.sessions.length === 1')
        self.page.evaluate("""() => {
          const invoke = window.pywebview.api.invoke;
          window.__total = 300;
          window.__pages = [];
          window.pywebview.api.invoke = async (action, payload) => {
            if (action !== 'qce_preview') return invoke(action, payload);
            const {page, filter} = payload;
            window.__pages.push([page, filter.query]);
            const totalPages = filter.query ? 3 : window.__total;
            if (page === 7) await new Promise(resolve => window.__release = resolve);
            const content = (filter.query || '原始') + ' · ' + page;
            const msg = {msgId:content, msgTime:1600000000, isSystem:true, elements:[{textElement:{content}}]};
            return {result:{messages:[msg], totalPages, totalCount:50*totalPages, hasNext:page<totalPages}};
          };
          window.__wce.showPreview('friend');
        }""")
        self.preview = self.page.get_by_role('dialog', name='普通好友', exact=True)
        self.trigger = self.preview.get_by_title('选择页码', exact=True)
        self.popup = self.page.get_by_role('dialog', name='选择页码', exact=True)
        self.entry = self.popup.get_by_role('textbox', name='输入页码', exact=True)
        expect(self.trigger).to_have_text('1 / 300')

    def test_picker_today_uses_beijing_at_new_year_and_exports_the_same_day(self):
        # The test browser is in New York, where this is still December 31.
        self.page.clock.set_fixed_time('2026-12-31T17:30:00Z')
        picker = self.preview.locator('moect-date-range')
        picker.get_by_role('button', name='选择时间范围', exact=True).click()
        dialog = picker.get_by_role('dialog', name='选择时间范围（北京时间）', exact=True)
        expect(dialog.locator('.day.today')).to_have_attribute('aria-label', '2027-01-01')
        dialog.get_by_role('button', name='上个月', exact=True).click()
        dialog.get_by_role('button', name='回到今天', exact=True).click()
        dialog.get_by_role('button', name='应用并确定', exact=True).click()
        self.wait_for_state('()=>window.__pages.length===2')
        self.preview.get_by_role('button', name='导出', exact=True).click()
        self.page.get_by_role('button', name='开始批量导出', exact=True).click()
        self.wait_for_state('()=>window.__payloads.length===1')
        payload = self.page.evaluate('window.__payloads[0]')
        self.assertEqual((payload['start'],payload['end']), ('2027-01-01T00:00','2027-01-01T23:59'))
        self.assertEqual(self.errors, [])

    def test_scroll_select_enter_escape_and_shrinking_page_count(self):
        expect(self.preview.get_by_title('2020-09-13 20:26:40', exact=True)).to_be_visible()
        self.trigger.click()
        expect(self.entry).to_be_focused()
        grid = self.popup.get_by_role('group', name='可选页码', exact=True)
        self.assertLessEqual(grid.get_by_role('button').count(), 50)
        grid.evaluate('el => el.scrollTop = el.scrollHeight')
        self.popup.get_by_role('button', name='第 300 页', exact=True).click()
        expect(self.preview.get_by_text('原始 · 300', exact=True)).to_be_visible()
        expect(self.preview.get_by_role('button', name='下一页', exact=True)).to_be_disabled()
        self.trigger.click()
        expect(self.popup.locator('[aria-current=page]')).to_be_in_viewport()
        jump = self.popup.get_by_role('button', name='跳转', exact=True)
        for text in ('0', '301', '2.5', '1e2', '-2', ''):
            self.entry.fill(text)
            expect(jump).to_be_disabled()
        self.entry.fill('177')
        self.entry.press('Enter')
        expect(self.trigger).to_have_text('177 / 300')
        self.trigger.click()
        self.entry.press('Escape')
        expect(self.popup).to_be_hidden()
        expect(self.preview).to_be_visible()
        self.page.evaluate('window.__total = 2')
        self.trigger.click()
        self.entry.fill('210')
        jump.click()
        expect(self.trigger).to_have_text('2 / 2')
        self.assertEqual(self.page.evaluate('window.__pages.map(p => p[0])'), [1, 300, 177, 210, 2])
        self.assertEqual(self.errors, [])

    def test_refresh_keeps_page_and_query_and_dismisses_obsolete_page_picker(self):
        search = self.preview.get_by_placeholder('搜索消息内容...', exact=True)
        search.fill('保留')
        search.press('Enter')
        expect(self.trigger).to_have_text('1 / 3')
        self.trigger.click()
        self.popup.get_by_role('button', name='第 3 页', exact=True).click()
        expect(self.preview.get_by_text('保留 · 3', exact=True)).to_be_visible()
        self.preview.get_by_role('button', name='刷新', exact=True).click()
        self.wait_for_state('() => window.__pages.length >= 4')
        expect(self.trigger).to_have_text('3 / 3')
        self.trigger.click()
        self.entry.fill('2')
        self.page.evaluate("""() => {
          const invoke = window.pywebview.api.invoke;
          window.pywebview.api.invoke = async (action, payload) => {
            const response = await invoke(action, payload);
            if (action === 'state') response.result.library.data_revision = 'fresh';
            return response;
          };
        }""")
        self.wait_for_state('() => window.__pages.length >= 5')
        expect(self.popup).to_be_hidden()
        expect(self.trigger).to_have_text('3 / 3')
        self.assertEqual(self.page.evaluate('window.__pages.slice(-2)'), [[3,'保留'], [3,'保留']])
        self.assertEqual(self.errors, [])

    def test_hidden_list_keyboard_and_current_page_on_a_short_screen(self):
        self.preview.get_by_role('button', name='关闭预览', exact=True).click()
        expect(self.preview).to_be_hidden()
        self.page.set_viewport_size({'width':960, 'height':385})
        self.page.evaluate("""() => {
          const invoke = window.pywebview.api.invoke;
          window.pywebview.api.invoke = async (action, payload) => {
            if (action === 'hidden_sessions') return {result:Array.from({length:1177}, (_, i) =>
              ({username:'uid_'+i,display:'记录 '+i,missing:false}))};
            const response = await invoke(action, payload);
            if (action === 'state') Object.assign(response.result,{session_scope:'test',hidden_session_count:1177});
            return response;
          };
        }""")
        self.wait_for_state("() => window.__wce.state.session_scope === 'test'")
        self.page.locator('#nav-settings').click()
        self.page.get_by_role('button', name='隐藏列表', exact=True).click()
        hidden = self.page.get_by_role('dialog', name='隐藏列表', exact=True)
        trigger = hidden.get_by_title('选择页码', exact=True)
        trigger.click()
        self.entry.fill('30')
        self.entry.press('Enter')
        expect(hidden.get_by_text('记录 1160', exact=True)).to_be_visible()
        trigger.click()
        active = self.popup.get_by_role('button', name='第 30 页', exact=True)
        expect(active).to_be_in_viewport(ratio=1)
        self.entry.press('Tab')
        focused = self.popup.locator('button:focus')
        label = focused.inner_text()
        self.assertGreater(int(label), 5)
        self.page.keyboard.press('ArrowRight')
        expect(focused).to_have_text(str(int(label) + 1))
        self.page.keyboard.press('Enter')
        expect(trigger).to_have_text(f'{int(label) + 1} / 30')
        self.assertEqual(self.errors, [])

    def test_filtered_jump_preserves_query_and_ignores_stale_response(self):
        self.trigger.click()
        self.popup.get_by_role('button', name='第 7 页', exact=True).click()
        self.wait_for_state("typeof window.__release === 'function'")
        search = self.preview.get_by_placeholder('搜索消息内容...', exact=True)
        search.fill('新筛选')
        search.press('Enter')
        expect(self.trigger).to_have_text('1 / 3')
        self.page.evaluate('window.__release()')
        self.trigger.click()
        self.popup.get_by_role('button', name='第 3 页', exact=True).click()
        expect(self.preview.get_by_text('新筛选 · 3', exact=True)).to_be_visible()
        self.assertEqual(self.page.evaluate('window.__pages'), [[1,''], [7,''], [1,'新筛选'], [3,'新筛选']])
        search.fill('尚未搜索')
        self.preview.get_by_role('button',name='导出',exact=True).click()
        dialog = self.page.get_by_role('dialog',name='批量导出聊天记录',exact=True)
        expect(dialog.get_by_role('textbox',name='关键词过滤')).to_have_value('新筛选')
        dialog.get_by_role('button',name='开始批量导出',exact=True).click()
        self.wait_for_state('()=>window.__payloads.length===1')
        payload = self.page.evaluate('window.__payloads[0]')
        self.assertEqual((payload['query'],payload['timeRange']),('新筛选','all'))
        self.assertEqual(self.errors, [])
