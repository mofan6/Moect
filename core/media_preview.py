"""Resolve one verified message's local media, with bounded browser responses."""
import base64
import hashlib
import io
import json
import os
import time
import sys
from pathlib import Path
from PIL import Image, ImageOps

from wx4.message_schema import message_table
from .resources import ResourceStore, image_area
from .paths import atomic_write_bytes
from .avatars import image_type
from .media_codec import is_flac_message, raster_payload, valid_image


def cached_media_file(folder, name):
    """Only follow relative manifest paths that resolve inside this cache."""
    if not isinstance(name, str) or not name:
        return None
    try:
        relative = Path(name)
        if relative.anchor or '..' in relative.parts:
            return None
        path = (folder / relative).resolve()
        if path.is_relative_to(folder.resolve()) and path.is_file():
            return path
    except (OSError, ValueError, RuntimeError):
        pass
    return None


def _cached(cache):
    try:
        result = json.loads(cache.read_text(encoding='utf-8'))
        if not isinstance(result, dict) or result.get('kind') not in ('image','audio'):
            return None
        path = cached_media_file(cache.parent, result.get('path'))
        if path:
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
    except (OSError, KeyError, TypeError, ValueError, RuntimeError):
        return False


def _write_preview(path, data, *, media=False):
    atomic_write_bytes(path, data)


_IMAGE_ERRORS = (OSError, ValueError, SyntaxError, EOFError, Image.DecompressionBombError)
_PREVIEW_LIMIT = 8 * 1024 * 1024


def _thumbnail(image, side, quality, *, keep_alpha=False):
    # Convert palette / colour-key transparency before resampling its edges.
    if image.has_transparency_data and image.mode != 'RGBA':
        image = image.convert('RGBA')
    image.thumbnail((side, side))
    ImageOps.exif_transpose(image, in_place=True)
    output = io.BytesIO()
    if keep_alpha:
        image.save(output, 'PNG')
        if output.tell() > _PREVIEW_LIMIT:
            # One smaller preview keeps transparency even for noisy RGBA photos.
            image.thumbnail((1200, 1200))
            output = io.BytesIO()
            image.save(output, 'PNG')
    else:
        if image.mode == 'RGBA':
            background = Image.new('RGB', image.size, 'white')
            background.paste(image, mask=image.getchannel('A'))
            image = background
        elif image.mode != 'RGB':
            image = image.convert('RGB')
        image.save(output, 'JPEG', quality=quality)
    return output.getvalue()


def jpeg_thumbnail(folder, name, side, quality):
    path = cached_media_file(folder, name)
    if not path:
        return None
    try:
        with Image.open(path) as image:
            return _thumbnail(image, side, quality)
    except _IMAGE_ERRORS:
        return None


def cached_thumbnail(path, side):
    try:
        with path.open('rb') as stream:
            blob = stream.read(128 * 1024 + 1)
        if len(blob) > 128 * 1024 or not blob.endswith(b'\xff\xd9'):
            return None
        with Image.open(io.BytesIO(blob), formats=('JPEG',)) as image:
            if max(image.size) > side:
                return None
            image.load()
        return blob
    except _IMAGE_ERRORS:
        return None


def image_response(blob, max_dimension=1200):
    kind = image_type(blob)
    invalid = {'notice': '该图片暂时无法预览。'}
    if not kind:
        return invalid
    if kind[0] in ('jpg', 'png'):
        blob = raster_payload(blob)
        if not blob:
            return invalid
    mime, notice = kind[1], ''
    try:
        if kind[0] == 'png':
            # load() alone can accept damaged PNG chunks.
            with Image.open(io.BytesIO(blob)) as png:
                png.verify()
        with Image.open(io.BytesIO(blob)) as image:
            animated = getattr(image, 'is_animated', False)
            if (not animated and max(image.size) > max_dimension) or len(blob) > _PREVIEW_LIMIT:
                alpha = kind[0] == 'png' and image.has_transparency_data
                blob = _thumbnail(image, max_dimension, 85, keep_alpha=alpha)
                mime = 'image/png' if alpha else 'image/jpeg'
                if animated:
                    notice = '动画较大，预览显示首帧。'
            elif kind[0] in ('jpg', 'png'):
                image.load()
    except _IMAGE_ERRORS:
        return invalid
    if len(blob) > _PREVIEW_LIMIT:
        return {'notice': '该资源较大，请导出后查看。'}
    return {'url': 'data:' + mime + ';base64,' + base64.b64encode(blob).decode('ascii'),
            'kind': 'image', 'notice': notice}


def _legacy_preview_id(library, session, message):
    cache_key=[library['root'],session,message['shard'],message['local_id'],str(message['server_id'])]
    if library.get('finder_account'):
        cache_key.append(library['finder_account'])
    game=message.get('extra',{}).get('game_emoji')
    if game:cache_key.extend(('game-result-v1',game['type'],game['value']))
    return hashlib.sha256(json.dumps(cache_key).encode()).hexdigest()


def _image_binding(message):
    # Identical local IDs can recur after restoring another snapshot.
    fields = (message['create_time'], message.get('sender_wxid'), message.get('content'))
    return hashlib.sha256(json.dumps(fields, ensure_ascii=False).encode()).hexdigest()


def _preview_id(library, session, message):
    # A refreshed snapshot may move to another folder, shard or row. Only a
    # server-backed photo with the same account and payload can survive that move.
    server = str(message.get('server_id') or '')
    account, owner = library.get('account_dir'), library.get('wxid')
    if (message.get('kind') == 'image' and owner and account and session
            and server.isascii() and server.isdecimal() and server.strip('0')
            and message.get('create_time') and message.get('content')):
        scope = ['photo-v2', owner, os.path.normcase(os.path.normpath(account)),
                 library.get('finder_account'), session, server, _image_binding(message)]
        return hashlib.sha256(json.dumps(scope).encode()).hexdigest()
    return _legacy_preview_id(library, session, message)


