"""群系统消息里的事件：入群、改群名、撤回、退群、拍一拍。

微信 4.x 的入群/改名提示多数是 ``sysmsgtemplate``：模板里的 ``$names$``、``$adder$`` 等占位符对应
``<link>`` 里带 username 的成员列表，能准确拿到新成员身份；较早的记录只有纯文本（``"甲"邀请"乙、丙"加入了群聊``），
只能拿到昵称，由统计阶段再按昵称对回成员。都是纯函数，不读数据库。
"""

from __future__ import annotations
import re
from dataclasses import dataclass, field
from html import unescape

_TEMPLATE = re.compile('<template>\\s*(?:<!\\[CDATA\\[)?(.*?)(?:\\]\\]>)?\\s*</template>', re.S)
_LINK = re.compile('<link\\b([^>]*)>(.*?)</link>', re.S)
_LINK_NAME = re.compile('\\bname\\s*=\\s*[\\"\']([^\\"\']+)[\\"\']')
_MEMBER = re.compile('<member>(.*?)</member>', re.S)
_TAG = {
    tag: re.compile(f'<{tag}>\\s*(?:<!\\[CDATA\\[)?(.*?)(?:\\]\\]>)?\\s*</{tag}>', re.S)
    for tag in ('username', 'nickname', 'plain', 'fromusername', 'pattedusername')
}
_Q = '["“”「」\']'
_NAME = f'{_Q}(.+?){_Q}'
_PLAIN_JOIN = (
    ('invite', re.compile(f'^{_NAME}\\s*邀请\\s*{_NAME}\\s*加入了?群聊')),
    ('qr', re.compile(f'^{_NAME}\\s*通过扫描\\s*{_NAME}\\s*分享的二维码加入群聊')),
    ('qr_self_from', re.compile(f'^{_NAME}\\s*通过扫描你分享的二维码加入群聊')),
    ('self_invite', re.compile(f'^你邀请\\s*{_NAME}\\s*加入了?群聊')),
    ('invited_self', re.compile(f'^{_NAME}\\s*邀请你(?:和\\s*{_NAME})?\\s*加入了?群聊')),
    ('self_qr', re.compile('^你通过扫描(?:.+?分享的)?二维码加入群聊')),
    ('self_join', re.compile('^你加入了群聊')),
    ('join', re.compile(f'^{_NAME}\\s*加入了?群聊')),
)
_RENAME = re.compile(f'^(?:{_NAME}|(你))\\s*修改群名为\\s*{_NAME}')
_REVOKE = re.compile(f'^(?:{_NAME}|(你))\\s*(?:撤回了一条消息|尝试撤回(?:一条|此)消息)')
_LEAVE = re.compile('移出(?:了)?群聊|退出了?群聊')
_PAT_TEXT = re.compile(f'^{_NAME}\\s*拍了拍\\s*')


@dataclass
class JoinEvent:
    method: str = 'invite'
    inviter: str = ''
    inviter_name: str = ''
    inviter_self: bool = False
    members: list[tuple[str, str]] = field(default_factory=list)
    self_joined: bool = False


@dataclass
class SystemEvent:
    kind: str
    join: JoinEvent | None = None
    actor: str = ''
    actor_name: str = ''
    actor_self: bool = False
    value: str = ''


def _tag(name: str, text: str) -> str:
    match = _TAG[name].search(text)
    return unescape(match.group(1)).strip() if match else ''


def _split_names(text: str) -> list[str]:
    return [part.strip() for part in str(text or '').split('、') if part.strip()]


def _template_links(raw: str) -> dict[str, dict]:
    links = {}
    for attrs, body in _LINK.findall(raw):
        name_match = _LINK_NAME.search(attrs)
        if not name_match:
            continue
        members = [(_tag('username', item), _tag('nickname', item)) for item in _MEMBER.findall(body)]
        links[name_match.group(1)] = {
            'members': [m for m in members if m[0] or m[1]],
            'plain': _tag('plain', body),
        }
    return links


