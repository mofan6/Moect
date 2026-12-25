"""Authenticated announcements and an explicit, read-only GitHub version check."""
import base64
import hashlib
import io
import json
import threading
import time
import urllib.request
from urllib.error import HTTPError
from http.client import HTTPException
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone

from PIL import Image

from .online_protocol import MAX_FEED,timestamp,verify_feed,version,web_url
from .paths import atomic_write_bytes
from .version import VERSION


class TrustedRedirect(urllib.request.HTTPRedirectHandler):
    def __init__(self,hosts):self.hosts=hosts
    def redirect_request(self,request,fp,code,msg,headers,newurl):
        web_url(newurl,self.hosts)
        return super().redirect_request(request,fp,code,msg,headers,newurl)


def github_check():
    """Compare stable versions. The desktop only opens the fixed official release page."""
    request = urllib.request.Request(
        'https://api.github.com/repos/mofan6/Moect/releases/latest',
        headers={'User-Agent': 'Moect/'+VERSION, 'Accept': 'application/vnd.github+json',
                 'Cache-Control': 'no-cache'})
    try:
        opener = urllib.request.build_opener(TrustedRedirect({'api.github.com'}))
        with opener.open(request, timeout=8) as response:
            blob = response.read(MAX_FEED+1)
        if len(blob) > MAX_FEED:
            raise ValueError()
        release = json.loads(blob)
        if release['draft'] is not False or release['prerelease'] is not False:
            raise ValueError()
        tag = release['tag_name']
        if not isinstance(tag, str) or not tag.isascii():
            raise ValueError()
        latest = tag[1:] if tag.startswith(('v','V')) else tag
        return {'current_version': VERSION, 'latest_version': latest,
                'has_update': version(latest) > version(VERSION)}
    except HTTPError as error:
        if error.code in (403, 429):
            raise ValueError('GitHub 暂时限制了请求次数，请稍后重试。') from None
        raise ValueError('GitHub 发布页暂时无法访问，请稍后重试。') from None
    except (OSError, HTTPException):
        raise ValueError('无法连接 GitHub，请检查网络后重试。') from None
    except (ValueError, TypeError, KeyError, RecursionError):
        raise ValueError('暂时无法读取 GitHub 发布的版本信息，请稍后重试。') from None


