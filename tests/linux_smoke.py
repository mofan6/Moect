"""Exercise the real Linux WebEngine and QWebChannel using only demo data."""
import json

from PySide6.QtCore import QTimer


def run(window, directory, app):
    steps = [
        ('ready', """window.__ready && window.__wce?.state.library?.demo &&
            window.__wce.sessions.length && document.querySelector('#nav-sessions') &&
            document.querySelector('[aria-label="最大化"]') &&
            document.body.innerText.includes('打开备份')"""),
        ('sessions', "document.querySelector('#nav-sessions').click(); true"),
        ('sessions-loaded', """[...document.querySelectorAll('button')]
            .some(el => el.textContent.trim()==='导出')"""),
        ('open-preview', "window.__wce.showPreview('demo_design@chatroom'); true"),
        ('preview', """document.querySelector('[role=dialog]')?.textContent
            .includes('周末的天气看起来不错')"""),
        ('close-preview', "window.__wce.closePreview(); true"),
        ('closed', "!document.querySelector('[role=dialog]')"),
        ('batch', "window.__wce.chooseItems(['demo_design@chatroom','demo_lin']); true"),
        ('export', """(() => {
            const button = [...document.querySelectorAll('[role=dialog] button')]
                .find(el => el.textContent.trim()==='开始批量导出' && !el.disabled);
            if (!button) return false;
            button.click();
            return true;
        })()"""),
        ('completed', """window.__wce.state.tasks.some(task => task.kind === 'export' &&
            task.status === 'completed' && task.session_exported === 2)"""),
    ]
    completed = []
    watchdog = QTimer(window)
    watchdog.setSingleShot(True)

    def finish(error=''):
        watchdog.stop()
        result = {'ok': not error, 'steps': completed, 'error': error}
        (directory/'ui-result.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
        print(json.dumps(result), flush=True)
        app.exit(int(bool(error)))

    def tick():
        if len(completed) == len(steps):
            exports = directory/'exports'
            if len(list(exports.glob('*/*/index.html'))) != 2 or not any(exports.glob('*/index.html')):
                return finish('Expected two conversations and an archive index')
            return finish()
        label, script = steps[len(completed)]

        def checked(ok):
            if not ok:
                QTimer.singleShot(250, tick)
                return
            completed.append(label)
            print('Moect UI', label, flush=True)
            if label == 'preview':
                QTimer.singleShot(500, lambda: window.view.grab().save(str(directory/'preview.png')))
                QTimer.singleShot(650, tick)
            else:
                QTimer.singleShot(100, tick)

        window.page.runJavaScript(script, checked)

    watchdog.timeout.connect(lambda: finish('Timed out after ' + (completed[-1] if completed else 'startup')))
    watchdog.start(180_000)
    tick()
