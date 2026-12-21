"""Exercise the built Linux frontend with a synthetic Qt bridge and no live data."""
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import sys
from threading import Thread
import unittest

from playwright.sync_api import expect, sync_playwright


class Assets(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


class LinuxUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        assets = Path(__file__).resolve().parents[1] / 'ui-qce'
        server = ThreadingHTTPServer(('127.0.0.1', 0), partial(Assets, directory=str(assets)))
        Thread(target=server.serve_forever, daemon=True).start()
        cls.addClassCleanup(server.server_close)
        cls.addClassCleanup(server.shutdown)
        cls.url = f'http://127.0.0.1:{server.server_port}/index.html'
        runtime = sync_playwright().start()
        cls.addClassCleanup(runtime.stop)
        channel = os.environ.get('MOECT_TEST_BROWSER', 'msedge' if sys.platform == 'win32' else '')
        cls.browser = runtime.chromium.launch(channel=channel or None)
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        page = self.browser.new_page(viewport={'width': 1080, 'height': 740}, reduced_motion='reduce')
        self.addCleanup(page.close)
        self.errors = []
        page.on('pageerror', lambda error: self.errors.append(str(error)))
        page.set_default_timeout(5000)
        page.add_init_script("""
          window.qt = {webChannelTransport:{}};
          window.calls = [];
          const append = Element.prototype.append;
          Element.prototype.append = function(...elements) {
            const element = elements[0];
            if(element.src === 'qrc:///qtwebchannel/qwebchannel.js') {
              queueMicrotask(() => element.onload());
              return element;
            }
            return append.apply(this, elements);
          };
          const online = {revision:0,initial_check_done:true,announcements:[],unread_count:0};
          const state = {version:'1.4.2',theme:'light',accent:'violet',appearance:{},accents:[],
            export_dir:'/tmp/synthetic',storage_dir:'/tmp/synthetic-cache',tasks:[],online};
          const prefs = {zip:false,encrypt:false,has_password:false};
          window.QWebChannel = function(transport, init) {
            let send;
            init({objects:{native:{
              response:{connect(fn){send = fn}},
              windowState:{connect(){}},
              async request(message) {
                const {id,action,payload} = JSON.parse(message);
                calls.push({action,payload});
                let result = {}, error;
                if(action.startsWith('window_')) result = {maximized:false};
                if(action === 'state') result = state;
                if(action === 'online_status' || action === 'online_check') result = online;
                if(action === 'tutorial_status') result = {seen:true};
                if(action === 'choose_archive') result = {backups:[{id:'unique',name:'合成备份',wxid:'wxid_mock'}]};
                if(action==='open_backup' && window.requirePartial && payload.confirm_partial!=='bound'){
                  result={partial:{detail:'可打开 2 个会话，记录可能不完整。',token:'bound'}};
                }else if(action === 'open_backup' || action === 'demo'){
                  state.library = {profile:{name:'合成账号',wxid:'wxid_mock'},demo:action==='demo'};
                  if(window.requirePartial) state.library.partial_shards=1;
                  state.session_scope = 'test';
                  result=state;
                }
                if(action === 'sessions') result=[{username:'test',display:'测试好友',category:'friend',last_time:1800000000,summary:''}];
                if(action === 'archive_preferences') result=prefs;
                if(action === 'github_check') {
                  if(window.hold) await new Promise(resolve=>window.unblock=resolve);
                  if(window.fail) error = '网络连接失败';
                  else result = {has_update:!!window.newer,current_version:'1.4.2',latest_version:window.newer?'1.5.0':'1.4.2'};
                }
                if(action === 'mcp_config') result = {command:'/home/user/My Apps/MoectMCP',args:[]};
                if(action === 'storage_info') result = {roots:[],bytes:0,path:state.storage_dir};
                queueMicrotask(()=>send(JSON.stringify({id,result,error})));
              }
            }}});
          };
        """)
        page.goto(self.url)
        page.wait_for_function('() => window.__ready && !!window.__wce')
        self.page = page

    def tearDown(self):
        blocked = {'detect','connect','startup_reconnect','reconnect','recover_images',
                   'refresh_assets','update_download','update_apply'}
        self.assertFalse(set(self.page.evaluate('calls.map(c=>c.action)')) & blocked)
        self.assertEqual(self.errors, [])

    def test_partial_backup_requires_a_second_click_and_resets_on_uid_change(self):
        page = self.page
        page.evaluate('window.requirePartial=true')
        page.locator('#nav-settings').click()
        page.get_by_role('button',name='打开备份',exact=True).last.click()
        dialog = page.get_by_role('dialog',name='打开备份',exact=True)
        dialog.get_by_role('button',name='选择备份文件夹',exact=True).click()
        load = dialog.get_by_role('button',name='打开会话',exact=True)
        load.click()
        expect(dialog.get_by_role('status')).to_contain_text('记录可能不完整')
        dialog.get_by_role('textbox').fill('wxid_changed')
        expect(dialog.get_by_role('status')).to_have_count(0)
        load.click()
        dialog.get_by_role('button',name='仅打开可用部分',exact=True).click()
        expect(dialog).to_be_hidden()
        expect(page.get_by_text('当前仅显示可读取的记录',exact=False)).to_be_visible()
        self.assertEqual(page.evaluate("calls.filter(c=>c.action==='open_backup').map(c=>c.payload.confirm_partial||'')"),
                         ['','','bound'])

    def test_desktop_backup_and_mcp(self):
        page = self.page
        expect(page.locator('[data-window-edge]')).to_have_count(8)
        expect(page.get_by_role('button', name='最大化', exact=True)).to_be_visible()
        page.locator('#nav-settings').click()
        page.get_by_role('button', name='打开备份', exact=True).last.click()
        backup = page.get_by_role('dialog', name='打开备份', exact=True)
        backup.get_by_role('button', name='选择备份文件夹').click()
        expect(backup.get_by_role('textbox')).to_have_value('wxid_mock')
        backup.get_by_role('button', name='打开会话').click()
        expect(backup).to_be_hidden()
        expect(page.get_by_text('测试好友', exact=True)).to_be_visible()
        self.assertEqual(page.evaluate("calls.find(c=>c.action==='open_backup').payload"),
                         {'id':'unique','wxid':'wxid_mock'})
        page.get_by_title('重新读取备份',exact=True).click()
        page.wait_for_function("() => calls.filter(c=>c.action==='sessions').length===2")
        page.locator('#nav-settings').click()
        page.get_by_role('button', name='MCP接口教程', exact=True).click()
        mcp = page.get_by_role('dialog', name='MCP接口教程')
        expect(mcp.locator('pre')).to_contain_text('/home/user/My Apps/MoectMCP')
        mcp.get_by_role('button', name='返回设置').click()
        expect(mcp).to_be_hidden()
        page.locator('#nav-about').click()
        expect(page.get_by_text('Linux 版支持', exact=False)).to_be_visible()

    def test_update_checks_only_on_demand_and_opens_official_releases(self):
        page = self.page
        self.assertFalse(page.evaluate("calls.some(c=>c.action==='github_check')"))
        page.evaluate('window.hold=true')
        page.locator('#sidebar-online').get_by_role('button', name='检查更新').click()
        dialog = page.get_by_role('dialog', name='软件更新')
        expect(dialog.get_by_text('正在检查新版本…')).to_be_visible()
        check = dialog.get_by_role('button', name='检查更新')
        expect(check).to_be_disabled()
        page.evaluate("window.hold=false; window.unblock()")
        expect(dialog.get_by_text('已是最新版本')).to_be_visible()
        go = dialog.get_by_role('button', name='前往 GitHub 发布页')
        expect(go).to_have_count(0)
        page.evaluate("window.fail=true")
        check.click()
        expect(dialog.get_by_text('网络连接失败')).to_be_visible()
        page.evaluate("window.fail=false; window.newer=true")
        dialog.get_by_role('button', name='重试').click()
        expect(dialog.get_by_text('发现新版本 1.5.0')).to_be_visible()
        self.assertFalse(page.evaluate("calls.some(c=>c.action==='source')"))
        go.click()
        page.wait_for_function("()=>calls.some(c=>c.action==='source'&&c.payload.name==='releases')")
        self.assertEqual(page.evaluate("calls.filter(c=>c.action==='github_check').length"),3)

    def test_demo_and_tutorial(self):
        page = self.page
        page.get_by_role('button',name='体验演示').click()
        expect(page.get_by_text('演示数据',exact=True)).to_be_visible()
        page.locator('#nav-settings').click()
        page.get_by_role('button',name='重新播放入门教程').click()
        tutorial = page.get_by_role('dialog',name='准备好本地备份',exact=False)
        expect(tutorial).to_be_visible()
        expect(tutorial).not_to_contain_text('iPhone')
        tutorial.get_by_role('button',name='关闭教程').click()
        expect(tutorial).to_be_hidden()


if __name__ == '__main__':
    unittest.main()
