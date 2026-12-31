"""Shared desktop bridge for Windows WebView2 and macOS WKWebView."""
import argparse
import ctypes
import json
import os
import sys

if __name__ == '__main__' and getattr(sys, 'frozen', False):
    from multiprocessing import freeze_support
    freeze_support()

from pathlib import Path
import webview
from core.service import Service, check_request_size
from core.version import SOURCE_URLS
from core.paths import app_data_root
from core.window_state import DEFAULT_SIZE,MIN_SIZE,WindowPlacement
MAC = sys.platform == 'darwin'

if MAC:
    from core.macos import BackupPicker, open_item, connect_webkit, serve_ui
    from core.online import github_check
    launch_item = open_item
else:
    from core.windows_shell import reveal_file
    def launch_item(target):
        os.startfile(target)

BASE=Path(getattr(sys,'_MEIPASS',Path(__file__).parent))
UI=BASE/'ui-qce'


class Api:
    _exit_allowed = False
    _tray = None
    _ready = False

    def _request_close(self, force=False):
        from threading import Thread
        def request():
            if sys.platform == 'darwin':
                self._window.restore()
            event = 'moect-exit' if force else 'moect-close'
            self._window.run_js(f"window.dispatchEvent(new Event('{event}'))")
        Thread(target=request, daemon=True).start()

    def _background(self):
        if sys.platform != 'win32':
            self._window.minimize()
            return
        from System import Action
        from System.Windows.Forms import ContextMenuStrip, MouseButtons, NotifyIcon
        def install():
            form = self._window.native
            def show(*_):
                form.Show()
                form.Activate()
                self._tray.Visible = False
            def leave(*_):
                show()
                self._request_close(True)
            if self._tray is None:
                menu = ContextMenuStrip()
                menu.Items.Add('显示主窗口').Click += show
                menu.Items.Add('退出软件').Click += leave
                self._tray = NotifyIcon()
                self._tray.Icon = form.Icon
                self._tray.Text = 'Moect · 单击打开窗口'
                self._tray.ContextMenuStrip = menu
                def clicked(sender, event):
                    if event.Button == MouseButtons.Left:
                        show()
                self._tray.MouseClick += clicked
                def dispose(*_):
                    self._tray.Visible = False
                    self._tray.Dispose()
                    menu.Dispose()
                form.FormClosed += dispose
            self._tray.Visible = True
            form.Hide()
        try:
            self._window.native.Invoke(Action(install))
        except Exception:
            self._window.minimize()


    def __init__(self, service):
        self._service = service
        self._window = self._frame = None
        self._startup = None
        if MAC:
            self._picker = BackupPicker()

    def _paint_frame(self):
        from System import Action
        from System.Drawing import ColorTranslator
        color=self._service.appearance()['background']
        def paint():
            self._window.native.BackColor=ColorTranslator.FromHtml(color)
        self._window.native.Invoke(Action(paint))

    def invoke(self,action,payload=None):
        try:
            if not isinstance(action,str) or not isinstance(payload or {},dict):raise ValueError('请求无效')
            payload=payload or {}
            check_request_size(action, payload)
            svc=self._service;window=self._window
            if action == 'window_ready':
                self._ready = True
            if action == 'window_background':
                self._background()
                return {'result': True}
            if action == 'window_close':
                status = svc.call('close_status', {})
                if not payload.get('confirmed') and (status['planned'] or status['busy']):
                    return {'result': False}
                self._exit_allowed = True
                window.destroy()
                return {'result': True}
            if action in ('window_startup', 'window_ready'):
                return {'result': self._startup(action) if self._startup else None}
            if MAC:
                if action == 'github_check':
                    return {'result': github_check()}
                if action == 'open_backup':
                    return {'result': self._picker.load(svc, payload)}
                if action in ('detect', 'connect', 'choose_storage', 'recover_images', 'refresh_assets'):
                    raise ValueError('Mac 版请通过「打开备份」选择本机归档。')
                if action.startswith('window_'):
                    return {'result': {'maximized': False}}
            if action.startswith('window_'):
                if action=='window_overlay':
                    if not isinstance(payload.get('active'),bool):raise ValueError('窗口遮罩状态无效')
                    # Compatibility only. The WebView now covers the full client
                    # area, so its overlay paints in one pass without native dimming.
                elif action=='window_resize':
                    edge=payload.get('edge')
                    if edge not in ('n','s','e','w','nw','ne','sw','se'):raise ValueError('窗口边缘无效')
                    from System import Action
                    window.native.Invoke(Action(lambda:self._frame.resize(edge)))
                elif action=='window_drag':
                    from System import Action
                    # ReleaseCapture must run on the HWND's owning UI thread.
                    window.native.Invoke(Action(self._frame.drag))
                elif action=='window_minimize':window.minimize()
                elif action=='window_maximize':
                    window.restore() if self._frame.isMaximized() else window.maximize()
                elif action!='window_state':raise ValueError('不支持的窗口操作')
                return {'result':{'maximized':self._frame.isMaximized()}}
            if action == 'plugin_import':
                if payload.get('kind') == 'folder':
                    paths = window.create_file_dialog(webview.FileDialog.FOLDER)
                else:
                    paths = window.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=False,
                                                      file_types=('Moect 插件 (*.zip)',))
                return {'result': svc.plugins.import_path(paths[0]) if paths else {'cancelled': True}}
            if action in ('choose_archive','choose_output','choose_storage','choose_cache','choose_diagnostics','choose_incremental'):
                folders=window.create_file_dialog(webview.FileDialog.FOLDER)
                if not folders:return {'result':{'cancelled':True}}
                if action=='choose_output':
                    result=svc.set_export_directory(folders[0])
                elif action=='choose_archive':
                    result = self._picker.inspect(folders[0]) if MAC else svc.import_archive(folders[0])
                elif action=='choose_incremental':result=svc.preview_incremental(folder=folders[0],request=payload.get('request'))
                elif action=='choose_cache':result=svc.storage_job('storage_migrate', folders[0])
                elif action=='choose_diagnostics':
                    from core.diagnostics import write_report
                    result=write_report(svc, folders[0], payload.get('id'))
                else:result=svc.add_storage(folders[0])
            elif action=='open_task_folder':
                target = svc.task_file(payload.get('id'))
                if MAC:
                    open_item(target, reveal=True)
                else:
                    reveal_file(target)
                result={'ok':True}
            elif action in ('open_export','open_output'):
                if action=='open_export':
                    target=svc.task_file(payload.get('id'))
                    if target.suffix=='.db':target=target.parent
                else:
                    target=Path(svc.config['export_dir']);target.mkdir(parents=True,exist_ok=True)
                launch_item(str(target));result={'ok':True}
            elif action=='source':
                url=SOURCE_URLS.get(payload.get('name'))
                if url:launch_item(url)
                result={'ok':True}
            elif action=='online_open_link':
                from core.online_protocol import web_url
                launch_item(web_url(payload.get('url')));result={'ok':True}
            elif action=='update_apply':
                result=svc.online.prepare_apply()
                self._exit_allowed = True
                window.destroy()
            elif action=='mcp_config':
                executable=Path(sys.executable)
                if getattr(sys,'frozen',False):
                    command = executable if MAC else executable.with_name('MoectMCP.exe')
                    args = ['--mcp'] if MAC else []
                else:
                    command = executable if MAC else executable.with_name('python.exe')
                    script=BASE/'mcp_server.py'
                    if not script.is_file():return {'result':None}
                    args=[str(script)]
                data_dir=svc.root.resolve()
                if data_dir!=app_data_root().resolve():
                    args.extend(['--data-dir',str(data_dir)])
                result={'command':str(command),'args':args} if command.is_file() else None
            else:
                result=svc.call(action,payload)
                if action=='settings' and not MAC:
                    self._paint_frame()
            return {'result':result}
        except Exception as exc:return {'error':str(exc)[:240] or '操作失败'}

    def _install_frame(self):
        from core.edge_chrome import NativeFrame
        from System import Action
        from System.Drawing import Icon,ColorTranslator
        from System.Windows.Forms import Padding
        def install():
            form=self._window.native
            form.BackColor=ColorTranslator.FromHtml(self._service.appearance()['background'])
            self._frame=NativeFrame(form.Handle.ToInt64())
            self._frame.hideBorder()
            self._placement=WindowPlacement(form,self._service,self._frame)
            # Fill every client pixel. User-driven edge input is forwarded to
            # Windows' native sizing loop, preserving snap, DPI and min sizes.
            form.Padding=Padding(0)
            def resize(*_):
                if not form.webview.IsDisposed and form.webview.CoreWebView2 is not None:
                    state=json.dumps({'maximized':self._frame.isMaximized()})
                    form.webview.CoreWebView2.ExecuteScriptAsync('window.dispatchEvent(new CustomEvent("wce-window-state",{detail:'+state+'}));')
            self._resize_handler=resize
            form.Resize+=resize
            form.DpiChanged+=resize
            resize()
            def browser_ready(*_):
                core=form.webview.CoreWebView2
                if core is None:return
                try:
                    core.Settings.IsNonClientRegionSupportEnabled=True
                    script='window.__wceNativeRegions=true;'
                except Exception:
                    # The UI-thread bridge above remains the fallback for old
                    # WebView2 SDKs; modern runtimes use native CSS hit testing.
                    script='window.__wceNativeRegions=false;'
                core.AddScriptToExecuteOnDocumentCreatedAsync(script)
                core.ExecuteScriptAsync(script)
                if core.Source and core.Source.startswith('file:'):core.Reload()
            self._browser_ready_handler=browser_ready
            form.webview.CoreWebView2InitializationCompleted+=browser_ready
            if form.webview.CoreWebView2 is not None:browser_ready()
            icon=BASE/'ui-qce/icon.ico'
            if icon.exists():form.Icon=Icon(str(icon))
        self._window.native.Invoke(Action(install))


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--demo',action='store_true')
    parser.add_argument('--data-dir');parser.add_argument('--smoke');parser.add_argument('--self-check')
    args=parser.parse_args()
    if args.self_check:
        from core.selfcheck import run
        return run(args.self_check)
    if not MAC:
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    try:
        service=Service(BASE/'ui', args.data_dir, True)
    except OSError as exc:
        if MAC:
            from AppKit import NSAlert, NSApplication
            NSApplication.sharedApplication()
            alert = NSAlert.alloc().init()
            alert.setMessageText_('Moect 启动失败')
            alert.setInformativeText_(str(exc))
            alert.runModal()
        else:
            ctypes.windll.user32.MessageBoxW(None, str(exc), 'Moect 启动失败', 0x10)
        return 1
    try:
        return run_window(args, service)
    finally:
        service.shutdown()


