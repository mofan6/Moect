"""Read only the outer Channels card, never unrelated URLs or quoted media."""
import re


def field(node, *keys):
    for key in keys:
        value = (node.get(key) or node.findtext(key) or '').strip()
        if value:
            return value
    return ''


def video_card(parent):
    feed = parent.find('finderFeed')
    if feed is None:
        feed = parent.find('finderfeed')
    if feed is None:
        return None
    info = dict(author=field(feed,'nickname','nickName'), description=field(feed,'desc','description'),
                object_id=field(feed,'objectId','objectid')[:128])
    for item in list(feed.findall('mediaList/media')) + list(feed.findall('medialist/media')) + list(feed.findall('media')):
        typ = field(item,'mediaType','mediatype','type').lower()
        url = field(item,'videoUrl','videoURL','videourl','url','cdnvideourl')
        digest = field(item,'videoMd5','videoMD5','videomd5','md5','fullmd5','filemd5').lower()
        if typ and typ not in ('4','video','mp4'):
            continue
        if not typ and not (field(item,'videoPlayDuration','videoDuration','duration','videoUrl','videourl','videoMd5')
                            or re.search(r'\.mp4(?:[?#]|$)',url,re.I)):
            continue
        hashes = [digest] if re.fullmatch('[a-f0-9]{32}',digest) else []
        name = field(item,'fileName','filename','videoFileName')
        if not hashes and re.fullmatch(r'[a-fA-F0-9]{32}\.mp4',name,re.I):
            hashes.append(name[:-4].lower())
        urls = []
        if url.startswith('https://') and not field(item,'decodeKey','decodekey','urlToken','urltoken','encryptKey'):
            urls.append(dict(url=url,field='finderFeed',role='main',encrypted=False))
        thumb = field(item,'thumbUrl','thumburl','coverUrl','coverurl')
        if thumb.startswith('https://'):
            urls.append(dict(url=thumb,field='thumburl',role='thumbnail',encrypted=False))
        return info, dict(hashes=hashes,main_hashes=hashes,thumbnail_hashes=[],paths=[],keys=[],urls=urls)
    return info, None
