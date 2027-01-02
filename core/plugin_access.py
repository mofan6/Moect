"""Public client for optional paid plugins. The card is used only for activation."""
import base64
import contextlib
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import ssl
import sys
import tempfile
import threading
import time
from typing import NamedTuple
from urllib.parse import unquote, urlsplit

from Cryptodome.PublicKey import ECC
from Cryptodome.Signature import eddsa

from .online_protocol import signed_payload
from .paths import is_link

HOST = 'mo123.cc'
PREFIX = '/moect/v1/'
AUTHORITY = """-----BEGIN PUBLIC KEY-----
MCowBQYDK2VwAyEAVHSUH7Gjyt+QvWWIHPeh2fmLNQfAMOvLUbmX81z3tkg=
-----END PUBLIC KEY-----
"""
PUBLISHER = """-----BEGIN PUBLIC KEY-----
MCowBQYDK2VwAyEApQXvKawAKbwBhzCgbgY13KVFi5SQciNqS+Y3XxRO53g=
-----END PUBLIC KEY-----
"""
GROUP_REPORT = 'builtin:groups'
LEGACY_OFFER_IDS = frozenset((GROUP_REPORT,'plus-dawn'))


class Offer(NamedTuple):
    start: int = 0
    end: int = 0
    ids: frozenset[str] = frozenset()


DOWNLOAD_CHANGED = '付费插件已更新或下架，请刷新后重试。'
OFFER_ENDED = '限免已结束或插件版本已变化，请刷新插件目录。'
LOCKED = '请先在「插件」中激活本机或联网验证授权。'
UNREACHABLE = '暂时连不上授权服务，请检查网络和系统时间后重试。'
CERTIFICATE_ERROR = '无法验证授权服务的安全证书。请同步系统时间并更新系统根证书后重试。'
REPLACED = '此设备已解绑、授权已转移或卡密已停用。插件仍保存在本机。'
BAD_FILE = '无法读取本机授权，请重新输入原卡密。'


def _b64(raw):
    return base64.b64encode(raw).decode('ascii')


def private_write(path, value):
    folder = path.parent
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if is_link(folder) or folder.resolve() != folder:
        raise ValueError('授权目录不可用。')
    fd, temp = tempfile.mkstemp(dir=folder)
    try:
        with os.fdopen(fd, 'wb') as dest:
            dest.write(value)
            dest.flush()
            os.fsync(dest.fileno())
        os.replace(temp, path)
    finally:
        Path(temp).unlink(missing_ok=True)


def _read(path, limit=8192):
    if is_link(path) or is_link(path.parent) or not path.is_file() or path.stat().st_size>limit:
        raise ValueError(BAD_FILE)
    with path.open('rb') as stream:
        return stream.read(limit+1)


def protect_secret(value, decrypt=False, *, purpose):
    if sys.platform=='darwin':
        from .macos import keychain_password
        return keychain_password(value,decrypt,account='moect-'+purpose+'-v1')
    if os.name=='nt':
        from .archive_packaging import protect_password
        return protect_password(value,decrypt)
    raise ValueError('当前系统仅支持在本次运行中保存密钥。')


def https(host,timeout):
    if sys.platform=='darwin':
        # PyInstaller .app bundles may not have the build machine's OpenSSL CA path.
        import certifi
        context=ssl.create_default_context()
        context.load_verify_locations(cafile=certifi.where())
        return http.client.HTTPSConnection(host,timeout=timeout,context=context)
    return http.client.HTTPSConnection(host,timeout=timeout)


def _device(path, create):
    # No hardware identifiers are transmitted. The server sees a random public key.
    if not create:
        raw = _read(path)
    if os.name=='nt' or sys.platform=='darwin':
        if create:
            seed = secrets.token_bytes(32)
            private_write(path, protect_secret(seed,purpose='plugin-device'))
        else:
            seed = protect_secret(raw,True,purpose='plugin-device')
    else:
        if create:
            raw = secrets.token_bytes(32)
            private_write(path, raw)
        if len(raw)!=32 or path.stat().st_mode & 0o077:
            raise ValueError(BAD_FILE)
        local = Path('/etc/machine-id')
        host = local.read_bytes().strip() if local.is_file() else b''
        seed = hashlib.blake2s(b'Moect device 1\0'+host, key=raw).digest()
    return ECC.construct(curve='Ed25519', seed=seed)