def _join_from_template(template: str, links: dict[str, dict]) -> JoinEvent | None:
    if '加入' not in template or '群聊' not in template:
        return
    event = JoinEvent()
    if '扫描' in template:
        event.method = 'qr'
        newcomer_keys = ('adder', 'names', 'username')
        inviter_key = 'from'
        event.inviter_self = '扫描你' in template
    else:
        newcomer_keys = ('names',)
        inviter_key = 'username'
        event.inviter_self = template.lstrip().startswith('你邀请')
        if '邀请' not in template:
            event.method = 'join'
    for key in newcomer_keys:
        if key in links and key != inviter_key:
            event.members = list(links[key]['members'])
            if not event.members and links[key]['plain']:
                event.members = [('', name) for name in _split_names(links[key]['plain'])]
            break
    inviter = links.get(inviter_key)
    if inviter and inviter['members'] and not event.inviter_self:
        event.inviter, event.inviter_name = inviter['members'][0]
    event.self_joined = bool(re.search('邀请你|^你通过扫描|^你加入', template.lstrip()))
    if not event.members and not event.self_joined:
        return
    return event


def _join_from_text(text: str) -> JoinEvent | None:
    for kind, pattern in _PLAIN_JOIN:
        match = pattern.search(text)
        if not match:
            continue
        groups = match.groups()
        event = JoinEvent()
        if kind == 'invite':
            event.inviter_name, event.members = groups[0], [('', n) for n in _split_names(groups[1])]
        elif kind == 'qr':
            event.method = 'qr'
            event.members, event.inviter_name = [('', n) for n in _split_names(groups[0])], groups[1]
        elif kind == 'qr_self_from':
            event.method, event.inviter_self = 'qr', True
            event.members = [('', n) for n in _split_names(groups[0])]
        elif kind == 'self_invite':
            event.inviter_self, event.members = True, [('', n) for n in _split_names(groups[0])]
        elif kind == 'invited_self':
            event.inviter_name, event.self_joined = groups[0], True
            event.members = [('', n) for n in _split_names(groups[1] or '')]
        elif kind == 'self_qr':
            event.method, event.self_joined = 'qr', True
        elif kind == 'self_join':
            event.method, event.self_joined = 'join', True
        else:
            event.method, event.members = 'join', [('', n) for n in _split_names(groups[0])]
        return event


def parse_system_event(raw: str, text: str, *, local_type: int = 10000) -> SystemEvent:
    """``raw``：解码后的原始内容（可能是 XML）；``text``：``_parse_system_message_content`` 得到的提示文字。"""

    raw = str(raw or '')
    text = str(text or '').strip()
    low = raw.lower()
    is_pat = (
        'type="pat"' in low
        or '<pat>' in low
        or '<patinfo' in low
        or int(local_type) >> 32 == 62
        or local_type & 4294967295 == 10002
        and '拍了拍' in text
    )
    if is_pat:
        actor = _tag('fromusername', raw)
        match = _PAT_TEXT.search(text) if not actor else None
        return SystemEvent('pat', actor=actor, actor_name=match.group(1) if match else '')
    if 'revokemsg' in low or '撤回' in text:
        match = _REVOKE.search(text)
        if match:
            return SystemEvent('revoke', actor_name=match.group(1) or '', actor_self=bool(match.group(2)))
        if '撤回' in text:
            return SystemEvent('revoke')
    template_match = _TEMPLATE.search(raw)
    template = unescape(template_match.group(1)).strip() if template_match else ''
    if template:
        links = _template_links(raw)
        if '修改群名为' in template:
            actor = (links.get('username') or {}).get('members') or [('', '')]
            value = (links.get('remark') or {}).get('plain') or ''
            if not value:
                match = _RENAME.search(text)
                value = match.group(3) if match else ''
            return SystemEvent(
                'rename',
                actor=actor[0][0],
                actor_name=actor[0][1],
                actor_self=template.lstrip().startswith('你'),
                value=value,
            )
        join = _join_from_template(template, links)
        if join is not None:
            return SystemEvent('join', join=join)
    match = _RENAME.search(text)
    if match:
        return SystemEvent(
            'rename', actor_name=match.group(1) or '', actor_self=bool(match.group(2)), value=match.group(3)
        )
    join = _join_from_text(text)
    if join is not None:
        return SystemEvent('join', join=join)
    if _LEAVE.search(text) and '拍了拍' not in text:
        return SystemEvent('leave')
    return SystemEvent('other')
