"""macOS desktop integration. Only native folder selections enter the importer."""
import os
import re
import subprocess
import threading
from pathlib import Path
from uuid import uuid4

from Cryptodome.Cipher import AES

from .finder_backup import finder_accounts


def open_item(target, *, reveal=False):
    command = ['/usr/bin/open']
    if reveal:
        command.append('-R')
    subprocess.run([*command, '--', str(target)], check=True)


_keychain_lock = threading.Lock()


def keychain_password(value, decrypt=False):
    """Keep the wrapping key in the login keychain and only ciphertext in config."""
    import Security as sec
    query = {
        sec.kSecClass: sec.kSecClassGenericPassword,
        sec.kSecAttrService: 'io.github.mofan6.moect',
        sec.kSecAttrAccount: 'zip-password-v1',
    }
    with _keychain_lock:
        status, key = sec.SecItemCopyMatching({**query, sec.kSecReturnData: True}, None)
        if status == sec.errSecItemNotFound and not decrypt:
            key = os.urandom(32)
            status, _ = sec.SecItemAdd({**query, sec.kSecValueData: key}, None)
        if status != sec.errSecSuccess:
            raise ValueError('无法使用登录钥匙串，请解锁后重试。')
    if decrypt:
        cipher = AES.new(bytes(key), AES.MODE_GCM, nonce=value[:12])
        return cipher.decrypt_and_verify(value[28:], value[12:28])
    nonce = os.urandom(12)
    encrypted, tag = AES.new(bytes(key), AES.MODE_GCM, nonce=nonce).encrypt_and_digest(value)
    return nonce + tag + encrypted


class BackupPicker:
    """Map one native folder choice to short-lived, opaque account IDs."""
    def __init__(self):
        self.choices = {}

    def inspect(self, folder):
        self.choices = {}
        root = Path(folder).resolve(strict=True)
        entries = []
        if (root/'Manifest.db').is_file() or (root/'Manifest.plist').is_file():
            for account in finder_accounts(root):
                entries.append((f'iPhone · {account[:8]}', {'path': root, 'finder_account': account}))
            if not entries:
                raise ValueError('这份 iPhone 备份中没有找到可读取的微信聊天数据库。')
        else:
            # Both the original db_storage and the exported copy may exist.
            for db in (root, root/'decrypted', root/'db_storage'):
                session = db/'session'/'session.db'
                messages = db/'message'
                if not session.is_file() or not messages.is_dir():
                    continue
                if not session.resolve().is_relative_to(root) or not messages.resolve().is_relative_to(root):
                    continue
                with session.open('rb') as stream:
                    if stream.read(16) == b'SQLite format 3\x00':
                        break
            else:
                raise ValueError('请选择包含 session、message 的 4.x 已解密备份，或包含 Manifest.db 的 iPhone 备份文件夹。')
            name = root.name if db != root else db.parent.name
            uid = name if re.fullmatch(r'wxid_[a-zA-Z0-9_]+', name) else ''
            entries.append((root.name, {'path': db, 'media_dir': str(root), 'wxid': uid}))
        choices = {}
        accounts = []
        for label, entry in entries:
            token = uuid4().hex
            choices[token] = entry
            accounts.append({'id': token, 'name': label, 'wxid': entry.get('wxid', '')})
        self.choices = choices
        return {'backups': accounts, 'finder': bool(entries[0][1].get('finder_account'))}

    def load(self, service, payload):
        entry = self.choices.get(payload.get('id'))
        if not entry:
            raise ValueError('备份选择已过期，请重新选择文件夹。')
        args = dict(entry)
        if not args.get('finder_account'):
            uid = payload.get('wxid', '').strip()
            if uid and not re.fullmatch(r'[\w.@-]{1,192}', uid):
                raise ValueError('请填写本人的账号 UID，或留空。')
            args['wxid'] = uid
        result = service.import_archive(**args)
        self.choices.clear()
        return result


