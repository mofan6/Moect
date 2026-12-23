"""Build and exercise a native bundle (arm64 or x86_64) from the local checkout."""
import argparse
import json
import os
import platform
import plistlib
import subprocess
import sys
import tempfile
from pathlib import Path
from html.parser import HTMLParser

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from core.version import TUTORIAL_REVISION, VERSION  # noqa: E402

BUNDLE_ID = 'io.github.mofan6.moect'
RESOURCES = ('ui-qce', 'ui', 'THIRD_PARTY_LICENSES', 'LICENSE')
ARCH = platform.machine()


class PageAssets(HTMLParser):
    def __init__(self):
        super().__init__()
        self.files = []

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'link'):
            url = dict(attrs).get('src' if tag == 'script' else 'href')
            if url:
                self.files.append(url)


def check_platform():
    if sys.platform != 'darwin' or ARCH not in ('arm64', 'x86_64') or int(platform.mac_ver()[0].split('.')[0]) < 14:
        raise SystemExit('请在 macOS 14 或更高版本的 Apple Silicon 或 Intel Mac 上运行。')
    # A native shell can still select an Intel Python or reuse a mismatched venv.
    flags = os.environ.get('ARCHFLAGS')
    translated = ARCH == 'x86_64' and subprocess.check_output(
        ['/usr/sbin/sysctl', '-in', 'sysctl.proc_translated']).strip() == b'1'
    if translated or (flags and flags.split() != ['-arch', ARCH]):
        raise SystemExit('Python 架构与本机不符。请使用原生 Python 3.11，移走旧的 .venv-mac 后重新构建。')


def check_input():
    page = ROOT/'ui-qce'/'index.html'
    assets = PageAssets()
    assets.feed(page.read_text(encoding='utf8'))
    for suffix in ('.css', '.js'):
        if not any(path.endswith(suffix) for path in assets.files):
            raise ValueError(f'缺少前端资源 {suffix}')
    for path in [*RESOURCES, 'edge_app.py', 'requirements.txt', 'core/finder_backup.py', 'core/macos.py',
                 'tests/test_macos.py', 'tests/test_mcp_server.py', 'scripts/icon.ico', 'ui/viewer.html', 'ui/collection.html',
                 'ui/favorites.html', 'mcp_server.py', *('ui-qce/'+s for s in assets.files)]:
        if not (ROOT/path).exists():
            raise FileNotFoundError(path)
    for name in ('report.js', 'report.css'):
        source = ROOT/'frontend/src/annual'/name
        if (page.parent/'annual'/name).read_text(encoding='utf8') != source.read_text(encoding='utf8'):
            raise ValueError(f'年报模板 {name} 与源码不一致，请重新构建前端。')
    if json.loads((ROOT/'frontend/package.json').read_text(encoding='utf8'))['version'] != VERSION:
        raise ValueError('前端与主程序版本不一致。')
    scripts = ''.join((page.parent/name).read_text(encoding='utf8') for name in assets.files if name.endswith('.js'))
    if 'open_backup' not in scripts or 'github_check' not in scripts:
        raise ValueError('请先重新构建包含 Mac 备份和更新入口的前端。')


def run(*args, timeout=900, **kwargs):
    return subprocess.run(args, check=True, cwd=ROOT, timeout=timeout, **kwargs)


