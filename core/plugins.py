"""Official plugin manager. Only the host's catalog grants permission to load code."""
import hashlib
import json
import os
import platform
import shutil
import stat
import sys
import tempfile
import threading
import time
import urllib.request
import zipfile
from contextlib import contextmanager, nullcontext
from http.client import IncompleteRead
from pathlib import Path
from urllib.parse import urljoin

from .online_protocol import digest, file_hash, signed_payload, version, web_url
from .paths import atomic_write_bytes, is_link
from .plugin_catalog import CATALOG_PATH, MAX_CATALOG, MAX_ZIP, parse_catalog, read_theme_receipt, release_urls, theme_spec
from .plugin_spec import MAX_LICENSE, MAX_THEME, validate_compatibility, validate_id, validate_theme, validate_license
from .plugin_manifest import OFFLINE_PACKAGES
from .plugin_registry import CATALOG, package_filename, registered, release_path, release_url, scripts_match
from .storage import file_entries
from .version import VERSION
from . import plus_catalog as plus, plugin_contract as contract
from .plugin_catalog import public_manifest, PUBLIC_RECIPES
from .plugin_access import Access, LOCKED, UNREACHABLE

INVALID = '插件文件不完整、版本不匹配或校验失败，请重新下载官方插件包。'
NO_SPACE = '插件安装空间不足，请清理磁盘后重试。'
BUSY = '插件正在安装或有任务正在使用它，请稍后再试。'
FOREIGN = '插件目录中有其他文件，请先将它们移出，再重试。'
NETWORK = '下载失败或网络超时，请重试，或从 GitHub 下载插件压缩包后导入。'
WITHDRAWN = '此插件已下架。'
CHANGED = '可用版本已变化，请重新检查插件更新。'
CHECK_FAILED = '暂时无法确认插件的上架状态，请联网后重试。'
INCOMPATIBLE = '该插件与当前 Moect 版本不兼容，插件的下个版本可能会兼容。'
ARCHITECTURE = '该插件暂不支持当前系统架构。'
UPGRADE = '此插件需要新版 Moect，请先更新主程序。'
PLUGIN_API = 1
BLOCK = 1024 * 1024
PART_SIZE = 20 * BLOCK


# A channel only serves packages for the same host interface and file layout.
RECEIPT = '.moect-release.json'
MAX_RECEIPT = 128 * 1024
LOCAL = 'local.'  # A dot is not permitted in a catalog ID.


def read_release(raw, key, public_key):
    if len(raw) > MAX_RECEIPT:
        raise ValueError(INVALID)
    data = signed_payload(json.loads(raw), public_key)
    if not isinstance(data, dict) or data.get('schema') != 'moect-plugin-v1' or data.get('id') != key:
        raise ValueError(INVALID)
    withdrawn = data.get('withdrawn', False)
    if type(withdrawn) is not bool:
        raise ValueError(INVALID)
    base = registered(key)
    package = data.get('package')
    if not isinstance(package, dict):
        raise ValueError(INVALID)
    number, size, files = (package.get(k) for k in ('version', 'size', 'files'))
    filename = package_filename(key, number)
    if (package.get('filename') != filename or type(size) is not int
            or not 0 < size <= 2**31 or not isinstance(files, dict) or files.keys() != base['files'].keys()):
        raise ValueError(INVALID)
    checked = {}
    for name, entry in files.items():
        if (not isinstance(entry, list) or len(entry) != 2 or type(entry[0]) is not int
                or not 0 <= entry[0] <= 2**31):
            raise ValueError(INVALID)
        checked[name] = (entry[0], digest(entry[1]))
    if number == base['version'] and (
            package.get('sha256') != base['sha256'] or checked != base['files'] or size != base['size']):
        raise ValueError(INVALID)
    return dict(base, id=key, version=number, filename=filename, size=size, sha256=digest(package.get('sha256')),
                compatibility=validate_compatibility(package.get('compatibility', {})),
                files=checked, receipt=raw, withdrawn=withdrawn)


def incompatibility(spec):
    # Existing v1 packages predate the optional bounds. Never compare the plugin's
    # own version to Moect's version or infer a conflict from an app upgrade.
    if spec.get('id') in CATALOG and not scripts_match(spec['id'], spec['files']):
        return INCOMPATIBLE
    rule = spec.get('compatibility', {})
    if spec.get('listingOnly') or rule.get('api',1)>PLUGIN_API:
        return UPGRADE
    if 'platforms' in rule and runtime_tag() not in rule['platforms']:
        return ARCHITECTURE
    if (rule.get('api', 1) != PLUGIN_API
            or ('minMoect' in rule and version(VERSION) < version(rule['minMoect']))
            or ('maxMoect' in rule and version(VERSION) > version(rule['maxMoect']))):
        return INCOMPATIBLE
    return ''


def details(spec):
    fields = ('version', 'size', 'name', 'description', 'type', 'author', 'source', 'light', 'dark', 'local', 'paid', 'preview')
    reason = incompatibility(spec)
    try:
        selected = platform_files(spec)
    except ValueError:
        selected = {}
        reason = ARCHITECTURE
    minimum=spec.get('compatibility',{}).get('minMoect')
    needs=reason==UPGRADE or bool(reason==INCOMPATIBLE and minimum and version(minimum)>version(VERSION))
    kind=spec.get('type') or ('voice' if spec.get('id')=='sensevoice' else '')
    return dict(installedSize=sum(x[0] for x in selected.values()), supported=not reason, incompatibility=reason,
                needsUpgrade=needs,listingOnly=bool(spec.get('listingOnly')),
                permissions=[] if spec.get('listingOnly') else contract.PERMISSIONS.get(kind,[]),
                **{field: spec[field] for field in fields if field in spec})


def package_parts(spec):
    """Shared with the standalone R2 publishing script. Each key is immutable."""
    for index, offset in enumerate(range(0, spec['size'], PART_SIZE)):
        yield (f"plugins/{spec['sha256']}/{spec['filename']}.part{index:03}",
               min(PART_SIZE, spec['size'] - offset))