def serve_ui(directory):
    """Bind before Cocoa starts navigation. Only serve the packaged UI."""
    from functools import partial
    from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

    class Assets(SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def list_directory(self, path):
            self.send_error(404)

    server = ThreadingHTTPServer(('127.0.0.1', 0), partial(Assets, directory=str(directory.resolve())))
    threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.1}, daemon=True).start()
    return server


def connect_webkit(window):
    """pywebview 6.1 normally generates the wrapper with new Function.
    With strict CSP, bind the one supported method directly in the local page.
    """
    if window.run_js("typeof window.pywebview?.api?.invoke === 'function'"):
        return
    # The generated reply wrapper also uses eval. WKWebView can run the
    # callback directly without enabling dynamic code in the document.
    window.evaluate_js = window.run_js
    window.run_js("""
        (() => {
            const host = window.pywebview
            if (!host || location.hostname !== '127.0.0.1') return
            host._returnValuesCallbacks.invoke = {}
            let sequence = 0
            host.api.invoke = (...args) => new Promise((resolve, reject) => {
                const id = String(++sequence)
                host._checkValue('invoke', resolve, reject, id)
                host._jsApiCallback('invoke', args, id)
            })
            window.dispatchEvent(new Event('pywebviewready'))
        })()
    """)


def smoke_test(window, directory):
    """Only used by the local builder, with a disposable demo profile."""
    import json
    import time
    report = directory/'window.json'
    result = {'ok': False, 'steps': []}

    def wait(label, condition):
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if window.run_js('Boolean(' + condition + ')'):
                result['steps'].append(label)
                return
            time.sleep(0.15)
        raise RuntimeError(f'WKWebView 自检超时，未完成{label}')

    try:
        if not window.events.loaded.wait(25):
            raise RuntimeError('WKWebView 未完成页面加载，已收到响应 ' + str(window.events.response_received.is_set()))
        wait('载入演示会话', """
            window.__ready && window.__wce?.state?.library?.demo &&
            window.__wce.sessions.length && document.getElementById('nav-sessions')
        """)
        wait('显示 Mac 备份入口', """
            navigator.platform.startsWith('Mac') && !document.querySelector('[data-window-edge]') &&
            document.body.innerText.includes('打开备份')
        """)
        result['direct_bridge'] = window.evaluate_js == window.run_js
        # Only exercise the batch export button in the builder's isolated profile.
        output = directory/'exports'
        if window.run_js('window.__wce.state.export_dir') != str(output):
            raise RuntimeError('自检仅允许使用临时导出目录。')
        window.run_js("document.getElementById('nav-sessions').click()")
        wait('打开会话列表', """[...document.querySelectorAll('button')].some(b => b.textContent.trim() === '导出')""")
        window.run_js("window.__wce.showPreview('demo_design@chatroom')")
        wait('预览演示消息', """document.querySelector('[role=dialog]')?.textContent.includes('周末的天气看起来不错')""")
        window.run_js('window.__wce.closePreview()')
        wait('关闭预览', """!document.querySelector('[role=dialog]')""")
        window.run_js("window.__wce.chooseItems(['demo_design@chatroom','demo_lin'])")
        submit = """[...document.querySelectorAll('[role=dialog] button')]
            .find(b => b.textContent.trim() === '开始批量导出' && !b.disabled)"""
        wait('准备批量导出', submit)
        window.run_js(submit + '.click()')
        wait('导出两份会话', """window.__wce.state.tasks.some(t =>
            t.kind === 'export' && t.status === 'completed' && t.session_exported === 2)""")
        if len(list(output.glob('*/*/index.html'))) != 2 or not any(output.glob('*/index.html')):
            raise RuntimeError('缺少 HTML 会话或归档目录。')
        result.update(ok=True, webview=True)
    except Exception as error:
        result['error'] = str(error)
    finally:
        try:
            report.write_text(json.dumps(result, ensure_ascii=False), encoding='utf8')
        finally:
            window.destroy()
