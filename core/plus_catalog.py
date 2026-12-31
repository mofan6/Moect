"""Signed, data-only paid listings. No remote links or user-supplied scripts."""
import base64
import hashlib
from http.client import IncompleteRead
import json
import re

from . import plugin_access as access, plugin_contract as contract
from .online_protocol import digest, signed_payload
from .plugin_spec import _unique
from .paths import is_link

CHANNEL = '@plus'
PREFIX = 'plus-'
PREVIEW = 'plus-preview-'
MAX_PREVIEW = 4*1024*1024
MAX_STORE = 1024*1024
TYPES = contract.RESERVED
VOICE_WORKER = '2e0a12ec4af1c71a1cada529e37d85e9abba55e6eb3b1af428763f05f4c4afd6'
CORE = {'plugin.json','content.json','LICENSE'}
VOICE_FILES = {'worker.py','tokens.txt','bbpe.model','model.int8.onnx'}
BGE_FILES = {'tokenizer.json','bge.int8.onnx','rerank.int8.onnx'}
RUNTIME = re.compile(r'runtime/(?:win-x64|linux-x64|linux-arm64|mac-universal)/(?:lib)?(?:onnxruntime|sherpa-onnx-c-api|tokenizers(?:-x64|-arm64)?)\.(?:dll|so|dylib|pyd)')


def paid(key):
    return isinstance(key,str) and key.startswith(PREFIX)


def _bytes(data):
    return json.dumps(data,separators=(',',':'),sort_keys=True).encode()


def receipt(envelope):
    spec = signed_payload(envelope,access.PUBLISHER)
    return _verified(spec,envelope)


def _verified(spec,envelope,*,listing=False):
    info=contract.describe(spec)
    key,kind=info['id'],info['type']
    if (not re.fullmatch(r'plus-[a-z][a-z0-9-]{1,33}',key) or len(_bytes(envelope))>32768
            or not re.fullmatch(r'moect-extension/[1-9][0-9]{0,3}',spec['schema'])):
        raise ValueError()
    if spec['schema']!='moect-extension/1' or (kind not in contract.DATA and contract.ENGINES.get(key)!=kind):
        if listing and not key.startswith(PREVIEW):
            return contract.display_only(info,True)
        raise ValueError('请更新 Moect 后使用该插件。')
    if (type(spec['size']) is not int or not 0 < spec['size'] <= 2**31
            or set(spec)-{'id','type','name','schema','description','version','light','dark','files','size','sha256','compatibility','preview','thumbnail'}):
        raise ValueError()
    if (spec.get('preview',False) is not key.startswith(PREVIEW)
            or spec.get('preview') and (kind!='theme' or spec['size']>MAX_PREVIEW)):
        raise ValueError()
    if 'thumbnail' in spec:
        if kind!='theme' or spec.get('preview') or not isinstance(spec['thumbnail'],str) or len(spec['thumbnail'])>7000:
            raise ValueError()
        raw=base64.b64decode(spec['thumbnail'],validate=True)
        if raw[:4]!=b'RIFF' or raw[8:12]!=b'WEBP':
            raise ValueError()
    digest(spec['sha256'])
    if kind=='theme':
        for k in ('light','dark'):
            if not re.fullmatch('#[0-9a-fA-F]{6}',spec[k]):
                raise ValueError()
    files = spec['files']
    required = CORE | {'voice':VOICE_FILES,'bge':BGE_FILES}.get(kind,set())
    if spec.get('preview'):
        required = required | {'sticker.png'}
        if not 0 < files['sticker.png'][0] <= MAX_PREVIEW:
            raise ValueError()
    if not isinstance(files,dict) or not required.issubset(files) or len(files)>64:
        raise ValueError()
    if kind=='voice' and files['worker.py'][1]!=VOICE_WORKER:
        raise ValueError()
    total = 0
    for name,(size,sha) in files.items():
        if name not in required and not (kind in ('voice','bge') and (RUNTIME.fullmatch(name)
                or re.fullmatch(r'licenses/[\w.-]{1,80}\.txt|NOTICE\.txt',name))):
            raise ValueError()
        if type(size) is not int or not 1<=size<=(65536 if name in CORE else 2**31):
            raise ValueError()
        digest(sha)
        total += size
    if total>2**31 or total>spec['size']*120 or len(_bytes(envelope))>32768:
        raise ValueError()
    return dict(spec,paid=True,receipt=_bytes(envelope))