def store_url(value):
    if not value:
        return ''
    url = urlsplit(value)
    if (len(value)>512 or url.scheme!='https' or url.username is not None or url.password is not None
            or url.port not in (443,None) or not re.fullmatch(r'(?:[a-z0-9-]+\.)*uzhika\.com',url.hostname or '')
            or not (url.path.strip('/') or url.query or url.fragment)
            or re.search(r'/(?:merchant|admin|login|register)(?:[./?#]|$)',unquote(value),re.I)
            or '\\' in unquote(value) or any(ord(c)<=32 for c in value)):
        raise ValueError('购买地址无效。')
    return value


@contextlib.contextmanager
def request(action, packet=None, start=0, *, revision=-1):
    # No automatic redirects, cookies, query credentials or client-side static download links.
    timeout = 15 if action == 'download' else 9
    connection = https(HOST, timeout=timeout)
    try:
        # Finish TLS before sending any request. An expired local trust path
        # can hide a valid alternate chain. Never replay a POST or merge the
        # expired system roots into the independent trust store.
        try:
            connection.connect()
        except ssl.SSLCertVerificationError as exc:
            if getattr(exc, 'verify_code', None) != 10:  # X509_V_ERR_CERT_HAS_EXPIRED
                raise
            connection.close()
            try:
                import certifi
                context = ssl.create_default_context(cafile=certifi.where())
            except (ImportError, OSError) as error:
                raise ValueError(CERTIFICATE_ERROR) from error
            connection = http.client.HTTPSConnection(HOST, timeout=timeout, context=context)
            connection.connect()
        headers={'Content-Type':'application/json','Accept-Encoding':'identity','User-Agent':'Moect-Plugins/1'}
        if action=='catalog' and revision>=0:
            headers['If-None-Match']=f'W/"moect-v1-{revision}"'
        if start:
            headers['Range']=f'bytes={start}-'
        connection.request('POST' if packet else 'GET', PREFIX+action,
                           json.dumps(packet).encode() if packet else None,headers)
        with connection.getresponse() as response:
            if response.status==409 and action=='download':
                raise ValueError(OFFER_ENDED)
            if response.status==429:
                raise ValueError('操作过于频繁，请稍后再试。')
            unchanged=(action=='catalog' and revision>=0 and response.status==304
                       and response.getheader('ETag')==headers['If-None-Match'])
            if response.status!=200 and not (start and response.status==206) and not unchanged:
                raise ValueError(UNREACHABLE)
            yield response
    except InterruptedError:
        raise
    except ssl.SSLCertVerificationError as exc:
        raise ValueError(CERTIFICATE_ERROR) from exc
    except (OSError, http.client.HTTPException) as exc:
        raise ValueError(UNREACHABLE) from exc
    finally:
        connection.close()


