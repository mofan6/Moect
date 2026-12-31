"""Linux desktop shell. Local UI + allowlisted native bridge."""
import argparse
import json
import os
import sys

if __name__ == '__main__' and getattr(sys, 'frozen', False):
    from multiprocessing import freeze_support
    freeze_support()

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PySide6.QtCore import QObject, QProcess, Qt, QUrl, Signal as pyqtSignal, Slot as pyqtSlot, QTimer, QEvent, QRectF, QPointF
from PySide6.QtGui import QDesktopServices, QIcon, QOpenGLContext, QColor, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QMainWindow, QFileDialog, QMessageBox, QStyle, QWidget
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEngineUrlRequestInterceptor, QWebEnginePage, QWebEngineSettings, QWebEngineProfile
from PySide6.QtWebEngineWidgets import QWebEngineView
from core.service import Service, check_request_size
from core.startup_cards import card_images, CARD_OFFSETS, StartupProgress, startup_payload
from core.version import SOURCE_URLS
from core.backup_picker import BackupPicker
from core.paths import app_data_root
from core.window_state import DEFAULT_SIZE, MIN_SIZE

BASE = Path(__file__).resolve().parent
UI = BASE/'ui-qce'
FOLDER_ACTIONS = {
    'choose_archive':'选择已解密备份', 'choose_incremental':'选择之前导出的归档目录',
    'choose_output':'选择导出位置', 'choose_cache':'选择缓存位置', 'choose_diagnostics':'选择诊断文件保存位置',
}


def mcp_config(service):
    command = Path(os.environ.get('MOECT_HOME') or BASE)/'MoectMCP'
    args = []
    if not command.is_file() or not os.access(command, os.X_OK):
        script = BASE/'mcp_server.py'
        if not script.is_file():
            return None
        command = Path(sys.executable)
        args.append(str(script))
    data_dir = service.root.resolve()
    if data_dir != app_data_root().resolve():
        args.extend(['--data-dir', str(data_dir)])
    return {'command': str(command), 'args': args}


def open_url(url):
    if not url.isValid() or not QDesktopServices.openUrl(url):
        raise ValueError('未能打开链接或文件，请检查系统默认应用。')


class LocalOnly(QWebEngineUrlRequestInterceptor):
    def interceptRequest(self, info):
        url = info.requestUrl()
        allowed = url.scheme() in ('qrc','data','about')
        if url.isLocalFile():
            try:
                Path(url.toLocalFile()).resolve().relative_to(UI.resolve())
                allowed = True
            except (OSError, RuntimeError, ValueError):
                allowed = False
        info.block(not allowed)


class Page(QWebEnginePage):
    def acceptNavigationRequest(self, url, kind, main):
        return url.isLocalFile() and Path(url.toLocalFile()).resolve() == (UI/'index.html').resolve()

    def javaScriptConsoleMessage(self, level, message, line, source):
        # Page content may contain private records. Never log it automatically.
        if os.environ.get('WCE_DEV') == '1':
            print('UI:', level, message, line, flush=True)