def _sample_download(previous, received, total, retry=False):
    """Measure new bytes only. Resume offsets and discarded chunks are not throughput."""
    now = time.monotonic()
    rate = 0
    if previous and not retry and received >= previous['received']:
        elapsed = now - previous['at']
        if elapsed < .5 and received < total:
            return None
        if .5 <= elapsed < 5:
            recent = (received - previous['received']) / elapsed
            rate = round(.7 * previous['rate'] + .3 * recent if previous['rate'] else recent)
    return dict(received=received, total=total, rate=rate, retry=retry, at=now)


def _part_blocks(opener, request, size, deadline):
    with opener.open(request, timeout=12) as response:
        if response.status != 200 or response.headers.get('Content-Length', str(size)) != str(size):
            raise ValueError(NETWORK)
        while size:
            block = response.read1(min(256 * 1024, size))
            if time.monotonic() > deadline:
                raise ValueError(NETWORK)
            if not block:
                raise ConnectionError()
            size -= len(block)
            yield block
        if response.read(1):
            raise ValueError(INVALID)


def runtime_tag():
    if sys.maxsize <= 2**32 or sys.byteorder != 'little':
        return None
    if sys.platform == 'win32':
        # An x64 process on Windows ARM needs x64 DLLs, even on an ARM64 host.
        from sysconfig import get_platform
        return 'win-x64' if get_platform() == 'win-amd64' else None
    arch = {'amd64': 'x64', 'x86_64': 'x64', 'arm64': 'arm64', 'aarch64': 'arm64'}.get(platform.machine().lower())
    if not arch:
        return None
    if sys.platform == 'darwin':
        return 'mac-universal'
    if sys.platform == 'linux':
        return 'linux-'+arch


def platform_files(spec):
    """Pure data packages need no native runtime. Native ones must match this process."""
    files = spec['files']
    native = {k for k in files if k.startswith('runtime/')}
    if not native:
        return files
    wanted = {k for k in native if k.startswith(f'runtime/{runtime_tag()}/')}
    if not wanted:
        raise ValueError(ARCHITECTURE)
    return {k: v for k, v in files.items() if k not in native or k in wanted}


def _inventory(root, spec):
    """Use the same link-safe walk as storage. Never remove files we do not own."""
    result = {}
    for path, info in file_entries(root, lambda: None):
        if path.name in ('.DS_Store', 'Thumbs.db', 'desktop.ini'):
            continue
        name = path.relative_to(root).as_posix()
        if name == RECEIPT and not spec.get('local'):
            continue
        if name not in spec['files']:
            raise ValueError(FOREIGN)
        result[name] = info.st_size
    return result


def _check_installed(root, spec, files):
    if _inventory(root, spec) != {name: size for name, (size, _) in files.items()}:
        raise ValueError(INVALID)


def _pinned(key, number):
    base = CATALOG[key]
    if number == base['version']:
        return dict(base, id=key)
    previous = OFFLINE_PACKAGES.get(key, {}).get(number)
    if previous:
        return dict(previous, id=key, name=base['name'], description=base['description'])


def _installed_official(root, key, spec):
    found, number = _identity(root)
    if found != key:
        raise ValueError(INVALID)
    if 'receipt' not in spec:
        spec = _pinned(key, number) or spec
    actual = _inventory(root, spec)
    info = details(spec)
    # An older manually imported package might not carry a signed receipt.
    # Never execute its code against the hashes of a different pinned version.
    if 'receipt' not in spec and version(number) < version(spec['version']):
        return spec, dict(info, version=number, installedSize=sum(actual.values()),
                          supported=False, incompatibility=INCOMPATIBLE)
    if number != spec['version']:
        raise ValueError(INVALID)
    if (info['incompatibility'] == ARCHITECTURE or
            any(n.startswith('runtime/') and not n.startswith(f'runtime/{runtime_tag()}/') for n in actual)):
        return spec, dict(info, installedSize=sum(actual.values()), supported=False, incompatibility=ARCHITECTURE)
    if actual != {name: entry[0] for name, entry in platform_files(spec).items()}:
        raise ValueError(INVALID)
    # Verify small packages in full. Large models are verified by the worker
    # before use, so startup only reads the manifest and executable scripts.
    for name in actual:
        if info['installedSize'] > BLOCK and name != 'plugin.json' and not name.endswith(('.py', '.js')):
            continue
        if file_hash(_regular(root, name)) != spec['files'][name][1]:
            raise ValueError(INVALID)
    return spec, info


def _regular(root, name):
    path = root / name
    if not path.is_file() or path.resolve() != path or is_link(path):
        raise ValueError(INVALID)
    return path


def _folder(path):
    if not (path/'plugin.json').is_file():
        # A ZIP extracted by the OS can introduce one extra enclosing folder.
        candidates = [p for p in path.iterdir() if p.is_dir() and not is_link(p) and (p/'plugin.json').is_file()]
        if len(candidates) != 1:
            raise ValueError('请选择包含 plugin.json 的插件文件夹。')
        path = candidates[0]
    return path


def _zip_index(package):
    entries = {}
    for item in package.infolist():
        parts = item.filename.rstrip('/').split('/')
        if (len(parts) > 10 or any(p in ('', '.', '..') or ':' in p or '\\' in p for p in parts)
                or stat.S_ISLNK(item.external_attr >> 16) or item.flag_bits & 1):
            raise ValueError(INVALID)
        if item.is_dir() or parts[0] == '__MACOSX' or parts[-1] == '.DS_Store':
            continue
        if item.filename in entries:
            raise ValueError(INVALID)
        entries[item.filename] = item
    manifests = [n for n in entries if n.split('/')[-1] == 'plugin.json']
    if len(manifests) != 1:
        raise ValueError('此压缩包中没有可识别的 Moect 插件。')
    prefix = manifests[0][:-len('plugin.json')]
    if prefix.count('/') > 1 or any(not n.startswith(prefix) for n in entries):
        raise ValueError(INVALID)
    return {n[len(prefix):]: v for n, v in entries.items()}


@contextmanager
def package_files(source, limit=2**31):
    if source.is_dir():
        root = _folder(source)
        yield lambda name: _regular(root, name).open('rb'), None
    else:
        if not source.is_file() or source.stat().st_size > limit:
            raise ValueError(INVALID)
        with zipfile.ZipFile(source) as package:
            entries = _zip_index(package)
            yield lambda name: package.open(entries[name]), entries