def bundle(staging):
    out = staging/'dist'
    command = [sys.executable, '-m', 'PyInstaller', '--noconfirm', '--windowed', '--onedir',
               '--name', 'Moect', '--target-arch', ARCH, '--osx-bundle-identifier', BUNDLE_ID,
               '--icon', str(ROOT/'scripts/icon.ico'), '--workpath', staging/'work', '--specpath', staging,
               '--distpath', out, '--hidden-import', 'webview.platforms.cocoa',
               '--collect-data', 'webview', '--collect-all', 'imageio_ffmpeg',
               '--collect-all', 'pysilk', '--collect-all', 'pilk', '--copy-metadata', 'pilk', '--recursive-copy-metadata', 'mcp']
    for name in RESOURCES:
        target = name if (ROOT/name).is_dir() else '.'
        command.extend(['--add-data', f'{ROOT/name}:{target}'])
    for module in ('PySide6', 'PyQt5', 'PyQt6', 'tkinter', 'wx4.key', 'wx4.paths', 'wx4.decrypt',
                   'core.edge_chrome', 'core.windows_shell', 'webview.platforms.winforms',
                   'tests', 'webview.platforms.edgechromium', 'webview.platforms.qt', 'webview.platforms.gtk'):
        command.extend(['--exclude-module', module])
    run(*command, ROOT/'edge_app.py')
    app = out/'Moect.app'
    info = app/'Contents/Info.plist'
    metadata = plistlib.loads(info.read_bytes())
    metadata.update(CFBundleShortVersionString=VERSION, CFBundleVersion=VERSION,
                    LSMinimumSystemVersion='14.0', NSHighResolutionCapable=True,
                    NSAppTransportSecurity={'NSAllowsLocalNetworking': True},
                    NSDocumentsFolderUsageDescription='读取你选择的本地备份，并将归档保存到导出目录。')
    info.write_bytes(plistlib.dumps(metadata))
    run('/usr/bin/codesign', '--force', '--sign', '-', app)
    run('/usr/bin/codesign', '--verify', '--deep', '--strict', app)
    return app


def verify(app, folder):
    program = app/'Contents/MacOS/Moect'
    run('/usr/bin/lipo', program, '-verify_arch', ARCH)
    profile = folder/'state'
    profile.mkdir()
    (profile/'config.json').write_text(json.dumps({
        'tutorials_seen': {'app': TUTORIAL_REVISION}, 'export_dir': str(folder/'exports')
    }), encoding='utf8')
    for flag, argument, report in [
        ('--self-check', folder/'dependencies.json', folder/'dependencies.json'),
        ('--smoke', folder, folder/'window.json'),
    ]:
        try:
            run(program, '--data-dir', profile, '--demo', flag, argument, timeout=90)
        finally:
            if report.is_file():
                print(report.read_text(encoding='utf8'), flush=True)
        if not report.exists() or not json.loads(report.read_text(encoding='utf8'))['ok']:
            raise RuntimeError(f'Mac 自检未通过 {flag}')
    request = {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {
        'protocolVersion': '2025-06-18', 'capabilities': {},
        'clientInfo': {'name': 'MoectSmoke', 'version': VERSION}}}
    result = run(program, '--mcp', '--data-dir', profile, input=json.dumps(request)+'\n',
                 stdout=subprocess.PIPE, encoding='utf8', timeout=40)
    if not any('serverInfo' in json.loads(line).get('result', {}) for line in result.stdout.splitlines() if line):
        raise RuntimeError('MCP 初始化失败。')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--check-input', action='store_true')
    args = parser.parse_args()
    if sys.platform == 'darwin' or not args.check_input:
        check_platform()
    check_input()
    output = ROOT/'dist'
    dest = output/'Moect.app'
    name = f'Moect-{VERSION}-macOS-{ARCH}.zip'
    if dest.exists() or (output/name).exists():
        raise FileExistsError(f'请先移走 dist 中的 Moect.app 和 {name}。')
    if args.check_input:
        print(f'Moect {VERSION} · 已检查 Mac 构建输入文件。')
        return
    run(sys.executable, '-m', 'unittest', 'tests.test_macos', 'tests.test_mcp_server')
    output.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output, prefix='mac-build-') as stage:
        staging = Path(stage)
        app = bundle(staging)
        verify(app, staging)
        run('/usr/bin/ditto', '-c', '-k', '--keepParent', app, staging/name)
        run('/usr/bin/unzip', '-tq', staging/name)
        if dest.exists() or (output/name).exists():
            raise FileExistsError('构建过程中发现同名文件，已停止以保护现有文件。')
        app.rename(dest)
        (staging/name).rename(output/name)
        print(f'构建和自检完成\n{dest}\n{output/name}')


if __name__ == '__main__':
    main()