def parse(raw):
    if len(raw)>MAX_STORE:
        raise ValueError()
    listing = signed_payload(json.loads(raw),access.AUTHORITY)
    if (listing.get('schema')!='moect-store/1' or type(listing['revision']) is not int
            or listing['revision']<0 or not isinstance(listing['plugins'],list) or len(listing['plugins'])>120):
        raise ValueError()
    specs={}
    for data in listing['plugins']:
        try:
            spec=_verified(signed_payload(data,access.PUBLISHER),data,listing=True)
            if spec.get('preview'):
                continue
        except (KeyError,ValueError,TypeError,IndexError,AttributeError):
            # A future capability must not disable existing compatible items.
            continue
        if spec['id'] in specs:
            raise ValueError()
        specs[spec['id']]=spec
    return listing['revision'], access.store_url(listing.get('store')), specs, _offer(listing)


def _offer(listing):
    # None means an old catalog without dates. Fetch it unconditionally once.
    if 'offer' not in listing:
        start, end = listing.get('newYearFrom'), listing.get('newYearUntil')
        if start is None:
            return None
        ids = list(access.LEGACY_OFFER_IDS)
    else:
        value = listing['offer']
        if not isinstance(value, dict) or value.keys() != {'start','end','ids'}:
            raise ValueError()
        start, end, ids = value['start'], value['end'], value['ids']
    if type(start) is not int or type(end) is not int or not isinstance(ids, list):
        raise ValueError()
    if start == end == 0 and not ids:
        return access.Offer()
    if not (0 < start < end < 253402300800 and 1 <= len(ids) <= 121 and
            all(isinstance(key, str) and (key == access.GROUP_REPORT or
                (not key.startswith(PREVIEW) and re.fullmatch(r'plus-[a-z][a-z0-9-]{1,33}', key)))
                for key in ids) and len(set(ids)) == len(ids)):
        raise ValueError()
    return access.Offer(start, end, frozenset(ids))


def cached(path):
    with path.open('rb') as stream:
        return parse(stream.read(MAX_STORE+1))


def require_group(root):
    """MCP is a separate process. Read the current signed grant on each group request."""
    grant=access.Access(root)
    if not grant.active:
        try:
            grant.offer = cached(grant.path/'catalog.json')[3] or access.Offer()
        except (OSError,ValueError,KeyError,TypeError,AttributeError,RecursionError):
            pass
    grant.require_group()
    return grant


def fetch(revision=-1, sync_clock=None):
    # Only the read-only directory GET can retry a broken connection. Do not
    # repeat a refused request, a certificate error, or a bad signed response.
    for attempt in range(2):
        try:
            with access.request('catalog',revision=revision) as response:
                date = response.getheader('Date')
                raw = None if response.status == 304 else response.read(MAX_STORE+1)
            break
        except ValueError as exc:
            if attempt or not isinstance(exc.__cause__, (TimeoutError, ConnectionError, IncompleteRead)):
                raise
    result = None if raw is None else (raw, parse(raw))
    if sync_clock:
        sync_clock(date)
    return result


def content(root,spec):
    """Read only an installed, verified recipe. Never pass paths or code to the WebView."""
    path=root/'content.json'
    size,sha=spec['files']['content.json']
    if is_link(root) or is_link(path) or not path.is_file() or path.stat().st_size!=size:
        raise ValueError('插件内容缺失，请重新安装。')
    with path.open('rb') as stream:
        raw=stream.read(size+1)
    if len(raw)!=size or hashlib.sha256(raw).hexdigest()!=sha:
        raise ValueError('插件内容已被修改，请重新安装。')
    if spec.get('paid'):
        meta=root/'plugin.json'
        if is_link(meta) or not meta.is_file():
            raise ValueError('插件信息缺失。')
        with meta.open('rb') as stream:
            manifest=stream.read(4097)
        if (len(manifest)>4096 or hashlib.sha256(manifest).hexdigest()!=spec['files']['plugin.json'][1]
                or json.loads(manifest,object_pairs_hook=_unique)!=dict(schema='moect-plus/1',
                  id=spec['id'],type=spec['type'],version=spec['version'])):
            raise ValueError('插件信息与签名不符。')
    data=contract.validate_recipe(spec['type'],raw)
    if spec['type']=='theme':
        if (set(data)-{'art','pigments','quips'} != {'motif','ink','radius','density','mark'} or data['motif'] not in ('spark','lantern','tide','orbit')
                or not re.fullmatch('#[0-9a-fA-F]{6}',data['ink']) or not re.fullmatch(r'[\w≈✦]{1,8}',data['mark'])
                or type(data['radius']) is not int or not 4<=data['radius']<=30 or data['density'] not in (1,2)):
            raise ValueError('请更新 Moect 后再应用此主题。')
        if 'art' in data:
            from .theme_art import artwork
            data=artwork(data,[spec['light'],spec['dark']])
            if not data:
                raise ValueError('主题插画无效。')
            if spec.get('preview'):
                data.attach(root, spec['files']['sticker.png'])
    return data