def _local_theme(source):
    """User-selected colors only. Never load a runtime or trust a URL from a local file."""
    limits = {'plugin.json': MAX_THEME, 'LICENSE': MAX_LICENSE}
    with package_files(source, MAX_ZIP) as (read, entries):
        names = entries if entries is not None else _inventory(_folder(source), {'files': limits, 'local': True})
        if names.keys() != limits.keys():
            raise ValueError('本地配色主题只接受 plugin.json 和 LICENSE。')
        data = {}
        for name, limit in limits.items():
            with read(name) as f:
                data[name] = f.read(limit+1)
    theme = validate_theme(data['plugin.json'])
    validate_license(data['LICENSE'])
    files = {name: (len(raw), hashlib.sha256(raw).hexdigest()) for name, raw in data.items()}
    size = source.stat().st_size if entries is not None else sum(map(len, data.values()))
    return dict(theme, local=True, size=size, files=files)


def _identity(source):
    try:
        with package_files(source) as (read, _), read('plugin.json') as f:
            manifest = json.loads(f.read(4097))
        key = manifest.get('id') if isinstance(manifest, dict) else None
        if isinstance(key, str):
            if key not in CATALOG and not plus.paid(key):
                validate_id(key)
            version(manifest.get('version'))
            return key, manifest['version']
    except (OSError, ValueError, KeyError, TypeError, RecursionError, RuntimeError, zipfile.BadZipFile):
        pass
    raise ValueError('未识别到兼容的官方插件，请检查插件包和版本。')


def inspect_package(source, specs=None):
    key, number = _identity(source)
    if (specs or CATALOG).get(key, {}).get('version') != number:
        raise ValueError(INVALID)
    return key


def verify_files(source, spec, *, target=None, progress=lambda n: None, all_platforms=False):
    """Never extract an archive path or accept hashes supplied by a package."""
    files = spec['files'] if all_platforms else platform_files(spec)
    if target is None:
        _check_installed(source, spec, files)
    elif not spec.get('paid') and any(name.endswith('.js') for name in files):
        if source.is_dir():
            _check_installed(_folder(source), spec, files)
        elif source.stat().st_size != spec['size'] or file_hash(source) != spec['sha256']:
            raise ValueError(INVALID)
    total = 0
    # GitHub source archives may add a long enclosing folder to small themes.
    if spec.get('paid'):
        limit = plus.MAX_PREVIEW if spec.get('preview') else spec['size'] * 2
        if source.is_dir() and target is not None:
            actual = _inventory(_folder(source), spec)
            if all(actual!={k:v[0] for k,v in selected.items()} for selected in (files,spec['files'])):
                raise ValueError(INVALID)
    else:
        limit = MAX_ZIP if spec.get('type') in PUBLIC_RECIPES or spec.get('type') == 'theme' else spec['size'] * 2
    with package_files(source, limit) as (read, entries):
        if entries is not None and spec.get('preview'):
            if RECEIPT not in entries or entries[RECEIPT].file_size>32768:
                raise ValueError(INVALID)
            with read(RECEIPT) as f:
                if plus.receipt(json.loads(f.read(32769)))!=spec:
                    raise ValueError(INVALID)
            entries.pop(RECEIPT)
        if entries is not None and set(entries) != set(spec['files']):
            raise ValueError(INVALID)
        for name, (size, digest) in files.items():
            if entries is not None and entries[name].file_size != size:
                raise ValueError(INVALID)
            checksum = hashlib.sha256()
            remaining = size
            with read(name) as src:
                if target:
                    path = target/name
                    path.parent.mkdir(exist_ok=True, parents=True)
                with path.open('xb') if target else nullcontext() as out:
                    while remaining:
                        block = src.read(min(BLOCK, remaining))
                        if not block:
                            raise ValueError(INVALID)
                        checksum.update(block)
                        if out:
                            out.write(block)
                        remaining -= len(block)
                        total += len(block)
                        progress(total)
                    if src.read(1) or checksum.hexdigest() != digest:
                        raise ValueError(INVALID)


