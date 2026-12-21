"""Offline emoticon cache decoding.

Format references: CN-Grace/Wechat-Emoticon-Parser (v4.0-plus, MIT).
Package offsets are implemented independently here.
"""
import hashlib
import threading
from collections import OrderedDict
from pathlib import Path

from Cryptodome.Cipher import AES
from Cryptodome.Util.Padding import unpad

from .account_assets import HASH,text
from .media_codec import image_prefix,encrypted_media_variants
from .paths import app_data_root
from .game_emojis import game_image
from wx4.game_emojis import from_hash


def decrypt_cache(raw,key):
    if not raw or len(raw)%16 or not key:return None
    try:return unpad(AES.new(key,AES.MODE_CBC,iv=key).decrypt(raw),16)
    except ValueError:return None


class StickerCache:
    def __init__(self,data,codec,cancel,status=lambda _:None):
        self.codec=codec;self.cancel=cancel
        self.account=Path(data.account_dir()).resolve();self.base=self.account/'business/emoticon'
        token=hashlib.sha256((str(self.account)+'\0'+data.wxid).encode()).hexdigest()
        self.key_path=Path(getattr(data,'cache_root',None) or app_data_root())/'media-cache'/token/'emoticon-key.bin'
        self.key=None;self.packages=OrderedDict()
        self.package_lock=threading.Lock()
        try:
            value=self.key_path.read_bytes()
            if len(value)==16:self.key=value
        except OSError:pass

    def safe_read(self,path,limit=128*1024*1024):
        self.cancel();path=Path(path)
        try:
            if path.is_symlink() or not path.resolve().is_relative_to(self.account) or not path.is_file() or path.stat().st_size>limit:return None
            return path.read_bytes()
        except OSError:return None

    def plain(self,raw):
        if not raw:return None
        if image_prefix(raw):return raw
        plain=decrypt_cache(raw,self.key)
        return plain if plain and image_prefix(plain) else None

    def render(self,raw,keys=()):
        if not raw:return None
        direct=self.codec.sticker(raw)
        if direct:return direct
        for plain in encrypted_media_variants(raw,keys,self.cancel):
            image=self.codec.sticker(plain)
            if image:return image
        plain=self.plain(raw)
        return self.codec.sticker(plain) if plain else None

    def package_member(self,member,thumbnail=False):
        package=member.get('package_id')
        if not package:return None
        digest=hashlib.md5(package.encode()).hexdigest();kind='ThumbStore' if thumbnail else 'PersistStore'
        marker=(kind,digest)
        with self.package_lock:
            if marker in self.packages:
                plain=self.packages[marker]
                self.packages.move_to_end(marker)
            else:
                raw=self.safe_read(self.base/kind/digest[:2]/digest)
                plain=self.plain(raw) if raw else None
                # A package is one CBC stream; offsets point into plaintext.
                if plain is not None:
                    self.packages[marker]=plain
                    if len(self.packages)>2:self.packages.popitem(last=False)
        if plain is None:return None
        offset=member.get('thumb_offset' if thumbnail else 'offset',-1)
        size=member.get('thumb_size' if thumbnail else 'size',0)
        if not isinstance(offset,int) or not isinstance(size,int) or offset<0 or size<=0 or offset+size>len(plain):return None
        return self.codec.sticker(plain[offset:offset+size])

    def local(self,member,thumbnail=False):
        digest=member['md5']
        if not HASH.fullmatch(digest):return None
        game=from_hash(digest)
        if game:
            image=game_image(game)
            if image:return image
        metadata=member.get('metadata') or {};keys=[text(metadata.get('aes_key'))]
        kind='Thumb' if thumbnail else 'Persist'
        candidates=[self.base/kind/digest[:2]/(digest+('.thumb' if thumbnail else ''))]
        if not thumbnail:
            cache=self.account/'cache'
            if cache.is_dir():
                for month in sorted(cache.iterdir(),reverse=True):
                    if month.is_dir() and not month.is_symlink():candidates.append(month/'Emoticon'/digest[:2]/digest)
        for path in candidates:
            result=self.render(self.safe_read(path),keys)
            if result:return result
        return self.package_member(member,thumbnail)

    def resolve(self,member,resources,download=True):
        image=self.local(member)
        if image:return image,'original'
        info=member.get('metadata') or {};keys=[text(info.get('aes_key'))]
        def source(url,limit):
            if download:return resources._download(url,limit)
            path=resources.keys.path.parent/'downloads'/(hashlib.sha256(url.encode()).hexdigest()+'.media')
            try:return path if path.is_file() and not path.is_symlink() and path.stat().st_size<=limit else None
            except OSError:return None
        def cached_image(url,limit):
            self.cancel()
            path=source(url,limit)
            if path is None:return None
            try:
                with path.open('rb') as stream:
                    raw=stream.read(limit+1)
            except OSError:return None
            return self.render(raw,keys) if len(raw)<=limit else None
        for field in ('cdn_url','tp_url','encrypt_url','extern_url'):
            url=text(info.get(field))
            if not url:continue
            image=cached_image(url,24*1024*1024)
            if image:return image,'original'
        image=self.local(member,thumbnail=True)
        if image:return image,'thumbnail'
        if info.get('thumb_url'):
            image=cached_image(text(info['thumb_url']),8*1024*1024)
            if image:return image,'thumbnail'
        return None,'unavailable'