class OnlineChannel:
    def __init__(self,service,config=None):
        self.root=service.root/'online';self.lock=threading.RLock()
        self.pool=ThreadPoolExecutor(max_workers=2,thread_name_prefix='public-channel')
        self.feed=None;self.envelope=None;self.notices=[];self.checked_at='';self.error='';self.checking=False;self.started=False
        self.revision=0;self.visible={};self.initial_check_done=False
        try:self.config=config if config is not None else json.loads((service.assets/'online-config.json').read_text(encoding='utf-8'))
        except (OSError,ValueError):self.config={}
        if not isinstance(self.config,dict):self.config={}
        hosts=self.config.get('hosts')
        self.hosts={host for host in hosts if isinstance(host,str)} if isinstance(hosts,(list,tuple,set)) else set()
        self.configured=False
        try:
            web_url(self.config.get('endpoint'),self.hosts)
            key=self.config.get('public_key')
            self.configured=isinstance(key,str) and bool(key.strip())
        except (ValueError,TypeError):pass
        try:saved=json.loads((self.root/'state.json').read_text(encoding='utf-8'))
        except (OSError,ValueError):saved={}
        if not isinstance(saved,dict):saved={}
        self.read=set(v for v in saved.get('read',[]) if isinstance(v,str)) if isinstance(saved.get('read',[]),list) else set()
        self.sequence=saved.get('sequence',0)
        if type(self.sequence) is not int or self.sequence<0:self.sequence=0
        if self.configured and saved.get('envelope'):
            try:self._accept(saved['envelope'],persist=False)
            except ValueError:pass

    def _save(self):
        self.root.mkdir(parents=True,exist_ok=True)
        state={'sequence':self.sequence,'read':sorted(self.read)[-5000:],'envelope':self.envelope}
        atomic_write_bytes(self.root/'state.json',json.dumps(state,ensure_ascii=False).encode('utf-8'))

    def _accept(self,envelope,persist=True):
        data=verify_feed(envelope,self.config['public_key'],self.hosts,minimum_sequence=self.sequence)
        # Parse and sort once per verified feed. Visibility still follows the live clock.
        deadline = timestamp(data['expires_at'])
        current = version(VERSION)
        notices = []
        for item in data['announcements']:
            if item.get('min_version') and current < version(item['min_version']):
                continue
            if item.get('max_version') and current > version(item['max_version']):
                continue
            expiry = min(deadline, timestamp(item['expires_at'])) if item.get('expires_at') else deadline
            notices.append((timestamp(item['published_at']), expiry, item))
        self.notices = sorted(notices, key=lambda row: row[0], reverse=True)
        previous=self.feed
        self.feed=data;self.envelope=envelope;self.sequence=data['sequence'];self.revision+=1
        try:
            if persist:self._save()
        finally:self._reconcile(previous,data)

    def _reconcile(self,previous,current):
        active={n['id'] for n in self._active_notices()}
        self.visible={uid:value for uid,value in self.visible.items() if uid in active}
        old_hashes={sha for n in (previous or {}).get('announcements',[]) for sha in n.get('assets',{}).values()}
        new_hashes={sha for n in current.get('announcements',[]) for sha in n.get('assets',{}).values()}
        for sha in old_hashes-new_hashes:
            try:
                path=self.root/'images'/sha
                if path.resolve().is_relative_to(self.root.resolve()):path.unlink(missing_ok=True)
            except OSError:pass

    def _active_notices(self):
        now = time.time()
        return [item for start, end, item in self.notices if start <= now < end]

    def status(self,details=False):
        with self.lock:
            notices=self._active_notices()
            result={'configured':self.configured,'checking':self.checking,'checked_at':self.checked_at,'error':self.error,
                    'revision':self.revision,'unread_count':sum(i['id'] not in self.read for i in notices),
                    'initial_check_done':self.initial_check_done}
            if details:
                result['announcements'] = [dict(item, read=item['id'] in self.read) for item in notices]
            return result

    def _opener(self):return urllib.request.build_opener(TrustedRedirect(self.hosts))

    def _bytes(self,url,limit):
        web_url(url,self.hosts)
        request=urllib.request.Request(url,headers={'User-Agent':'Moect/'+VERSION,'Accept-Encoding':'identity','Cache-Control':'no-cache'})
        with self._opener().open(request,timeout=8) as response:
            blob=response.read(limit+1)
            if len(blob)>limit:raise ValueError('发布资源超过允许大小')
            return blob

    def check(self,startup=False):
        with self.lock:
            if startup and self.started:return self.status()
            self.started=True
            if not self.configured:self.initial_check_done=True;return self.status()
            if self.checking:return self.status()
            self.checking=True
        def work():
            try:
                envelope=json.loads(self._bytes(self.config['endpoint'],MAX_FEED*2))
                with self.lock:self._accept(envelope);self.error='';self.checked_at=datetime.now(timezone.utc).isoformat()
            except Exception as error:
                with self.lock:self.error=str(error) if isinstance(error,ValueError) else '暂时无法连接发布服务，请稍后重试。'
            finally:
                with self.lock:self.checking=False;self.initial_check_done=True
        self.pool.submit(work)
        return self.status()

    def notice_focus(self,payload):
        uid=payload.get('id');active=payload.get('active')
        if not isinstance(uid,str) or not isinstance(active,bool):raise ValueError('公告阅读状态无效')
        with self.lock:
            if uid not in {i['id'] for i in self._active_notices()}:raise ValueError('该公告已不可用')
            elapsed,started=self.visible.get(uid,(0,None));now=time.monotonic()
            if started is not None:elapsed+=max(0,now-started)
            self.visible[uid]=(elapsed,now if active else None)
            return {'remaining':max(0,2-elapsed)}

    def notice_read(self,payload):
        uid=payload.get('id')
        if not isinstance(uid,str):raise ValueError('公告编号无效')
        with self.lock:
            if uid not in {i['id'] for i in self._active_notices()}:raise ValueError('该公告已不可用')
            if uid in self.read:
                return self.status(True)
            elapsed,started=self.visible.get(uid,(0,None))
            if started is not None:elapsed+=max(0,time.monotonic()-started)
            if elapsed<2:raise ValueError('请阅读两秒后再确认')
            self.read.add(uid)
            try:self._save()
            except OSError:
                self.read.discard(uid)
                raise ValueError('已读状态未保存，请检查数据目录写入权限。') from None
            self.revision+=1
        return self.status(True)

    def image(self,payload):
        url=payload.get('url');expected=None
        if not isinstance(url,str):return {'url':''}
        with self.lock:
            for notice in self._active_notices():
                if url in notice.get('assets',{}):expected=notice['assets'][url];break
        if not expected or payload.get('digest',expected)!=expected:return {'url':''}
        target=self.root/'images'/expected
        limit=5*1024*1024
        try:
            with target.open('rb') as cached_file:
                blob=cached_file.read(limit+1)
        except OSError:
            blob=b''
        cached=len(blob)<=limit and hashlib.sha256(blob).hexdigest()==expected
        try:
            if not cached:
                if payload.get('cached_only'):return {'url':''}
                blob=self._bytes(url,limit)
                if hashlib.sha256(blob).hexdigest()!=expected:raise ValueError('公告图片校验失败')
            with Image.open(io.BytesIO(blob)) as picture:
                if picture.width*picture.height>24_000_000 or picture.format not in ('PNG','JPEG','WEBP','GIF'):raise ValueError('公告图片格式无效')
                mime=Image.MIME[picture.format];picture.verify()
            with self.lock:
                if not any(n.get('assets',{}).get(url)==expected for n in self._active_notices()):return {'url':''}
                if not cached:
                    try:
                        target.parent.mkdir(parents=True,exist_ok=True)
                        atomic_write_bytes(target,blob)
                    except OSError:
                        pass
            return {'url':'data:'+mime+';base64,'+base64.b64encode(blob).decode()}
        except (OSError,ValueError,Image.DecompressionBombError):return {'url':''}

    def close(self):
        self.pool.shutdown(wait=False,cancel_futures=True)