class Access:
    def __init__(self, root):
        self.path = root.resolve()/'entitlements'
        self._key = None
        self._operation = threading.Lock()
        self._stop = threading.Event()
        self._heartbeat = None
        self.lease = {}
        self.message = ''
        self.online = False
        self.store = ''
        self.offer = Offer()
        self._clock_path = self.path/'offer-clock.json'
        self._server_clock = self._restore_clock()
        self._clock_lock = threading.Lock()
        self._monotonic_limit = 0
        path = self.path/'pass.json'
        if path.exists():
            try:
                self._key = _device(self.path/'device.bin',False)
                self._accept(json.loads(_read(path)),persist=False)
            except (ValueError,KeyError,TypeError,OSError,ImportError,RecursionError):
                self.message = BAD_FILE

    @property
    def device(self):
        return _b64(self._key.public_key().export_key(format='raw'))

    @property
    def active(self):
        lease = self.lease
        return bool(lease and lease['issued']-300 <= time.time() < lease['until']
                    and time.monotonic() < self._monotonic_limit)

    def _restore_clock(self):
        # Only a previously calibrated clock can resume an offline promotion.
        try:
            sample = json.loads(_read(self._clock_path, 256))
            if not isinstance(sample, list) or len(sample) != 3 or not all(
                    type(x) in (int, float) and 0 <= x < 253402300800 for x in sample):
                return None
            server, wall, mono = sample
            elapsed = time.time() - wall
            if elapsed < -120:
                return None
            # Across a reboot uptime starts over. Within one boot it also
            # catches a clock adjustment while the application was closed.
            now = time.monotonic()
            return server + max(0, elapsed, now-mono), time.time(), now
        except (ValueError, OSError, RecursionError):
            return None

    def _save_clock(self, sample):
        try:
            private_write(self._clock_path, json.dumps(sample).encode())
        except (ValueError, OSError):
            # A disk error must not prevent the catalog or a permanent pass working.
            pass

    def sync_clock(self, date):
        """Reuse the HTTPS catalog response, including validated 304 replies."""
        if date:
            from email.utils import parsedate_to_datetime
            with contextlib.suppress(ValueError, TypeError, OverflowError, OSError):
                server = parsedate_to_datetime(date).timestamp()
                if 0 < server < 253402300800:
                    with self._clock_lock:
                        self._server_clock = server, time.time(), time.monotonic()
                        self._save_clock(self._server_clock)

    def _offer_now(self, closing=False):
        anchor = self._server_clock
        if anchor is None:
            return 0
        server, wall, mono = anchor
        current, uptime = time.time(), time.monotonic()
        now = server + max(current-wall, uptime-mono, 0)
        # Checkpoint on exit and when crossing the deadline, never on each poll.
        if closing or server < self.offer.end <= now:
            with self._clock_lock:
                if anchor is self._server_clock:
                    sample = now, current, uptime
                    self._server_clock = sample
                    self._save_clock(sample)
        return now

    @property
    def offer_active(self):
        return bool(self.offer.ids and self.offer.start <= self._offer_now() < self.offer.end)

    def allows(self, key):
        return self.active or (key in self.offer.ids and self.offer_active)

    def require_group(self):
        self.require(GROUP_REPORT)

    def require(self, key=None):
        if not self.allows(key):
            raise ValueError(LOCKED)

    def snapshot(self):
        lease = self.lease
        active = self.active
        offer = self.offer if self.offer_active else Offer()
        notice = self.message or ('离线凭证已过期，请联网验证。' if lease and not active else '')
        if not (active or notice or self._server_clock) and self.offer.ids and time.time() < self.offer.end:
            notice = '限免时间需联网校准，请检查系统时间后刷新插件目录。'
        return {'active':active, 'bound':bool(lease), 'tail':lease.get('tail',''),
                'until':lease.get('until',0),'online':self.online and active,
                'notice':notice,
                'store':self.store,'offerFrom':offer.start, 'offerUntil':offer.end,
                'freePluginIds':sorted(offer.ids)}

    def _packet(self, action, **extra):
        nonce = secrets.token_hex(16)
        body = dict(action=action, nonce=nonce, time=int(time.time()),schema='moect-client/1', **extra)
        if action!='activate':
            lease = self.lease
            if not lease:
                raise ValueError(LOCKED)
            body.update(uid=lease['uid'],generation=lease['generation'])
        raw = json.dumps(body,separators=(',',':')).encode()
        return nonce, dict(device=self.device,payload=_b64(raw),
                           signature=_b64(eddsa.new(self._key, 'rfc8032').sign(raw)))

    def _accept(self, envelope, persist):
        data = signed_payload(envelope,AUTHORITY)
        if (not isinstance(data,dict) or data.get('schema')!='moect-access/1' or data.get('device')!=self.device
                or data.get('status')!='active' or data.get('tier')!='moect-all-lifetime'
                or not re.fullmatch('[a-f0-9]{32}',data['uid']) or not re.fullmatch('[A-Z2-7]{6}',data['tail'])
                or type(data['generation']) is not int or data['generation']<1
                or type(data['issued']) is not int or type(data['until']) is not int
                or not 0<data['until']-data['issued']<=86400):
            raise ValueError(BAD_FILE)
        if persist:
            try:
                private_write(self.path/'pass.json', json.dumps(envelope).encode())
            except OSError as exc:
                raise ValueError('无法保存本机授权，请检查数据目录的写入权限。') from exc
        self._monotonic_limit = time.monotonic() + min(86400, data['until'] - time.time())
        self.lease = data
        self.online = persist
        self.message = ''

    def _response(self, res, nonce):
        envelope = json.loads(res.read(8193))
        msg = signed_payload(envelope,AUTHORITY)
        if (not isinstance(msg,dict) or msg.get('schema')!='moect-access/1' or msg.get('nonce')!=nonce
                or msg.get('device')!=self.device or abs(time.time()-msg['issued'])>300):
            raise ValueError(UNREACHABLE)
        if msg['status'] in ('revoked','released'):
            lease = self.lease
            if (lease.get('uid'),lease.get('generation'))!=(msg['uid'],msg['generation']):
                raise ValueError(UNREACHABLE)
            self.lease = {}
            self.online = False
            self.message = REPLACED if msg['status']=='revoked' else ''
            (self.path/'pass.json').unlink(missing_ok=True)
        return msg,envelope

    def call(self, action, payload):
        if action not in ('activate','verify','release'):
            raise ValueError('不支持的授权操作。')
        with self._operation:
            extra = {}
            if action=='activate':
                card = re.sub(r'[\s-]+','',str(payload.get('card',''))[:120]).upper()
                if not re.fullmatch('MOE[A-Z2-7]{28}',card):
                    raise ValueError('请输入以 MOE 开头的完整卡密。')
                extra['card'] = 'MOE-'+'-'.join(card[i:i+5] for i in range(3,31,5))
                if payload.get('confirm'):
                    extra['confirm'] = str(payload['confirm'])[:16]
                if not self._key:
                    try:
                        path=self.path/'device.bin'
                        if path.is_file():
                            # Reuse the same installation identity after a voluntary unbind.
                            with contextlib.suppress(OSError,ValueError,ImportError):
                                self._key=_device(path,False)
                        if not self._key:
                            self._key=_device(path,True)
                    except (OSError,ImportError) as exc:
                        raise ValueError('无法保存设备凭证，请检查本机权限。') from exc
            nonce,packet = self._packet(action, **extra)
            try:
                with request(action,packet) as res:
                    msg,envelope = self._response(res,nonce)
            except ValueError:
                if action == 'verify':
                    self.online = False
                raise
            status = msg['status']
            if status=='confirm' and action=='activate':
                return {'confirm':msg['challenge']}
            if status=='active' and action!='release':
                self._accept(envelope,True)
                self.watch(False)
            elif status!='released':
                raise ValueError({'revoked':REPLACED,'limited':'换机过于频繁，请在 24 小时后再试。',
                                  'invalid':'卡密无效或已停用，请检查后重试。'}.get(status,UNREACHABLE))
            return self.snapshot()

    def watch(self, immediate=True):
        if self.lease and not self._stop.is_set() and not self._heartbeat:
            def run():
                initial = immediate
                while not self._stop.is_set():
                    if not initial and self._stop.wait(300):
                        return
                    initial = False
                    if self.lease:
                        try:
                            self.call('verify',{})
                        except Exception:
                            self.online = False
            self._heartbeat = threading.Thread(target=run,name='moect-entitlement',daemon=True)
            self._heartbeat.start()

    def close(self):
        if not self._stop.is_set() and self.offer.ids:
            self._offer_now(closing=True)
        self._stop.set()

    def partials(self):
        """Only owned, regular, single-link download fragments. Never traverse credentials."""
        folder=self.path/'partial'
        try:
            if not folder.is_dir() or is_link(folder) or folder.resolve()!=folder:
                return
            for entry in folder.iterdir():
                if not re.fullmatch(r'[a-f0-9]{64}\.part',entry.name):
                    continue
                try:
                    status=entry.lstat()
                    if not is_link(entry) and entry.is_file() and status.st_nlink==1:
                        yield entry,status
                except OSError:
                    continue
        except OSError:
            return

    def available_bytes(self,spec):
        name=spec['sha256']+'.part'
        return next((info.st_size for path,info in self.partials()
                     if path.name==name and info.st_size<spec['size']),0)

    def download(self,spec,dest,step,report=None):
        key=spec['id']
        self.require(key)
        if not re.fullmatch('[a-f0-9]{64}',spec['sha256']):
            raise ValueError('插件校验失败，请重试。')
        folder=self.path/'partial'
        folder.mkdir(mode=0o700,exist_ok=True,parents=True)
        if folder.resolve()!=folder or is_link(folder):
            raise ValueError('插件暂存目录不可用。')
        partial=folder/(spec['sha256']+'.part')
        for candidate,info in self.partials():
            if candidate!=partial and info.st_mtime<time.time()-3*86400:
                with contextlib.suppress(OSError):
                    candidate.unlink(missing_ok=True)
        if os.path.lexists(partial) and (is_link(partial) or not partial.is_file() or partial.stat().st_nlink!=1):
            raise ValueError('插件暂存文件不可用。')
        size=spec['size']
        if report is None:
            report=lambda count,retry=False: step('downloading',80*count//size)
        deadline=time.monotonic()+7200
        for attempt in range(3):
            start=partial.stat().st_size if partial.exists() else 0
            if start>=size:
                partial.unlink()
                start=0
            report(start, bool(attempt))
            with self._operation:
                self.require(key)
                if self.active:
                    nonce,packet=self._packet('download',id=key,sha256=spec['sha256'])
                    session=self.lease
                else:
                    nonce,session=None,None
                    packet={'offer':'new-year' if key=='plus-dawn' else 'limited','id':key,'sha256':spec['sha256']}
            try:
                with request('download',packet,start) as res:
                    if res.getheader('Content-Type','').startswith('application/json'):
                        with self._operation:
                            if session and session is self.lease:
                                self._response(res,nonce)
                            if session and not self.active and self.allows(key) and attempt<2:
                                continue
                        self.require(key)
                        raise ValueError(DOWNLOAD_CHANGED)
                    if res.status==200:
                        if start:
                            report(0)
                        start=0
                    elif res.getheader('Content-Range')!=f'bytes {start}-{size-1}/{size}':
                        raise ValueError(UNREACHABLE)
                    if res.getheader('Content-Length')!=str(size-start):
                        raise ValueError(UNREACHABLE)
                    with partial.open('ab' if start else 'wb') as out:
                        while out.tell()<size:
                            self.require(key)
                            block=res.read1(min(size-out.tell(),256*1024))
                            if not block or time.monotonic()>deadline:
                                raise ValueError(UNREACHABLE)
                            out.write(block)
                            report(out.tell())
                break
            except ValueError as exc:
                if str(exc)!=UNREACHABLE or attempt==2 or time.monotonic()>deadline:
                    raise
                report(partial.stat().st_size if partial.exists() else 0, True)
                if self._stop.wait(.8*(1+attempt)):
                    raise InterruptedError()
        step('verifying',80)
        checksum=hashlib.sha256()
        with partial.open('rb') as stream:
            while block:=stream.read(1024*1024):
                checksum.update(block)
                step('verifying',80)
        if checksum.hexdigest()!=spec['sha256']:
            partial.unlink(missing_ok=True)
            raise ValueError('插件校验失败，请重试。')
        os.replace(partial,dest)