def run_window(args, service):
    if MAC and args.smoke:service.online.configured=False
    if args.demo:service.demo()
    api=Api(service)
    if MAC:
        server = serve_ui(UI)
        url = f'http://127.0.0.1:{server.server_port}/index.html'
    else:
        url = (UI/'index.html').as_uri()
    window=webview.create_window('Moect · 聊天记录归档',url,
        js_api=api,width=DEFAULT_SIZE[0],height=DEFAULT_SIZE[1],min_size=MIN_SIZE,frameless=not MAC,
        easy_drag=False,shadow=True,background_color=service.appearance()['background'])
    api._window=window
    if MAC:
        def before_show():
            from core.mac_startup import install_cover
            api._startup = install_cover(window, service.appearance(), UI)
        window.events.before_show += before_show
        window.events.loaded += connect_webkit
    else:window.events.before_show+=api._install_frame
    def closing():
        if api._exit_allowed or args.smoke:
            return True
        if not api._ready:
            status = service.call('close_status', {})
            return not (status['planned'] or status['busy']) or window.create_confirmation_dialog(
                '退出软件', '退出会中断当前任务并暂停定时计划。是否退出？')
        api._request_close()
        return False
    window.events.closing+=closing
    window.events.closed+=service.shutdown
    def launch():
        if args.smoke:
            if MAC:
                from core.macos import smoke_test
                smoke_test(window, Path(args.smoke))
            elif window.events._pywebviewready.wait(30):
                from tests.edge_smoke import run
                run(window, api, Path(args.smoke))
    try:
        if MAC:
            try:
                webview.start(launch, gui='cocoa', private_mode=True)
            finally:
                server.shutdown()
                server.server_close()
        else:
            webview.start(launch, gui='edgechromium', private_mode=True,
                          storage_path=str(service.root/'webview2'))
    except RuntimeError as error:
        if not str(error).startswith('Failed to resolve Python.Runtime.Loader.Initialize from '):
            raise
        ctypes.windll.user32.MessageBoxW(None,
            '无法加载 Moect 的界面组件 Python.Runtime.dll。\n\n'
            '如果使用便携版，请右键官方下载的 ZIP，打开「属性」。如果有「解除锁定」，勾选并应用后，'
            '再完整解压到一个新文件夹。也可以试试安装版。\n\n'
            '如果仍无法启动，请检查 _internal\\pythonnet\\runtime\\Python.Runtime.dll 是否存在，'
            '并在反馈时附上 Windows 版本和安装版或便携版。',
            'Moect 启动失败', 0x10)
        return 1
    return 0


if __name__ == '__main__':
    if MAC and sys.argv[1:2] == ['--mcp']:
        from mcp_server import main as run_mcp
        del sys.argv[1]
        sys.exit(run_mcp())
    sys.exit(main())
