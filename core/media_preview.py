"""Resolve one verified message's local media, with bounded browser responses."""
import base64
import hashlib
import io
import json
import time
import sys
from pathlib import Path
from PIL import Image

from wx4.message_schema import message_table
from .resources import ResourceStore
from .paths import atomic_write_bytes
from .avatars import image_type
from .media_codec import is_flac_message, valid_image


def _cached(cache):
    try:
        result = json.loads(cache.read_text(encoding='utf-8'))
        if not isinstance(result, dict) or result.get('kind') not in ('image','audio'):
            return None
        path = (cache.parent/result['path']).resolve()
        if path.is_relative_to(cache.parent.resolve()) and path.is_file():
            info = path.stat()
            if info.st_size and result.get('stamp') == [info.st_size, info.st_mtime_ns]:
                return result
            # Older entries have no file stamp. Preserve a usable copy even when
            # the client has already evicted its source.
            if info.st_size and 'stamp' not in result:
                if result['kind']=='image':
                    if info.st_size <= 32 * 1024**2 and valid_image(path.read_bytes()):
                        return result
                else:
                    with path.open('rb') as stream:
                        if stream.read(4) in (b'RIFF',b'fLaC'):
                            return result
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def _quality(item):
    if item.get('role') != 'main':
        return 0
    return 1 if item.get('quality') == 'cached' else 2


def _unchanged_preview(result, data, session):
    # Directory changes catch a newly downloaded sibling without rebuilding a file
    # index on every click. Periodically recheck other locations as well.
    try:
        relative, stamp, checked = result['watch']
        attach = Path(data.attach_dir(session)).resolve()
        directory = (attach/relative).resolve()
        return (0 <= time.time()-checked < 60 and directory.is_relative_to(attach)
                and directory.stat().st_mtime_ns == stamp)
    except (OSError, KeyError, TypeError, ValueError):
        return False


def _write_preview(path, data, *, media=False):
    atomic_write_bytes(path, data)


def image_response(blob, max_dimension=1200):
    kind = image_type(blob)
    if not kind:
        return {'notice': '该图片暂时无法预览。'}
    mime, notice = kind[1], ''
    with Image.open(io.BytesIO(blob)) as image:
        animated = getattr(image, 'is_animated', False)
        if (not animated and max(image.size) > max_dimension) or len(blob) > 8 * 1024 * 1024:
            image.seek(0)
            image.thumbnail((max_dimension, max_dimension))
            output = io.BytesIO()
            image.convert('RGB').save(output, format='JPEG', quality=85)
            blob, mime = output.getvalue(), 'image/jpeg'
            if animated:
                notice = '动画较大，预览显示首帧。'
    if len(blob) > 8 * 1024 * 1024:
        return {'notice': '该资源较大，请导出后查看。'}
    return {'url': 'data:' + mime + ';base64,' + base64.b64encode(blob).decode('ascii'),
            'kind': 'image', 'notice': notice}


def preview(archive, library, payload, destination, cancel):
    session = payload.get('session')
    if not archive.has_session(session):
        raise ValueError('会话不存在。')
    shard, local_id = payload.get('shard'), payload.get('local_id')
    if not isinstance(shard, int) or not 0 <= shard < len(archive.data.msg_dbs) or not isinstance(local_id, int):
        raise ValueError('消息定位信息无效。')
    connection = archive.data.msg_dbs[shard]
    table = message_table(archive.data.tables_of(connection), archive.data.msg_table_for(session))
    if not table:
        raise ValueError('消息不存在。')
    row = connection.execute(f'SELECT * FROM {archive.data.message_rows(connection, table)} WHERE local_id=? LIMIT 1', (local_id,)).fetchone()
    if row is None or str(row['server_id'] or '') != str(payload.get('server_id') or ''):
        raise ValueError('消息已变化，请刷新预览。')
    message = archive.data._build_msg(row, archive.data._name2id(connection), session, shard)
    flac = is_flac_message(message)
    if message['kind'] not in ('image', 'emoji', 'voice') and not flac:
        raise ValueError('此类消息没有可预览媒体。')
    cache_key=[library['root'],session,shard,local_id,str(message['server_id'])]
    if library.get('finder_account'):
        cache_key.append(library['finder_account'])
    game=message.get('extra',{}).get('game_emoji')
    if game:cache_key.extend(('game-result-v1',game['type'],game['value']))
    identity = hashlib.sha256(json.dumps(cache_key).encode()).hexdigest()
    folder = Path(destination)/identity
    folder.mkdir(parents=True, exist_ok=True)
    cache = folder/'preview.json'
    retry = payload.get('retry') is True
    cached = _cached(cache)
    result = None if retry else cached
    if result and _quality(result) < 2 and not _unchanged_preview(result, archive.data, session):
        result = None
    if not result:
        store = ResourceStore(archive.data, session, folder, cancel, options={'includeAvatars': False},
                              preview=True, report=False, write=_write_preview)
        try:
            store.preview_flac = flac
            if retry and message['kind'] in ('image', 'emoji'):
                store.retry = True
                store.keys.scan_remaining = 8
            enriched = store.enrich(message)
        finally:
            store.close()
        candidates = []
        for item in enriched.get('resources', []):
            if item['status'] != 'available':
                continue
            if item['kind'] in ('image', 'audio'):
                candidates.append(item)
            elif flac and item.get('playback') == 'audio':
                candidates.append({**item, 'kind': 'audio', 'mime': 'audio/flac'})
        if cached:
            candidates.append(cached)
        result = max(candidates, key=_quality, default=None)
        if not result:
            notice = enriched.get('resource_notice') or '本机尚无可预览资源，请在微信打开后刷新，或导出查看。'
            if sys.platform != 'darwin' and enriched.get('resource_status') == 'encrypted' and not retry:
                notice = '图片已缓存，但尚无可用解密材料。请保持微信登录并打开一张图片，再点击“重试读取”获取。'
            return {'notice': notice}
        if result is not cached:
            info = (folder/result['path']).stat()
            result['stamp'] = [info.st_size, info.st_mtime_ns]
            if hasattr(store, 'preview_dir'):
                try:
                    attach = Path(archive.data.attach_dir(session)).resolve()
                    directory = store.preview_dir.resolve()
                    result['watch'] = [str(directory.relative_to(attach)), directory.stat().st_mtime_ns, time.time()]
                except (OSError, ValueError, TypeError):
                    pass
            atomic_write_bytes(cache, json.dumps(result).encode())
    path = (folder/result['path']).resolve()
    if not path.is_relative_to(folder.resolve()) or not path.is_file():
        cache.unlink(missing_ok=True)
        return {'notice': '预览缓存已清理，请重试。'}
    cancel()
    if path.stat().st_size > (8 if result['kind'] == 'audio' else 32) * 1024**2:
        return {'notice': '该资源较大，请导出后查看。'}
    blob = path.read_bytes()
    if result['kind'] == 'image':
        response = image_response(blob)
        if result.get('role')=='thumbnail' and not response.get('notice'):
            response['notice']='当前仅显示缩略图。'
        return response
    mime = 'audio/flac' if result.get('mime') == 'audio/flac' else 'audio/wav'
    if len(blob) > 8 * 1024 * 1024:
        return {'notice': '该资源较大，请导出后查看。'}
    return {'url': 'data:' + mime + ';base64,' + base64.b64encode(blob).decode('ascii'),
            'kind': result['kind'], 'notice': ''}
