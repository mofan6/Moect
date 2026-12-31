"""Selection and read-only, per-export aliases shared by preview and all writers."""
from contextlib import closing
from threading import Lock


def sender_options(payload):
    ids = payload.get('sender_ids', payload.get('senderIds', ()))
    exclude = payload.get('exclude_senders', payload.get('excludeSenders', False))
    if ids is None:
        ids = ()
    if exclude is None:
        exclude = False
    if (not isinstance(ids, (list, tuple, frozenset)) or not isinstance(exclude, bool)
            or any(not isinstance(uid, str) or not uid.strip() for uid in ids)):
        raise ValueError('群成员筛选无效，请重新选择。')
    return {'sender_ids': frozenset(ids), 'exclude_senders': exclude} if ids else {}


def sender_matches(msg, options):
    ids = options.get('sender_ids')
    return not ids or (msg.get('sender_wxid') in ids) != options.get('exclude_senders', False)


def entry_matches(msg, entries):
    return f"{msg['shard']}_{msg['local_id']}_{msg['server_id']}" in entries


def prepare_sessions(sessions, options):
    if options.get('sender_ids') and (len(sessions) != 1 or not sessions[0]['username'].endswith('@chatroom')):
        raise ValueError('指定成员时请单独选择一个群聊。')
    if not options.get('privacy_mode'):
        return sessions

    # Shared only by concurrent workers of this job. Never cache the address book across accounts.
    lock, contacts = Lock(), None

    def roster(data):
        nonlocal contacts
        with lock:
            if contacts is None:
                from .share_text import Contacts
                names = ((uid, (uid, item.get('nick_name'), item.get('remark'), item.get('alias')))
                         for uid, item in getattr(data, 'contacts', {}).items() if not uid.startswith('#id:'))
                contacts = Contacts(names)
            return contacts

    def alias(session, index):
        group = session['username'].endswith('@chatroom')
        return dict(session, display=('脱敏群聊 ' if group else '脱敏会话 ') + str(index),
                    _alias=f'share_{index}' + ('@chatroom' if group else ''), _roster=roster)

    return [alias(row, index) for index, row in enumerate(sessions, 1)]


def redactor(archive, session):
    from .share_text import Deid
    data = getattr(archive, 'data', None)
    return Deid(session['_roster'](data), getattr(data, 'wxid', None), session['username'], session['_alias'])


def preview_sample(service, payload):
    from .service import options_from
    from .export_options import is_system_message
    uid = payload.get('session')
    if not isinstance(uid, str) or not uid:
        raise ValueError('请先选择要预览的会话。')
    options = options_from(dict(payload, privacy_mode=True))
    selected = payload.get('selectedEntries')
    if selected is not None and (not isinstance(selected, list) or not selected or
                                 not all(isinstance(key,str) and key for key in selected)):
        raise ValueError('请先选择需要预览的消息。')
    entries = set(selected or ())
    session, = prepare_sessions([{'username':uid}], options)
    sample = []
    with service._read_session(uid, payload.get('scope')) as (archive, _):
        masker = redactor(archive, session)
        with closing(archive.messages(uid, options, for_export=True)) as source:
            for msg in source:
                if entries and not entry_matches(msg, entries):
                    continue
                if not sender_matches(msg, options) or not options['include_system_messages'] and is_system_message(msg):
                    continue
                safe = masker.project(msg)
                sample.append({'sender':safe['sender'], 'text':safe['text'][:500], 'time':safe['time_str']})
                if len(sample) == 6:
                    break
    return sample