class Plugins:
    def __init__(self, service):
        self.service = service
        self.root = service.root.resolve()/'plugins'
        self.lock = service.lock
        self.operation = None
        self.failure = None
        self.started = False
        self.active = {}
        self.official = {key: dict(spec, id=key) for key, spec in CATALOG.items()}
        self.offers = {}
        self.states = {}
        self.catalog = {}
        self.release_urls = {}
        self.revision = 0
        self.pending = {}
        self.access = Access(service.root)
        self._resume = {}
        self.plus_started = False
        self.check_results = {}
        self.checked_at = 0
        self.plus_catalog = {}
        self.plus_revision = -1
        self._has_calendar = False
        self.plus_cache = self.access.path/'catalog.json'
        self.readers = {}
        self.decorations = {}
        self.cache = service.root/'online'/'plugin-catalog.json'
        self._recover_updates()
        for key, base in self.official.items():
            self._restore(key, base)
        self._restore_themes()
        self._restore_releases()
        try:
            self._apply_plus(*plus.cached(self.plus_cache))
        except (OSError,ValueError,KeyError,TypeError,AttributeError,RecursionError):
            pass

    def _recover_updates(self):
        # A process exit between the two directory renames must not lose the
        # installed version. Normal startup still verifies the recovered receipt.
        try:
            if is_link(self.root) or not self.root.is_dir() or self.root.resolve()!=self.root:
                return
            backups = tuple(self.root.glob('.rollback-*'))
        except OSError:
            return
        for backup in backups:
            try:
                if is_link(backup) or not backup.is_dir():
                    continue
                _regular(backup, 'plugin.json')
                key, _ = _identity(backup)
                if not key or backup.name != '.rollback-'+key or Path(key).name!=key:
                    continue
                dest = self.root/key
                if os.path.lexists(dest):
                    # Commit completed before cleanup. Never overwrite either copy.
                    backup.rename(self.root/('.recovered-'+os.urandom(12).hex()))
                else:
                    backup.rename(dest)
            except (OSError, ValueError):
                continue

    def _restore(self, key, base):
        root = self.root/key
        installed = False
        error = ''
        spec = base
        info = details(base)
        if not base.get('listingOnly') and os.path.lexists(root):
            try:
                if key in CATALOG and (root/RECEIPT).exists():
                    with _regular(root, RECEIPT).open('rb') as stream:
                        spec = read_release(stream.read(MAX_RECEIPT+1), key, self.public_key)
                if key in CATALOG:
                    spec, info = _installed_official(root, key, spec)
                else:
                    if not spec.get('local') and inspect_package(root, {key: spec}) != key:
                        raise ValueError(INVALID)
                    if spec.get('paid'):
                        _check_installed(root, spec, platform_files(spec))
                        content = plus.content(root, spec)
                        if spec.get('type')=='theme':
                            self.decorations[key] = content
                    else:
                        verify_files(root, spec)
                        if spec.get('type') in PUBLIC_RECIPES:
                            plus.content(root,spec)
                installed = True
            except (OSError, ValueError, RecursionError) as exc:
                spec = base
                error = FOREIGN if str(exc) == FOREIGN else '插件文件缺失或版本不兼容，请重新安装。'
        self.active[key] = spec
        self.states[key] = dict(id=key, installed=installed,
            enabled=installed and info['supported'] and not self._disabled(key).exists(),
            phase='error' if error else 'idle', progress=0, error=error,
            checking=False, checkError='', checkedAt=0, updateVersion='',
            **info)

    @property
    def public_key(self):
        return self.service.online.config.get('public_key')

    def _restore_themes(self):
        # Restore independent receipts even when offline or the catalog has changed.
        try:
            paths = list(self.root.iterdir()) if self.root.is_dir() and not is_link(self.root) else ()
        except OSError:
            paths = ()
        for path in paths:
            try:
                if path.name.startswith(LOCAL) and path.is_dir() and not is_link(path):
                    local = _local_theme(path)
                    if path.name == LOCAL + local['id']:
                        self._restore(path.name, local)
                    continue
                if plus.paid(path.name):
                    with _regular(path, RECEIPT).open('rb') as stream:
                        spec = plus.receipt(json.loads(stream.read(32769)))
                    if spec['id']==path.name:
                        self._restore(path.name, spec)
                        self.states[path.name]['unlisted'] = True
                    continue
                validate_id(path.name)
                with _regular(path, RECEIPT).open('rb') as stream:
                    spec = read_theme_receipt(stream.read(16385), path.name, self.public_key)
                self._restore(path.name, spec)
            except (OSError, ValueError, KeyError, IndexError, AttributeError, TypeError, RecursionError):
                continue
        try:
            with self.cache.open('rb') as stream:
                self._apply_catalog(*self._prepare_catalog(parse_catalog(stream.read(MAX_CATALOG+1), self.public_key)))
        except (OSError, ValueError, RecursionError):
            pass

    def _prepare_catalog(self, data):
        # Verify all receipts outside the UI lock.
        catalog = {key: theme_spec(key, entry) for key, entry in data['plugins'].items() if not entry['withdrawn']}
        for key, spec in catalog.items():
            if not spec.get('listingOnly'):
                read_theme_receipt(spec['receipt'],key,self.public_key)
        return data['revision'], catalog, release_urls(data)

    def _apply_catalog(self, revision, catalog, urls):
        if revision < self.revision:
            raise ValueError('插件目录版本过旧。')
        if revision == self.revision:
            if catalog != self.catalog or urls != self.release_urls:
                raise ValueError(CHANGED)
            return False
        self._validate_channel(catalog)
        self.revision = revision
        self.release_urls = urls
        self.catalog = catalog
        for key, spec in self.catalog.items():
            if key not in self.states:
                self._restore(key, spec)
        for key in list(self.states):
            if key not in self.official and not plus.paid(key) and not (self.operation and self.operation[0] == key):
                self._reconcile(key)
        return True

    def _validate_channel(self, catalog):
        # IDs remain bound to the same capability. Neither changing metadata nor
        # raising a catalog revision authorizes a same-version code replacement.
        for key, spec in catalog.items():
            for previous in (self.active.get(key), self.plus_catalog.get(key) or self.catalog.get(key)):
                if not previous:
                    continue
                if previous.get('type') != spec.get('type'):
                    raise ValueError(CHANGED)
                if (previous.get('sha256') and spec.get('sha256') and previous['version']==spec['version']
                        and previous['sha256'] != spec['sha256']):
                    raise ValueError(CHANGED)

    def _apply_plus(self, revision, store, specs, window):
        if revision < self.plus_revision:
            raise ValueError(CHANGED)
        self._validate_channel(specs)
        self.plus_revision = revision
        self.access.store = store
        self._has_calendar = window is not None
        self.access.offer = window or plus.access.Offer()
        self.plus_catalog = specs
        self._index_partials()
        for key, spec in specs.items():
            if key not in self.states:
                self._restore(key, spec)
        for key in list(self.states):
            if plus.paid(key) and not (self.operation and self.operation[0] == key):
                self._reconcile(key)

    def _refresh_plus(self):
        from .plugin_access import private_write
        # Older cached catalogs predate the signed promotion calendar.
        revision = self.plus_revision if self._has_calendar else -1
        dates = []
        update = plus.fetch(revision, dates.append)
        with self.lock:
            if self.service._closed:
                return False
            if update is not None:
                raw, data = update
                if data[0] == self.plus_revision and (data[2] != self.plus_catalog or
                        (self._has_calendar and data[3] != self.access.offer)):
                    raise ValueError(CHANGED)
                if self.plus_revision != data[0] or not self._has_calendar:
                    self._apply_plus(*data)
                    private_write(self.plus_cache, raw)
            elif revision != self.plus_revision:
                return True
            if dates:
                self.access.sync_clock(dates[0])
        return True

    def start_plus(self):
        with self.lock:
            if self.plus_started or self.service._closed:
                return
            self.plus_started = True
            self.access.watch()
            self._queue_check(plus.CHANNEL)

    def _reconcile(self, key):
        item = self.states[key]
        if item.get('local') and item['installed']:
            return
        listing = self.official if key in CATALOG else self.plus_catalog if plus.paid(key) else self.catalog
        spec = listing.get(key)
        self.offers.pop(key, None)
        item.update(unlisted=not spec or bool(spec.get('withdrawn')), updateVersion='', updateIssue='', updateNeedsUpgrade=False, releaseUrl='')
        if item['unlisted']:
            if not item['installed'] and key not in CATALOG:
                self.states.pop(key)
                self.active.pop(key)
            return
        if not item['installed']:
            self.active[key] = spec
            item.update(**details(spec))
        elif version(spec['version']) > version(item['version']):
            info = details(spec)
            if info['supported']:
                self.offers[key] = spec
                item['updateVersion'] = spec['version']
            else:
                reason = ('新版不支持当前系统架构' if info['incompatibility']==ARCHITECTURE
                          else '新版需先更新 Moect' if info['needsUpgrade'] else '新版与当前 Moect 不兼容')
                item['updateNeedsUpgrade'] = info['needsUpgrade']
                item['updateIssue'] = f"v{spec['version']} · {reason}，已保留当前版本。"
        if not item['installed'] or item['updateVersion']:
            item['releaseUrl'] = self.release_urls.get(key, '')

    def start(self):
        """Once per desktop session, even if the WebView reloads."""
        with self.lock:
            if not self.started and not self.service._closed:
                self.started = True
                self._queue_public()

    def _queue_public(self):
        for channel in (None, *CATALOG):
            if self.service.online.configured:
                self._queue_check(channel)
            else:
                self.check_results[channel] = False

    def check_all(self):
        """A manual retry uses the same sources as startup, joining any in-flight checks."""
        with self.lock:
            if self.service._closed:
                raise ValueError(CHECK_FAILED)
            self._queue_public()
            self._queue_check(plus.CHANNEL)
            return {'ok': True, 'checkedAt': self.checked_at}

    def _queue_check(self, channel):
        # All themes share one catalog. Keep the in-flight entry until the response arrives.
        paid = channel == plus.CHANNEL
        idle = not any((key == plus.CHANNEL) == paid for key in self.pending)
        listeners = self.pending.setdefault(channel, set())
        if idle:
            # Two independent origins. Reuse the online pool and coalesce clicks
            # for each origin; one CDN timeout cannot stall the other catalog.
            try:
                self.service.online.pool.submit(self._run_checks, paid)
            except RuntimeError:
                self.pending.pop(channel,None)
                raise ValueError(CHECK_FAILED) from None
        return listeners

    def check(self, key):
        with self.lock:
            if self.service._closed or (not plus.paid(key) and not self.service.online.configured):
                raise ValueError(CHECK_FAILED)
            item = self.states.get(key)
            if item and (item.get('local') or item.get('preview')):
                raise ValueError('本地插件请通过本地导入更新。')
            if self.operation and self.operation[0] == key:
                raise ValueError(BUSY)
            # Manual checks join a pending request. Only their buttons show feedback.
            listeners = self._queue_check(plus.CHANNEL if plus.paid(key) else key if key in CATALOG else None)
            if item:
                item.update(checking=True, checkError='')
                listeners.add(key)
            return {'ok': True, 'checkedAt': item['checkedAt'] if item else 0}

    def _run_checks(self, paid=False):
        while True:
            with self.lock:
                if self.service._closed:
                    return
                channels = [key for key in self.pending if (key==plus.CHANNEL)==paid]
                if not channels:
                    return
                key = channels[0]
                previous = self.official.get(key)
            ok = False
            try:
                if key == plus.CHANNEL:
                    ok = self._refresh_plus()
                elif key is None:
                    ok = self._refresh_catalog()
                else:
                    spec = self._latest(key)
                    with self.lock:
                        if spec and not self.service._closed:
                            # A download may already have obtained a fresher listing.
                            if self.official[key] is previous:
                                self._apply_release(key, spec)
                            ok = True
            except Exception:
                # Network failures, malformed replies and timeouts are silent.
                # Never clear a known update or interrupt an installed plugin.
                pass
            with self.lock:
                if key not in self.pending:
                    return
                self.check_results[key] = ok
                for ident in self.pending.pop(key, ()):
                    item = self.states.get(ident)
                    if item and item['checking']:
                        item.update(checking=False, checkedAt=max(time.time(),item['checkedAt']+.001),
                                    checkError='' if ok else '检查失败，请稍后重试')
                if not self.pending:
                    self.checked_at = max(time.time(),self.checked_at+.001)
                if not any((k==plus.CHANNEL)==paid for k in self.pending):
                    return

    def _refresh_catalog(self):
        online = self.service.online
        try:
            url = urljoin(online.config['endpoint'], '/' + CATALOG_PATH)
            raw = online._bytes(url, MAX_CATALOG)
            prepared = self._prepare_catalog(parse_catalog(raw, self.public_key))
            with self.lock:
                if self.service._closed:
                    return False
                if self._apply_catalog(*prepared):
                    self.cache.parent.mkdir(exist_ok=True)
                    atomic_write_bytes(self.cache, raw)
            return True
        except (OSError, ValueError, RuntimeError, KeyError, IncompleteRead):
            return False  # Offline browsing keeps the last trusted catalog.

    def accents(self):
        with self.lock:
            return tuple(('plugin:'+key, spec['name'], spec['light'], spec['dark'])
                         for key, spec in self.active.items()
                         if spec.get('type') == 'theme' and self.enabled(key))

    def _reset_accent(self, key):
        changes={k:'inherit' for k in ('archive_style','annual_style') if self.service.config.get(k)==key}
        if self.service.config.get('accent') == 'plugin:'+key:
            from .plugin_features import base_accent
            changes['accent']=base_accent(self.service) if plus.paid(key) else 'violet'
        if changes:
            # The disabled marker or uninstall has already committed on disk.
            self.service.config.update(changes)
            try:
                self.service.save()
            except (OSError,ValueError):
                pass

    def _release_cache(self,key):
        return self.cache.parent/('plugin-'+key+'.json')

    def _restore_releases(self):
        # The pinned native catalog also needs an offline copy of its latest offer.
        for key in CATALOG:
            try:
                path=self._release_cache(key)
                with _regular(path.parent,path.name).open('rb') as stream:
                    spec=read_release(stream.read(MAX_RECEIPT+1),key,self.public_key)
                self._apply_release(key,spec,cache=False)
            except (OSError,ValueError,TypeError,KeyError,RecursionError):
                continue

    def _latest(self, key):
        online = self.service.online
        try:
            url = urljoin(online.config['endpoint'], '/' + release_path(key))
            return read_release(online._bytes(url, MAX_RECEIPT), key, self.public_key)
        except Exception:
            return None

    def _apply_release(self, key, spec, *, cache=True):
        # A local import may be in progress. Save the trusted listing independently
        # of the installed files and reconcile it when the operation finishes.
        if not spec['withdrawn'] and version(spec['version']) < version(CATALOG[key]['version']):
            return
        if cache and spec.get('receipt'):
            path=self._release_cache(key)
            try:
                path.parent.mkdir(exist_ok=True,parents=True)
                atomic_write_bytes(path,spec['receipt'])
            except OSError:
                pass
        self.official[key] = dict(self.official[key], withdrawn=True) if spec['withdrawn'] else spec
        if not self.operation or self.operation[0] != key:
            self._reconcile(key)

    def _disabled(self, key):
        return self.root/(key+'.disabled')

    def _index_partials(self):
        # Refresh on catalog / cache changes only. Snapshots must not walk the disk.
        self._resume = {p.stem: info.st_size for p, info in self.access.partials()}

    def download_cache(self,clear=False):
        with self.lock:
            if clear and self.operation:
                return 0
            total=0
            for path,info in self.access.partials():
                if clear:
                    try:
                        path.unlink()
                    except OSError:
                        continue
                total+=info.st_size
            if clear:
                self._index_partials()
            return total

    def snapshot(self):
        with self.lock:
            rows = [item.copy() for item in self.states.values()]
            for item in rows:
                sample = item.pop('_transfer', None)
                if sample and item['phase'] == 'downloading':
                    transfer = sample.copy()
                    if time.monotonic() - transfer.pop('at') >= 5:
                        transfer.update(rate=0, stalled=True)
                    item['transfer'] = transfer
                if item.get('paid'):
                    item.update(locked=not self.access.allows(item['id']), enabled=self.enabled(item['id']))
                    spec = self.plus_catalog.get(item['id'])
                    if spec and not spec.get('listingOnly') and (not item['installed'] or item['updateVersion']):
                        saved = self._resume.get(spec.get('sha256'), 0)
                        if 0 < saved < spec['size']:
                            item['resumeBytes'] = saved
                    continue
                if not (item.get('local') or item.get('unlisted') or item.get('listingOnly')) and (not item['installed'] or item['updateVersion']):
                    item['manualUrl'] = item.get('releaseUrl') or release_url(item['id'], item['updateVersion'] or item['version'])
            return rows

    def close(self):
        with self.lock:
            self.access.close()
            self.pending.clear()
            if self.operation:
                self.operation[1].set()

    @property
    def group_enabled(self):
        return self.service.config.get('group_annual_enabled', False) and self.access.allows(plus.access.GROUP_REPORT)

    def enabled(self, key):
        return bool(self.states.get(key, {}).get('enabled') and (not plus.paid(key) or self.access.allows(key)))

    def recipe(self, key):
        with self.lock:
            self._require(key)
            if not plus.paid(key) and self.active[key].get('type') not in PUBLIC_RECIPES:
                raise ValueError(INVALID)
            return plus.content(self.root/key,self.active[key])

    @contextmanager
    def reading(self, key):
        with self.lock:
            self._require(key)
            self.readers[key] = self.readers.get(key,0)+1
            spec = self.active[key]
        try:
            yield self.root/key, spec
        finally:
            with self.lock:
                self.readers[key] -= 1

    def require_voice(self, key=None):
        if key is None:
            key = self.service.config.get('voice_engine')
            if not self.enabled(key):
                key = 'sensevoice' if self.enabled('sensevoice') or not self.enabled('plus-zipformer') else 'plus-zipformer'
        if key not in ('sensevoice','plus-zipformer'):
            raise ValueError(INVALID)
        return self._require(key)

    def _require(self, key):
        if plus.paid(key):
            self.access.require(key)
        if self.operation and self.operation[0] == key:
            raise ValueError(BUSY)
        if key not in self.states:
            raise ValueError('当前版本不支持此插件。')
        if not self.states[key]['supported']:
            raise ValueError(self.states[key]['incompatibility'])
        if not self.states[key]['enabled']:
            raise ValueError(f"请先在「插件」中安装并启用{self.states[key]['name']}。")
        return key

    def transcription(self, job, check):
        if not job.get('plugin'):
            return nullcontext()
        from .transcription import Transcriber
        with self.lock:
            key = self.require_voice(job['plugin'])
            def check_access():
                check()
                if plus.paid(key):
                    self.access.require(key)
            return Transcriber(self.root/key, self.service.storage_root, job['session_scope'], check_access, self.active[key])

    def import_path(self, selected):
        source = Path(selected).resolve()
        key, number = _identity(source)
        with self.lock:
            if plus.paid(key):
                self.access.require(key)
                if key.startswith(plus.PREVIEW):
                    try:
                        with package_files(source,plus.MAX_PREVIEW) as (read,_), read(RECEIPT) as f:
                            spec=plus.receipt(json.loads(f.read(32769)))
                        if spec['id']!=key or spec['version']!=number or not spec.get('preview'):
                            raise ValueError()
                    except (OSError,KeyError,IndexError,TypeError,ValueError,RecursionError,zipfile.BadZipFile):
                        raise ValueError('预览包缺少签名或已被更改。') from None
                else:
                    spec = self.plus_catalog.get(key)
                if spec and spec.get('listingOnly'):
                    raise ValueError(UPGRADE)
                if not spec or spec['version']!=number:
                    raise ValueError('请先联网刷新付费插件目录，并导入已签名的当前版本。')
                item = self.states.get(key)
                if item and item['installed'] and version(number)<version(item['version']):
                    raise ValueError(INVALID)
                return self._manual(key, source, spec)
            if key in self.official:
                item = self.states[key]
                if item['installed'] and version(number) < version(item['version']):
                    raise ValueError(INVALID)
                # Manual downloads may be either the signed online version or the
                # original pinned ZIP. Never trust a checksum from the chosen ZIP.
                for spec in (self.official[key], self.active[key], _pinned(key, number)):
                    if spec and number == spec['version']:
                        return self.perform('plugin_install', {'id': key}, source, spec)
                raise ValueError(INVALID)
            if key in self.active and LOCAL + key not in self.active:
                action = 'plugin_install' if number == self.active[key]['version'] else 'plugin_update'
                return self.perform(action, {'id': key, 'version': number}, source)
        local = _local_theme(source)
        if (local['id'], local['version']) != (key, number):
            raise ValueError(INVALID)
        return self._manual(LOCAL + key, source, local)

    def _manual(self, key, source, local):
        with self.lock:
            if self.operation:
                raise ValueError(BUSY)
            if key not in self.active:
                self._restore(key, local)
            try:
                return self.perform('plugin_install', {'id': key}, source, local)
            except Exception:
                self._reconcile(key)
                raise

    def perform(self, action, payload, source=None, local=None):
        key = payload.get('id')
        with self.lock:
            if not isinstance(key, str) or key not in self.states:
                if isinstance(key, str) and action in ('plugin_install', 'plugin_update') and source is None:
                    raise ValueError('插件已下架或目录已变化，请刷新后重试。')
                raise ValueError('未知插件。')
            if action == 'plugin_check':
                return self.check(key)
            if action == 'plugin_cancel':
                if (self.operation and self.operation[0] == key
                        and self.states[key]['phase'] in ('downloading', 'verifying', 'installing')):
                    self.states[key]['phase'] = 'cancelling'
                    self.operation[1].set()
                return {'ok': True}
            if getattr(self.service, '_updating', False):
                raise ValueError('正在准备软件更新，请稍候。')
            if plus.paid(key) and action!='plugin_uninstall' and not (action=='plugin_toggle' and payload.get('enabled') is False):
                self.access.require(key)
            if (self.service._closed or self.operation or self.readers.get(key)
                    or any(job.get('plugin') == key and job['status'] in ('queued', 'running')
                           for job in self.service.config['tasks'])):
                raise ValueError(BUSY)
            item = self.states[key]
            if item.get('local') and action not in ('plugin_toggle', 'plugin_uninstall') and not local:
                raise ValueError('本地主题请通过本地导入更新。')
            if item.get('unlisted') and action in ('plugin_install', 'plugin_update') and source is None:
                raise ValueError(WITHDRAWN)
            self.root.mkdir(exist_ok=True)
            if is_link(self.root) or self.root.resolve() != self.root:
                raise ValueError('插件目录不可用。')
            if action == 'plugin_toggle':
                enabled = payload.get('enabled')
                if not item['installed'] or not isinstance(enabled, bool):
                    raise ValueError('请先安装插件。')
                if enabled and not item['supported']:
                    raise ValueError(item['incompatibility'])
                marker = self._disabled(key)
                if enabled:
                    if plus.paid(key):
                        plus.content(self.root/key, self.active[key])
                    marker.unlink(missing_ok=True)
                elif not marker.exists():
                    marker.touch(exist_ok=False)
                if not enabled:
                    if item.get('type')=='media' and getattr(self.service, 'scheduler', None):
                        self.service.scheduler.media.suspend(key)
                    self._reset_accent(key)
                item.update(enabled=enabled, phase='idle', error='')
            elif action in ('plugin_install', 'plugin_update', 'plugin_uninstall'):
                removing = action == 'plugin_uninstall'
                spec = local or self.active[key]
                if action == 'plugin_update':
                    spec = self.offers.get(key)
                    if not spec or item['checking'] or not item['installed'] or payload.get('version') != spec['version']:
                        raise ValueError(CHANGED)
                if not removing:
                    if item['installed'] and spec.get('type')!=self.active[key].get('type'):
                        raise ValueError(CHANGED)
                    reason = details(spec)['incompatibility']
                    if reason:
                        raise ValueError(reason)
                cancel = threading.Event()
                self.operation = (key, cancel)
                phase = 'removing' if removing else ('verifying' if source else 'downloading')
                item.update(phase=phase, error='', progress=0)
                try:
                    threading.Thread(target=self._run, args=(key, cancel, source, removing, spec),
                                     name='moect-plugin-installer', daemon=False).start()
                except RuntimeError:
                    self.operation = None
                    item['phase'] = 'idle'
                    raise
            else:
                raise ValueError('不支持的插件操作。')
            return {'ok': True}

    def _online_package(self, key, item, spec):
        # The page can stay open indefinitely. Its cached listing cannot authorize a download.
        if plus.paid(key):
            self.access.require(key)
            if not self._refresh_plus():
                raise ValueError(CHECK_FAILED)
            if self.plus_catalog.get(key) != spec:
                raise ValueError(CHANGED if key in self.plus_catalog else WITHDRAWN)
            return spec
        if key not in CATALOG:
            if not self._refresh_catalog():
                raise ValueError(CHECK_FAILED)
            with self.lock:
                current = self.catalog.get(key)
            if current != spec:
                raise ValueError(CHANGED if current else WITHDRAWN)
            return spec
        latest = self._latest(key)
        if not latest:
            raise ValueError(CHECK_FAILED)
        with self.lock:
            self._apply_release(key, latest)
        if latest['withdrawn']:
            raise ValueError(WITHDRAWN)
        if latest['sha256'] != spec['sha256'] and (item['installed'] or version(latest['version']) <= version(spec['version'])):
            raise ValueError(CHANGED)
        return latest

    def _download(self, spec, dest, step, report):
        if spec.get('paid'):
            return self.access.download(spec, dest, step, report)
        online = self.service.online
        opener = online._opener()
        checksum = hashlib.sha256()
        deadline = time.monotonic() + 1800
        with dest.open('xb') as out:
            for key, size in package_parts(spec):
                url = urljoin(online.config.get('endpoint', ''), '/'+key)
                req = urllib.request.Request(web_url(url, online.hosts),
                        headers={'User-Agent': 'Moect/'+VERSION, 'Accept-Encoding': 'identity'})
                start = out.tell()
                # Retry only the interrupted part, including its digest, without buffering it in RAM.
                for attempt in range(2):
                    report(start, bool(attempt))
                    digest = checksum.copy()
                    try:
                        for block in _part_blocks(opener, req, size, deadline):
                            digest.update(block)
                            out.write(block)
                            report(out.tell())
                        checksum = digest
                        break
                    except (ConnectionError, TimeoutError, IncompleteRead):
                        if attempt:
                            raise
                        out.seek(start)
        if checksum.hexdigest() != spec['sha256']:
            raise ValueError(INVALID)

    def _run(self, key, cancel, source, removing, spec):
        item = self.states[key]
        online = source is None and not removing
        error = ''
        def report(received, retry=False):
            if cancel.is_set():
                raise InterruptedError()
            total = spec['size']
            sample = _sample_download(item.get('_transfer'), received, total, retry)
            if sample:
                step('downloading', 80 * received / total, sample)

        def step(phase, number, sample=None):
            with self.lock:
                if cancel.is_set():
                    raise InterruptedError()
                if sample:
                    item['_transfer'] = sample
                item.update(phase=phase, progress=number)

        try:
            with tempfile.TemporaryDirectory(dir=self.root, prefix='.install-', ignore_cleanup_errors=True) as folder:
                stage = Path(folder)
                ready = stage/'ready'
                if not removing:
                    if source is None:
                        spec = self._online_package(key, item, spec)
                    info = details(spec)
                    if not info['supported']:
                        raise ValueError(info['incompatibility'])
                    installed_size = info['installedSize']
                    needed = installed_size + (spec['size'] if source is None else 0)
                    if spec.get('paid') and source is None:
                        needed -= self.access.available_bytes(spec)
                    if shutil.disk_usage(stage).free < needed + 8*BLOCK:
                        raise ValueError(NO_SPACE)
                    start = 0
                    if source is None:
                        source = stage/'download.zip'
                        self._download(spec, source, step, report)
                        start = 80
                    ready.mkdir()
                    step('verifying', start)
                    verify_files(source, spec, target=ready,
                        progress=lambda n: step('verifying', start+(98-start)*n//installed_size))
                    if not spec.get('local') and inspect_package(ready, {key: spec}) != key:
                        raise ValueError(INVALID)
                    if spec.get('paid'):
                        self.access.require(key)
                        if plus.receipt(json.loads(spec['receipt'])) != spec:
                            raise ValueError(INVALID)
                        content = plus.content(ready, spec)
                    elif key not in self.official and not spec.get('local'):
                        signed = read_theme_receipt(spec['receipt'], key, self.public_key)
                        theme = public_manifest((ready/'plugin.json').read_bytes())
                        if signed['type'] in PUBLIC_RECIPES:
                            plus.content(ready,signed)
                        validate_license((ready/'LICENSE').read_bytes())
                        if any(signed[k] != v for k, v in theme.items()):
                            raise ValueError(INVALID)
                    if 'receipt' in spec:
                        (ready/RECEIPT).write_bytes(spec['receipt'])
                    step('installing', 99)
                with self.lock:
                    if cancel.is_set():
                        return
                    if plus.paid(key) and not removing:
                        self.access.require(key)
                        if not spec.get('preview') and self.plus_catalog.get(key) != spec:
                            raise ValueError(CHANGED if key in self.plus_catalog else WITHDRAWN)
                    elif online:
                        listing = self.official if key in CATALOG else self.catalog
                        current = listing.get(key)
                        if not current or current.get('withdrawn'):
                            raise ValueError(WITHDRAWN)
                        if current != spec:
                            raise ValueError(CHANGED)
                    enable = not removing and not self._disabled(key).exists()
                    dest = self.root/key
                    backup = self.root/('.rollback-'+key)
                    if os.path.lexists(backup):
                        raise ValueError(FOREIGN)
                    replacing = not removing and item['installed'] and not spec.get('local')
                    old = backup if replacing else stage/'previous'
                    if os.path.lexists(dest):
                        _inventory(dest, self.active[key])
                        dest.rename(old)
                    try:
                        if not removing:
                            ready.rename(dest)
                        if removing or enable:
                            self._disabled(key).unlink(missing_ok=True)
                        if replacing and old.exists():
                            old.rename(stage/'previous')
                    except OSError:
                        if not removing and dest.exists():
                            dest.rename(ready)
                        if old.exists():
                            old.rename(dest)
                        raise
                    if (spec.get('type')=='media' and (removing or not item['installed'])
                            and getattr(self.service,'scheduler',None)):
                        self.service.scheduler.media.suspend(key, uninstall=True)
                    if removing:
                        self._reset_accent(key)
                        self.decorations.pop(key,None)
                    elif spec.get('paid') and spec.get('type')=='theme':
                        self.decorations[key] = content
                    self.active[key] = self.official.get(key, spec) if removing else spec
                    self.offers.pop(key, None)
                    item.update(installed=not removing, enabled=enable, checking=False, checkedAt=0,
                                updateVersion='', checkError='', **details(self.active[key]))
        except InterruptedError:
            if not cancel.is_set():
                error = NETWORK
        except ValueError as exc:
            error = str(exc) if str(exc) in (INVALID, NETWORK, NO_SPACE, FOREIGN, WITHDRAWN, CHANGED, CHECK_FAILED,
                                             INCOMPATIBLE, ARCHITECTURE, LOCKED, UNREACHABLE, plus.access.OFFER_ENDED,
                                             plus.access.DOWNLOAD_CHANGED, plus.access.CERTIFICATE_ERROR) else INVALID
        except Exception:
            error = NETWORK if item['phase'] == 'downloading' else '插件操作失败，请检查压缩包、磁盘空间及目录权限。'
        finally:
            with self.lock:
                if cancel.is_set():
                    error = ''
                if online and spec.get('paid'):
                    self._index_partials()
                if error==UNREACHABLE and self.access.available_bytes(spec):
                    error='下载中断，已保留进度。网络恢复后重试可续传。'
                if error == NETWORK and key not in self.official:
                    error = '下载失败或网络超时，请检查网络后重试。'
                item.pop('_transfer', None)
                # A listing can disappear before the next UI poll. Keep the last failure
                # separate from the card and distinguish retries of the same operation.
                if error:
                    self.failure = dict(serial=self.failure['serial']+1 if self.failure else 1,
                                        id=key, name=item.get('name') or key, error=error)
                item.update(phase='error' if error else 'idle', error=error, progress=0)
                self.operation = None
                self._reconcile(key)