class Bridge(QObject):
    response = pyqtSignal(str)
    windowState = pyqtSignal(bool)
    def __init__(self, service, parent):
        super().__init__(parent)
        self.service = service
        self.window = parent
        self.picker = BackupPicker()
        self.pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix='ui-requests')
        self.avatar_pool = ThreadPoolExecutor(max_workers=6, thread_name_prefix='avatar-fetch')

    def send(self, request_id, result=None, error=None):
        self.response.emit(json.dumps({'id':request_id,'result':result,'error':error}, ensure_ascii=False))

    def reveal_file(self, request_id, target):
        # FileManager1 selects the file. Minimal desktops may only open directories.
        process = QProcess(self)

        def done(code):
            process.deleteLater()
            if code:
                try:
                    open_url(QUrl.fromLocalFile(str(target.parent)))
                except ValueError as exc:
                    self.send(request_id, error=str(exc))
                    return
            self.send(request_id, {'ok':True})

        process.finished.connect(done)
        process.errorOccurred.connect(lambda error: done(1) if error == QProcess.ProcessError.FailedToStart else None)
        process.start('dbus-send', ['--session', '--print-reply', '--reply-timeout=3000',
                      '--dest=org.freedesktop.FileManager1', '/org/freedesktop/FileManager1',
                      'org.freedesktop.FileManager1.ShowItems', 'array:string:' + target.as_uri(), 'string:'])

    @pyqtSlot(str)
    def request(self, raw):
        request_id = ''
        try:
            data=json.loads(raw); request_id=str(data['id'])[:80]
            action=data['action']; payload=data.get('payload') or {}
            if not isinstance(action,str) or not isinstance(payload,dict): raise ValueError('请求无效')
            check_request_size(action, payload)
            if action.startswith('window_'):
                if action=='window_startup':
                    cover = self.window.cover
                    self.send(request_id, startup_payload(cover.layers) if cover is not None else None)
                    return
                if action=='window_ready':
                    cover = self.window.cover
                    if cover is not None:
                        cover.dismissed.connect(lambda: self.send(request_id, {'maximized': self.window.isMaximized()}))
                        cover.finish()
                        return
                elif action=='window_drag':self.window.windowHandle().startSystemMove()
                elif action=='window_resize':
                    edge=payload.get('edge')
                    edges={'n':Qt.TopEdge,'s':Qt.BottomEdge,'w':Qt.LeftEdge,'e':Qt.RightEdge,
                           'nw':Qt.TopEdge|Qt.LeftEdge,'ne':Qt.TopEdge|Qt.RightEdge,
                           'sw':Qt.BottomEdge|Qt.LeftEdge,'se':Qt.BottomEdge|Qt.RightEdge}
                    if edge not in edges:raise ValueError('窗口边缘无效')
                    if not self.window.isMaximized():self.window.windowHandle().startSystemResize(edges[edge])
                elif action=='window_minimize':self.window.showMinimized()
                elif action=='window_maximize':
                    self.window.showNormal() if self.window.isMaximized() else self.window.showMaximized()
                elif action=='window_background':self.window.background()
                elif action=='window_close':
                    status = self.service.call('close_status', {})
                    if not payload.get('confirmed') and (status['planned'] or status['busy']):
                        self.send(request_id,False)
                        return
                    self.window.allow_exit = True
                    self.window.close()
                elif action!='window_state':raise ValueError('不支持的窗口操作')
                self.send(request_id,{'maximized':self.window.isMaximized()});return
            folder = None
            if action == 'plugin_import':
                if payload.get('kind') == 'folder':
                    source = QFileDialog.getExistingDirectory(self.window, '选择解压后的插件文件夹')
                else:
                    source, _ = QFileDialog.getOpenFileName(self.window, '导入插件压缩包', '', 'Moect 插件 (*.zip)')
                if not source:
                    self.send(request_id, {'cancelled': True})
                    return
                folder = source
            elif action in FOLDER_ACTIONS:
                folder = QFileDialog.getExistingDirectory(self.window, FOLDER_ACTIONS[action])
                if not folder:
                    self.send(request_id, {'cancelled':True})
                    return
            if action in ('open_export','open_task_folder','open_output'):
                if action == 'open_output':
                    target = Path(self.service.config['export_dir'])
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    target = self.service.task_file(payload.get('id'))
                    if action == 'open_task_folder':
                        self.reveal_file(request_id, target)
                        return
                    if target.suffix == '.db':
                        target = target.parent
                open_url(QUrl.fromLocalFile(str(target)))
                self.send(request_id, {'ok':True})
                return
            if action in ('source', 'online_open_link'):
                if action == 'source':
                    url = SOURCE_URLS[payload['name']]
                else:
                    from core.online_protocol import web_url
                    url = web_url(payload.get('url'))
                open_url(QUrl(url))
                self.send(request_id, {'ok':True})
                return
            pool = self.avatar_pool if action == 'avatar' else self.pool
            pool.submit(self.work, request_id, action, payload, folder)
        except Exception as exc:
            self.send(request_id,error=str(exc)[:200])

    def work(self, request_id, action, payload, folder):
        # Only the native chooser can supply paths, never the JS payload.
        try:
            svc = self.service
            if action == 'plugin_import':
                result = svc.plugins.import_path(folder)
            elif action == 'choose_archive':
                result = self.picker.inspect(folder)
            elif action == 'open_backup':
                result = self.picker.load(svc, payload)
            elif action == 'choose_incremental':
                result = svc.preview_incremental(folder=folder, request=payload.get('request'))
            elif action == 'choose_cache':
                result = svc.storage_job('storage_migrate', folder)
            elif action == 'choose_output':
                result = svc.set_export_directory(folder)
            elif action == 'choose_diagnostics':
                from core.diagnostics import write_report
                result = write_report(svc, folder, payload.get('id'))
            elif action == 'mcp_config':
                result = mcp_config(svc)
            else:
                result = svc.call(action, payload)
            self.send(request_id, result)
        except Exception as exc:
            self.send(request_id, error=str(exc)[:300] or '操作失败')


