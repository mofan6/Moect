"""Feed the recovered group recap directly from the visible Moect message stream."""

import base64
from contextlib import closing
from datetime import datetime
import hashlib
import io
import re
import sqlite3

from wx4 import WECHAT_TIME_ZONE
from .demo import DemoArchive
from .export_options import is_system_message
from .group_report import events, render, stats
from .inline_faces import face_catalog


_KINDS = {'miniprogram': 'miniProgram', 'chatrecord': 'chatHistory', 'live': 'channels', 'hongbao': 'redPacket'}
_AT = re.compile(r'@([^\s@\u2005]{1,32})(?=\s|$)')
_ID = re.compile(r'wxid_|@chatroom|local-msg:')


def _display(name, uid):
    name = name.strip() if isinstance(name, str) else ''
    return '' if name in ('', uid, uid.removesuffix('@chatroom')) or _ID.search(name) else name[:48]


def _context(archive, session, year):
    uid = session['username']
    data = getattr(archive, 'data', None)
    room = getattr(data, 'rooms', {}).get(uid, {})
    ctx = stats.GroupContext(
        uid,
        name=_display(session['display'], uid),
        member_count=room.get('_member_count', 0),
        self_username='demo_me' if isinstance(archive, DemoArchive) else getattr(data, 'wxid', ''),
        start=datetime(year, 1, 1, tzinfo=WECHAT_TIME_ZONE),
        end=datetime(year + 1, 1, 1, tzinfo=WECHAT_TIME_ZONE),
    )
    for member in getattr(data, 'room_members', {}).get(uid, ()):
        info = getattr(data, 'contacts', {}).get(member, {})
        places = {
            key: info[key][:24]
            for key in ('country', 'province', 'city')
            if isinstance(info.get(key), str) and not _ID.search(info[key])
        }
        ctx.members[member] = stats.MemberInfo(member, _display(data.name_of(member), member), **places)
    return ctx


def _stream(archive, ctx, names, bounds, check):
    demo = isinstance(archive, DemoArchive)
    ambiguous = {m.name for m in ctx.members.values() if m.name and not names.user(m.name)}

    def remember(uid, label):
        if uid and uid not in names.by_user:
            display = _display(label, uid)
            names.by_user[uid] = display or f'群友 {len(names.by_user) + 1}'
            if display and display not in ambiguous:
                if display in names.by_name:
                    ambiguous.add(display)
                    del names.by_name[display]
                else:
                    names.by_name[display] = uid

    if ctx.self_username:
        remember(ctx.self_username, '我')
    with closing(archive.messages(ctx.username, bounds, cancel=check, for_export=True, for_stats=True)) as rows:
        for row in rows:
            timestamp = int(row['create_time'])
            text = row.get('text') or ''
            if is_system_message(row):
                raw = (row.get('content') or '')[:65536]
                raw_type = row.get('raw_type') or row.get('type')
                event = events.parse_system_event(
                    raw, text[:4096], local_type=raw_type if isinstance(raw_type, int) else 10000
                )
                if event.kind != 'other':
                    yield stats.Message(timestamp, '', 'system', event=event)
                continue
            sender = row.get('sender_wxid') or ''
            if demo and not row.get('is_sender'):
                sender = row['sender']  # Demo rows share a single synthetic sender ID.
            if sender and sender not in names.by_user:
                remember(sender, row['sender'] if demo else archive.data.name_of(sender))
            kind = _KINDS.get(row['kind'], row['kind'])
            quote = row.get('_quote') or (row.get('extra') or {}).get('reply') or {}
            target = (
                (quote.get('sender_wxid') or names.user(quote.get('sender'))) if isinstance(quote, dict) else ''
            )
            if target and not demo and target not in names.by_user:
                remember(target, archive.data.name_of(target))
            mentions = ()
            if '@' in text and kind in ('text', 'quote'):
                mentions = tuple(
                    dict.fromkeys(
                        'notify@all' if token == '所有人' else names.user(token) for token in _AT.findall(text)
                    )
                )
            yield stats.Message(
                timestamp,
                sender,
                kind if kind in stats.KIND_LABELS else 'other',
                text,
                bool(row['is_sender']),
                mentions,
                target,
            )


def _uri(blob, mime):
    return 'data:image/' + mime + ';base64,' + base64.b64encode(blob).decode('ascii')


def local_portraits(archive, users, check):
    # No network access. Re-encoding small images also discards EXIF and large originals.
    from PIL import Image

    avatars = {}
    if hasattr(getattr(archive, 'avatars', None), 'blob'):
        for user in dict.fromkeys(users):
            check()
            try:
                blob = archive.avatars.blob(user, download=False)
                if not blob:
                    continue
                with Image.open(io.BytesIO(blob)) as image:
                    if image.width * image.height > 4000000:
                        continue
                    image.thumbnail((96, 96))
                    output = io.BytesIO()
                    image.convert('RGB').save(output, 'JPEG', quality=78)
                    avatars[user] = _uri(output.getvalue(), 'jpeg')
            except (OSError, ValueError, sqlite3.Error, Image.DecompressionBombError):
                continue
    return avatars


def _assets(archive, assets, result, check):
    avatars = local_portraits(archive, (m['user'] for m in result['faces'][:30]), check)
    emoji = {}
    catalog = face_catalog(str(assets.resolve()))
    for row in result['bracketEmoji']:
        item = catalog.get(row['code'])
        if not item:
            continue
        try:
            file = assets / 'wechat-faces' / item['file']
            if file.stat().st_size > 256 * 1024:
                continue
            blob = file.read_bytes()
        except OSError:
            continue
        if hashlib.sha256(blob).hexdigest() == item['sha256']:
            emoji[row['code']] = _uri(blob, 'png')
    return {'avatars': avatars, 'emoji': emoji}


def group_stats(archive, session, year, bounds, check, phrases):
    ctx = _context(archive, session, year)
    names = stats.Names(ctx, {})
    with closing(_stream(archive, ctx, names, bounds, check)) as messages:
        return stats.compute(messages, ctx, phrases_enabled=phrases, names=names)


def build_group(archive, session, year, bounds, check, assets):
    data = group_stats(archive, session, year, bounds, check, phrases=True)
    total = data['overview']['total']
    data.update(year=year, generatedAt=datetime.now(WECHAT_TIME_ZONE).strftime('%Y-%m-%d'))
    media = _assets(archive, assets, data, check)
    check(True)
    return dict(
        mode='group',
        year=year,
        total=total,
        display=data['group']['name'],
        hasEvents=bool(data['timeline']),
        pages=render.render_html(data, media),
    )