def _preview_folder(base, library, session, message):
    folder = Path(base)/_preview_id(library, session, message)
    if message['kind'] == 'image' and not folder.is_dir():
        # Respect pre-upgrade previews, but only inside their original snapshot.
        old = Path(base)/_legacy_preview_id(library, session, message)
        if old != folder and (old/'preview.json').is_file():
            return old
    return folder


def _verified_image(folder, item):
    try:
        path = cached_media_file(folder, item['path'])
        if not path or not 0 < path.stat().st_size <= 32 * 1024**2:
            return None
        with path.open('rb') as stream:
            blob = stream.read(32 * 1024**2 + 1)
        if (len(blob) <= 32 * 1024**2 and hashlib.sha256(blob).hexdigest() == item.get('sha256')
                and valid_image(blob)):
            return raster_payload(blob)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError):
        pass
    return None


def saved_preview(data, session, message):
    """Only reuse a complete, verified image from this exact snapshot and message."""
    base = getattr(data, 'cache_root', None)
    library = getattr(data, 'preview_scope', None)
    if not base or not library:
        return None
    folder = _preview_folder(Path(base)/'previews', library, session, message)
    cache = folder/'preview.json'
    try:
        if not cache.is_file() or cache.resolve() != cache.absolute() or cache.stat().st_size > 16384:
            return None
        item = _cached(cache)
        if (not item or item.get('kind') != 'image' or item.get('status') != 'available'
                or item.get('quality') not in ('original', 'cached', 'thumbnail')
                or item.get('binding') != _image_binding(message) or not item.get('sha256')):
            return None
        blob = _verified_image(folder, item)
        return (blob, item['quality']) if blob else None
    except (OSError, ValueError, TypeError, KeyError, RuntimeError):
        return None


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
    folder = _preview_folder(destination, library, session, message)
    folder.mkdir(parents=True, exist_ok=True)
    cache = folder/'preview.json'
    retry = payload.get('retry') is True
    cached = _cached(cache)
    if cached and 'binding' in cached and cached['binding'] != _image_binding(message):
        cached = None
    result = None if retry else cached
    if result and _quality(result) < 2 and not _unchanged_preview(result, archive.data, session):
        result = None
    if not result:
        store = ResourceStore(archive.data, session, folder, cancel, options={'includeAvatars': False},
                              preview=True, remote_media=False, report=False, write=_write_preview)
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
        result = max(candidates, key=_quality, default=None)
        if cached and result is None:
            result = cached
        elif cached and _quality(result) < 2:
            # A retry may find a smaller copy. Never let a damaged old file win.
            if cached.get('sha256'):
                previous = _verified_image(folder, cached)
                if previous and (_quality(cached) == 2 or image_area(previous) > image_area(folder/result['path'])):
                    result = cached
            elif _quality(cached) > _quality(result):
                result = cached
        if not result:
            notice = enriched.get('resource_notice') or '当前备份中没有可预览的资源。'
            if sys.platform != 'darwin' and enriched.get('resource_status') == 'encrypted' and not retry:
                notice = '图片已缓存，但尚无可用解密材料。请保持微信登录并打开一张图片，再点击“重试读取”获取。'
            return {'notice': notice}
        if result is not cached:
            try:
                info = (folder/result['path']).stat()
            except OSError:
                return {'notice': '预览缓存不可用，请重试。'}
            result['stamp'] = [info.st_size, info.st_mtime_ns]
            if hasattr(store, 'preview_dir'):
                try:
                    attach = Path(archive.data.attach_dir(session)).resolve()
                    directory = store.preview_dir.resolve()
                    result['watch'] = [str(directory.relative_to(attach)), directory.stat().st_mtime_ns, time.time()]
                except (OSError, ValueError, TypeError):
                    pass
    cancel()
    path = cached_media_file(folder, result['path'])
    if not path:
        return {'notice': '预览缓存不可用，请重试。'}
    limit = _PREVIEW_LIMIT if result['kind'] == 'audio' else 32 * 1024**2
    try:
        with path.open('rb') as stream:
            size = os.fstat(stream.fileno()).st_size
            if size > limit:
                return {'notice': '该资源较大，请导出后查看。'}
            blob = stream.read(size + 1)
    except OSError:
        return {'notice': '预览缓存不可用，请重试。'}
    if not blob or len(blob) != size:
        return {'notice': '预览缓存已变化，请重试。'}
    if result is cached and result.get('sha256') and hashlib.sha256(blob).hexdigest() != result['sha256']:
        return {'notice': '预览缓存已变化，请重试。'}
    if result is not cached:
        if message['kind'] == 'image':
            result.update(binding=_image_binding(message), sha256=hashlib.sha256(blob).hexdigest())
        try:
            atomic_write_bytes(cache, json.dumps(result).encode())
        except OSError:
            pass  # A write failure must not hide a readable image or voice.
    if result['kind'] == 'image':
        thumb = result.get('role') == 'thumbnail'
        partial = thumb or result.get('quality') == 'cached'
        response = image_response(blob)
        if partial and 'url' in response:
            response['retryable'] = True
            if not response.get('notice'):
                response['notice'] = '当前仅显示缩略图。' if thumb else '当前显示本地缓存图，尚未匹配到原图。'
        return response
    mime = 'audio/flac' if result.get('mime') == 'audio/flac' else 'audio/wav'
    return {'url': 'data:' + mime + ';base64,' + base64.b64encode(blob).decode('ascii'),
            'kind': result['kind'], 'notice': ''}