class StartupCover(QWidget):
    """Match the first web frame while WebEngine starts behind this widget."""
    dismissed = pyqtSignal()

    def __init__(self, window):
        super().__init__(window)
        self.setGeometry(window.rect())
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.colors = window.service.appearance()
        self.layers = card_images(UI, self.colors)
        self.cards = []
        for data in self.layers:
            card = QPixmap()
            card.loadFromData(data)
            card.setDevicePixelRatio(2)
            self.cards.append(card)
        self.progress = StartupProgress()
        self.amount = self.progress.value()
        self.frames = QTimer(self)
        self.frames.setTimerType(Qt.PreciseTimer)
        self.frames.timeout.connect(self.tick)
        self.timeout = QTimer(self)
        self.timeout.setSingleShot(True)
        self.timeout.timeout.connect(self.dismiss)

    def showEvent(self, event):
        super().showEvent(event)
        if not self.timeout.isActive():
            self.timeout.start(8000)
            if (self.style().styleHint(QStyle.SH_Widget_Animate) and
                    self.style().styleHint(QStyle.SH_Widget_Animation_Duration) > 0):
                self.frames.start(round(1000 / max(60, self.screen().refreshRate())))

    def finish(self):
        if not self.frames.isActive() or not self.isVisible() or self.window().isMinimized():
            self.dismiss()
        else:
            self.progress.finish()

    def tick(self):
        # Keep the previous full frame visible before responding to window_ready.
        if self.amount >= 1:
            self.dismiss()
            return
        self.amount = self.progress.value()
        self.update(self.width()//2-113, self.height()//2+148, 226, 8)

    def dismiss(self):
        self.frames.stop()
        self.timeout.stop()
        self.parentWidget().cover = None
        self.close()
        self.dismissed.emit()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
            p.fillRect(event.rect(), QColor(self.colors['background']))
            p.translate(self.width()/2, self.height()/2)
            if event.rect().top() < self.height()//2 + 148:
                for card, (x,y) in zip(self.cards, CARD_OFFSETS):
                    p.drawPixmap(QPointF(x-192, y-152), card)
                self.window().windowIcon().paint(p, -40, -72, 80, 80)
            p.setPen(Qt.NoPen)
            for color, amount in [('border',1.), ('primary',self.amount)]:
                p.setBrush(QColor(self.colors[color]))
                p.drawRoundedRect(QRectF(-112, 149, 224*amount, 5), 2.5, 2.5)


class Window(QMainWindow):
    def __init__(self, service):
        super().__init__()
        self.service=service
        self.setWindowFlags(Qt.Window|Qt.FramelessWindowHint)
        self.setWindowTitle('Moect · 聊天记录归档')
        self.setWindowIcon(QIcon(str(UI/'icon.svg')))
        screen = self.screen().availableGeometry().size()
        self.setMinimumSize(min(MIN_SIZE[0],screen.width()), min(MIN_SIZE[1],screen.height()))
        self.resize(min(DEFAULT_SIZE[0],screen.width()), min(DEFAULT_SIZE[1],screen.height()))
        self.view=QWebEngineView(self)
        self.page=Page(self.view)
        self.view.setPage(self.page)
        self.interceptor=LocalOnly(self)
        self.page.profile().setUrlRequestInterceptor(self.interceptor)
        self.page.profile().setHttpCacheType(QWebEngineProfile.NoCache)
        self.page.profile().setPersistentCookiesPolicy(QWebEngineProfile.NoPersistentCookies)
        # Avatars resolve through the native bridge. Enabling remote access on
        # file pages breaks module/qrc script loading in Qt WebEngine 6.12.
        self.page.settings().setAttribute(QWebEngineSettings.LocalContentCanAccessRemoteUrls,False)
        self.page.settings().setAttribute(QWebEngineSettings.JavascriptCanOpenWindows,False)
        self.channel=QWebChannel(self.page)
        self.bridge=Bridge(service,self)
        self.channel.registerObject('native',self.bridge)
        self.page.setWebChannel(self.channel)
        self.setCentralWidget(self.view)
        self.cover=StartupCover(self)
        self.view.load(QUrl.fromLocalFile(str(UI/'index.html')))

    def resizeEvent(self,event):
        super().resizeEvent(event)
        if getattr(self,'cover',None) is not None:
            self.cover.setGeometry(self.rect())

    def changeEvent(self,event):
        if event.type()==QEvent.WindowStateChange and hasattr(self,'bridge'):
            self.bridge.windowState.emit(self.isMaximized())
        super().changeEvent(event)

    tray = None
    allow_exit = False

    def background(self):
        from PySide6.QtWidgets import QSystemTrayIcon, QMenu
        if not QSystemTrayIcon.isSystemTrayAvailable():
            self.showMinimized()
            return
        if self.tray is None:
            self.tray = QSystemTrayIcon(self.windowIcon(), self)
            menu = QMenu(self)
            menu.addAction('显示主窗口', self.reopen)
            menu.addAction('退出软件', lambda: self.reopen(True))
            self.tray.activated.connect(lambda reason: self.reopen() if reason in
                (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick) else None)
            self.tray.setContextMenu(menu)
        self.tray.show()
        self.hide()

    def reopen(self, quit=False):
        self.show()
        self.raise_()
        self.activateWindow()
        self.tray.hide()
        if quit:
            self.page.runJavaScript("window.dispatchEvent(new Event('moect-exit'))")

    def closeEvent(self,event):
        if not self.allow_exit:
            self.page.runJavaScript("window.dispatchEvent(new Event('moect-close'))")
            event.ignore(); return
        if self.cover is not None:self.cover.dismiss()
        event.accept()

    def shutdown(self):
        self.service.shutdown()
        self.bridge.pool.shutdown(wait=False,cancel_futures=True)
        self.bridge.avatar_pool.shutdown(wait=False,cancel_futures=True)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--demo',action='store_true')
    parser.add_argument('--data-dir')
    parser.add_argument('--smoke',help='Synthetic UI test output directory')
    parser.add_argument('--self-check',help='Run isolated component checks and write a JSON report')
    args=parser.parse_args()
    if args.self_check:
        from core.selfcheck import run
        return run(args.self_check)
    if args.smoke:
        if not args.demo or not args.data_dir or (Path(args.data_dir)/'config.json').exists():
            parser.error('--smoke requires --demo and a new --data-dir')
        output = Path(args.smoke).resolve()
        output.mkdir(parents=True, exist_ok=True)
        if (output/'exports').exists():
            parser.error('--smoke requires a fresh output directory')
    app=QApplication(sys.argv[:1])
    app.setApplicationName('Moect')
    app.setDesktopFileName('io.github.mofan6.Moect')
    # A remote display may support X11 without GLX or EGL. Keep WebEngine visible there.
    if not QOpenGLContext().create():
        from PySide6.QtQuick import QQuickWindow, QSGRendererInterface
        QQuickWindow.setGraphicsApi(QSGRendererInterface.GraphicsApi.Software); app.setOrganizationName('Moect')
    try:
        service=Service(BASE/'ui', root=args.data_dir, desktop=True)
    except OSError as exc:
        QMessageBox.critical(None, 'Moect 启动失败', str(exc))
        return 1
    if args.demo: service.demo()
    if args.smoke:
        service.online.configured = False
        service.config['export_dir'] = str(output/'exports')
        service.asset_tutorial({'kind':'app'},mark=True)
    window=Window(service)
    window.allow_exit=bool(args.smoke)
    app.aboutToQuit.connect(window.shutdown)
    window.show()
    if args.smoke:
        from tests.linux_smoke import run
        QTimer.singleShot(0,lambda:run(window,output,app))
    return app.exec()


if __name__=='__main__':
    sys.exit(main())
