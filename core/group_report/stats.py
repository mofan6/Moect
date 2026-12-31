"""群年度总结的统计：输入按时间排好的群消息，输出渲染需要的全部指标。

只依赖规整后的 ``Message``（与数据来源无关），所以可以直接用构造的消息测试。所有称号、文案都由数据决定，
不包含任何群专属内容；样本太少的指标给空值，渲染时整块不显示，不硬凑。
"""

from __future__ import annotations
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Iterable, Optional
from .events import SystemEvent
from wx4 import WECHAT_TIME_ZONE
from ..annual_stats import _expressions


def _local(ts):
    return datetime.fromtimestamp(ts, WECHAT_TIME_ZONE)


WEEKDAYS = ('周一', '周二', '周三', '周四', '周五', '周六', '周日')
KIND_LABELS = {
    'text': '文字',
    'quote': '引用回复',
    'image': '图片',
    'emoji': '表情包',
    'voice': '语音',
    'video': '视频',
    'link': '链接 / 文章',
    'miniProgram': '小程序',
    'channels': '视频号',
    'file': '文件',
    'chatHistory': '聊天记录',
    'redPacket': '红包',
    'transfer': '转账',
    'location': '位置',
    'card': '名片',
    'voip': '通话',
    'other': '其他',
}
KIND_ORDER = tuple(KIND_LABELS)
REPLY_WINDOW = 90
ICE_BREAK_GAP = 3600
DEAD_AIR_GAP = 1800
NIGHT_HOURS = range(0, 5)
WORK_HOURS = range(9, 18)
_BRACKET_EMOJI = re.compile('\\[[^\\[\\]\\s]{1,8}\\]')
_LAUGH = re.compile('(?:哈{2,}|[hH][aA](?:[hH][aA])+|233+|笑死|[xX]{2,}[dD]|😂|🤣)')
_HA_RUN = re.compile('哈+')
_SPACE = re.compile('\\s+')


@dataclass(slots=True)
class Message:
    ts: int
    sender: str
    kind: str
    text: str = ''
    is_self: bool = False
    at_users: tuple[str, ...] = ()
    quote_user: str = ''
    event: Optional[SystemEvent] = None


@dataclass
class MemberInfo:
    username: str
    name: str = ''
    avatar: str = ''
    country: str = ''
    province: str = ''
    city: str = ''
    is_friend: bool = False


@dataclass
class GroupContext:
    username: str
    name: str = ''
    owner: str = ''
    member_count: int = 0
    members: dict[str, MemberInfo] = field(default_factory=dict)
    self_username: str = ''
    start: datetime | None = None
    end: datetime | None = None


def _clip(text: str, limit: int) -> str:
    text = _SPACE.sub(' ', str(text or '')).strip()
    return text if len(text) <= limit else text[: limit - 1] + '…'


def _chars(text: str) -> int:
    return len(_SPACE.sub('', _BRACKET_EMOJI.sub('', text or '')))


def _repeat_key(text: str) -> str:
    return _SPACE.sub('', str(text or '')).casefold()


def _phrase_ok(text: str) -> bool:
    s = str(text or '').strip()
    if not 1 <= len(s) <= 30 or 'http' in s or s.startswith('<'):
        return False
    return bool(re.search('[\\u4e00-\\u9fffA-Za-z0-9]', _BRACKET_EMOJI.sub('', s))) or bool(
        _BRACKET_EMOJI.fullmatch(s)
    )


class Names:
    """username → 显示名；纯文本系统消息里只有昵称，反查回 username。"""

    def __init__(self, ctx: GroupContext, extra: dict[str, str]):
        self.by_user = {u: m.name or f'群友 {i}' for i, (u, m) in enumerate(ctx.members.items(), 1)}
        for user, name in extra.items():
            if name and user not in self.by_user:
                self.by_user[user] = name
        self.by_name = {}
        ambiguous = set()
        for user, name in self.by_user.items():
            if name in self.by_name and self.by_name[name] != user:
                ambiguous.add(name)
            self.by_name.setdefault(name, user)
        for name in ambiguous:
            del self.by_name[name]

    def name(self, user: str) -> str:
        name = self.by_user.get(user)
        if name and name != user:
            return name
        if not user:
            return '未知成员'
        label = f'群友 {len(self.by_user) + 1}'
        self.by_user[user] = label
        return label

    def user(self, name: str) -> str:
        return self.by_name.get(str(name or '').strip(), '')


def _top(counter: Counter, n: int) -> list[tuple[str, int]]:
    return [(k, v) for k, v in counter.most_common(n) if v > 0]


def compute(
    messages: Iterable[Message], ctx: GroupContext, *, phrases_enabled=False, names=None
) -> dict[str, Any]:
    """Single pass. Only keep counters and day summaries, never a second copy of all messages."""
    names = names or Names(ctx, {})
    counts = Counter()
    chars = Counter()
    text_counts = Counter()
    kinds = Counter()
    kind_by_user = defaultdict(Counter)
    heat = [[0] * 24 for _ in WEEKDAYS]
    months = Counter()
    days = Counter()
    day_users = defaultdict(Counter)
    active_days = defaultdict(set)
    night = Counter()
    at_recv = Counter()
    at_sent = Counter()
    at_all = 0
    quoted = Counter()
    quote_sent = Counter()
    pairs = Counter()
    ice = Counter()
    dead = Counter()
    laughs = Counter()
    revokes = Counter()
    revokes_total = 0
    pats = Counter()
    bracket_emoji = Counter()
    phrases = Counter()
    phrase_text = {}
    repeat_runs = Counter()
    repeat_follow = Counter()
    longest_ha = (0, '', 0)
    longest_msg = (0, '', 0)
    day_words = defaultdict(Counter)
    timeline = defaultdict(Counter)
    renames = []
    join_users = {}
    join_methods = Counter()
    inviters = Counter()
    leaves = 0
    first_ts = last_ts = 0
    prev_ts = 0
    prev_sender = ''
    prev_key = ''
    run_users = Counter()
    total = 0
    unknown_chars = 0
    self_count = 0

    def close_run():
        if len(run_users) >= 2 and sum(run_users.values()) >= 3:
            if prev_key in phrase_text:
                repeat_runs[prev_key] += 1
            run_users[next(iter(run_users))] -= 1
            repeat_follow.update(run_users)
        run_users.clear()

    for msg in messages:
        moment = _local(int(msg.ts))
        if msg.kind == 'system':
            event = msg.event
            if event is None:
                continue
            if event.kind != 'other':
                day = moment.strftime('%Y-%m-%d')
                timeline[day][event.kind] += 1
            actor = (
                event.actor or names.user(event.actor_name) or (ctx.self_username if event.actor_self else '')
            )
            if event.kind == 'revoke':
                revokes_total += 1
                if actor:
                    revokes[actor] += 1
            elif event.kind == 'pat' and actor:
                pats[actor] += 1
            elif event.kind == 'rename' and event.value:
                renames.append(
                    {
                        'date': moment.strftime('%Y-%m-%d'),
                        'by': names.name(actor) if actor else event.actor_name or '',
                        'name': _clip(event.value, 40),
                    }
                )
            elif event.kind == 'join' and event.join:
                join = event.join
                inviter = (
                    join.inviter
                    or names.user(join.inviter_name)
                    or (ctx.self_username if join.inviter_self else '')
                )
                members = list(join.members)
                if join.self_joined and ctx.self_username:
                    members.append((ctx.self_username, names.name(ctx.self_username)))
                added = 0
                for user, nick in members:
                    user = user or names.user(nick)
                    key = user or f'name:{nick}'
                    if key in join_users:
                        continue
                    join_users[key] = {
                        'username': user,
                        'name': names.name(user) if user else nick,
                        'ts': int(msg.ts),
                        'inviter': inviter,
                        'method': join.method,
                    }
                    added += 1
                if added:
                    join_methods[join.method] += added
                    if inviter:
                        inviters[inviter] += added

            elif event.kind == 'leave':
                leaves += 1
            continue
        sender = msg.sender
        total += 1
        if msg.is_self:
            self_count += 1
        first_ts = first_ts or int(msg.ts)
        last_ts = int(msg.ts)
        kinds[msg.kind] += 1
        heat[moment.weekday()][moment.hour] += 1
        months[moment.strftime('%Y-%m')] += 1
        day = moment.strftime('%Y-%m-%d')
        days[day] += 1
        if not sender:
            if msg.kind in ('text', 'quote'):
                unknown_chars += _chars(msg.text)
                _expressions(msg.text, day_words[day], bracket_emoji)
            close_run()
            prev_key = prev_sender = ''
            prev_ts = int(msg.ts)
            continue
        counts[sender] += 1
        kind_by_user[sender][msg.kind] += 1
        day_users[day][sender] += 1
        active_days[sender].add(day)
        if moment.hour in NIGHT_HOURS:
            night[sender] += 1
        if prev_ts:
            gap = int(msg.ts) - prev_ts
            if gap >= ICE_BREAK_GAP:
                ice[sender] += 1
            if gap >= DEAD_AIR_GAP and prev_sender and prev_sender != sender:
                dead[prev_sender] += 1
            if 0 <= gap <= REPLY_WINDOW and prev_sender and prev_sender != sender:
                pairs[tuple(sorted((prev_sender, sender)))] += 1
        for user in msg.at_users:
            if user in ('notify@all', 'announcement@all'):
                at_all += 1
            elif user and user != sender:
                at_recv[user] += 1
                at_sent[sender] += 1
        if msg.quote_user and msg.quote_user != sender:
            quoted[msg.quote_user] += 1
            quote_sent[sender] += 1
        text = msg.text if msg.kind in ('text', 'quote') else ''
        key = ''
        if text:
            n = _chars(text)
            chars[sender] += n
            text_counts[sender] += 1
            if n > longest_msg[0]:
                longest_msg = n, sender, int(msg.ts)
            _expressions(text, day_words[day], bracket_emoji)
            if _LAUGH.search(text):
                laughs[sender] += 1
            for run in _HA_RUN.findall(text):
                if len(run) > longest_ha[0]:
                    longest_ha = len(run), sender, int(msg.ts)
            if msg.kind == 'text':
                if _phrase_ok(text):
                    key = _repeat_key(text)
                    if phrases_enabled and (key in phrases or len(phrases) < 50000):
                        phrases[key] += 1
                        phrase_text.setdefault(key, _clip(text, 30))
        if key != prev_key:
            close_run()
        if key:
            run_users[sender] += 1
        prev_key = key
        prev_ts, prev_sender = int(msg.ts), sender
    close_run()
    people = len(counts)
    hours = list(map(sum, zip(*heat)))
    weekdays = list(map(sum, heat))
    span_days = _span_days(ctx, first_ts, last_ts)
    weekday_total = sum(weekdays[:5])
    work = sum((hours[h] for h in WORK_HOURS))
    top10 = sum((v for _, v in counts.most_common(10)))

    def rank(counter: Counter, n: int = 10, *, minimum: int = 1) -> list[dict[str, Any]]:
        return [
            {'user': u, 'name': names.name(u), 'value': v} for u, v in counter.most_common(n) if v >= minimum
        ]

    talkers = []
    for user, value in counts.most_common(10):
        talkers.append(
            {
                'user': user,
                'name': names.name(user),
                'value': value,
                'chars': chars[user],
                'avg': round(chars[user] / text_counts[user], 1) if text_counts[user] else 0,
                'days': len(active_days[user]),
            }
        )
    me = None
    if ctx.self_username and counts.get(ctx.self_username):
        ordered = [u for u, _ in counts.most_common()]
        user = ctx.self_username
        me = {
            'user': user,
            'name': names.name(user),
            'rank': ordered.index(user) + 1,
            'value': counts[user],
            'chars': chars[user],
            'days': len(active_days[user]),
            'night': night[user],
            'emoji': kind_by_user[user]['emoji'],
            'redPacket': kind_by_user[user]['redPacket'],
            'atRecv': at_recv[user],
        }
    peak_day = min(days.items(), key=(lambda kv: (-kv[1], kv[0])), default=('', 0))
    top_days = []
    for day, value in sorted(days.items(), key=(lambda kv: (-kv[1], kv[0])))[:5]:
        top_days.append(
            {
                'date': day,
                'weekday': WEEKDAYS[datetime.strptime(day, '%Y-%m-%d').weekday()],
                'value': value,
                'people': len(day_users[day]),
                'top': [
                    {'user': u, 'name': names.name(u), 'value': v} for u, v in day_users[day].most_common(3)
                ],
            }
        )
    calendar = _calendar(ctx, days, first_ts, last_ts)
    mix = [{'key': k, 'label': KIND_LABELS[k], 'value': kinds[k]} for k in KIND_ORDER if kinds.get(k)]

    def kind_king(kind: str, minimum: int = 3) -> dict[str, Any] | None:
        counter = Counter({u: c[kind] for u, c in kind_by_user.items() if c[kind]})
        best = counter.most_common(1)
        return (
            {'user': best[0][0], 'name': names.name(best[0][0]), 'value': best[0][1]}
            if best and best[0][1] >= minimum
            else None
        )

    awards = _awards(
        names,
        counts,
        chars,
        text_counts,
        night,
        dead,
        ice,
        revokes,
        laughs,
        repeat_follow,
        pats,
        longest_ha,
        longest_msg,
        active_days,
        span_days,
        kind_king,
    )
    totals = Counter()
    for summary in day_words.values():
        totals.update(summary)
    words = [dict(word=w, count=c) for w, c in totals.most_common(24) if c >= 3]
    for row in top_days:
        row['words'] = [w for w, count in day_words[row['date']].most_common(5) if count >= 3]
    repeats = [{'text': phrase_text[k], 'runs': v} for k, v in repeat_runs.most_common(8) if v >= 2]
    common = [
        {'text': phrase_text[k], 'value': v}
        for k, v in phrases.most_common(40)
        if v >= 5
        if len(phrase_text[k]) >= 2
    ][:10]
    rich = Counter({u: c['redPacket'] for u, c in kind_by_user.items() if c['redPacket']})
    cp = [
        {'a': names.name(a), 'b': names.name(b), 'ua': a, 'ub': b, 'value': v}
        for (a, b), v in pairs.most_common(6)
        if v >= 5
    ]
    newcomers = _newcomers(ctx, names, join_users, join_methods, inviters, counts)
    region = _regions(ctx, counts)
    return {
        'group': {
            'username': ctx.username,
            'name': _group_name(ctx, names, counts),
            'memberCount': ctx.member_count,
            'owner': names.name(ctx.owner) if ctx.owner else '',
        },
        'range': {
            'start': ctx.start.strftime('%Y-%m-%d') if ctx.start else '',
            'end': (ctx.end - timedelta(seconds=1)).strftime('%Y-%m-%d') if ctx.end else '',
            'first': _local(first_ts).strftime('%Y-%m-%d') if first_ts else '',
            'last': _local(last_ts).strftime('%Y-%m-%d') if last_ts else '',
            'days': span_days,
            'activeDays': len(days),
        },
        'overview': {
            'total': total,
            'people': people,
            'chars': sum(chars.values()) + unknown_chars,
            'perDay': round(total / span_days) if span_days else 0,
            'peakDay': peak_day[0],
            'peakValue': peak_day[1],
            'selfCount': self_count,
            'top10Share': round(top10 / total * 100, 1) if total else 0,
            'workShare': round(work / total * 100, 1) if total else 0,
            'weekdayShare': round(weekday_total / total * 100, 1) if total else 0,
        },
        'calendar': calendar,
        'talkers': talkers,
        'faces': rank(counts, 30),
        'me': me,
        'mix': mix,
        'kindKings': {
            k: kind_king(k) for k in ('image', 'emoji', 'quote', 'link', 'video', 'voice', 'redPacket')
        },
        'hours': hours,
        'heat': heat,
        'weekdays': weekdays,
        'months': [{'month': m, 'value': months[m]} for m in sorted(months)],
        'words': words,
        'commonPhrases': common,
        'repeats': repeats,
        'bracketEmoji': [{'code': k, 'value': v} for k, v in bracket_emoji.most_common(8) if v >= 3],
        'awards': awards,
        'mentions': {'recv': rank(at_recv, 5, minimum=3), 'sent': rank(at_sent, 5, minimum=3), 'all': at_all},
        'quotes': {'recv': rank(quoted, 5, minimum=3), 'sent': rank(quote_sent, 5, minimum=3)},
        'pairs': cp,
        'redPackets': {
            'total': kinds.get('redPacket', 0),
            'transfers': kinds.get('transfer', 0),
            'top': rank(rich, 7),
        },
        'topDays': top_days,
        'renames': renames,
        'timeline': timeline,
        'revokesTotal': revokes_total,
        'leaves': leaves,
        'newcomers': newcomers,
        'region': region,
    }


def _group_name(ctx: GroupContext, names: Names, counts: Counter) -> str:
    """没起群名的群像微信一样用几位群友的名字拼出来；群号本身不写进报告。"""

    if ctx.name and ctx.name != ctx.username and not ctx.name.endswith('@chatroom'):
        return ctx.name
    users = [u for u, _ in counts.most_common(3)] or list(ctx.members)[:3]
    picked = [names.name(u) for u in users if u]
    return '、'.join(picked) + ('等人的群聊' if len(picked) >= 3 else '的群聊') if picked else '群聊'


def _span_days(ctx: GroupContext, first_ts: int, last_ts: int) -> int:
    if not first_ts:
        return 0
    start = max(ctx.start, _local(first_ts)) if ctx.start else _local(first_ts)
    end = _local(last_ts)
    if ctx.end:
        end = min(ctx.end - timedelta(seconds=1), max(end, start))
    return (end.date() - start.date()).days + 1


def _calendar(ctx: GroupContext, days: Counter, first_ts: int, last_ts: int) -> dict[str, Any]:
    """按周排列；整年报告保留没有记录的日期，只有活跃日参与分位数计算。"""

    if not first_ts:
        return {'cells': [], 'pad': 0, 'levels': []}
    start = (ctx.start or _local(first_ts)).date()
    end = (ctx.end - timedelta(seconds=1) if ctx.end else _local(last_ts)).date()
    values = sorted((v for v in days.values() if v > 0))

    def q(p: float) -> int:
        return values[min(len(values) - 1, int(len(values) * p))] if values else 0

    edges = [q(0.2), q(0.45), q(0.7), q(0.9)]
    cells = []
    cursor = start
    while cursor <= end:
        key = cursor.strftime('%Y-%m-%d')
        value = days.get(key, 0)
        level = 0 if value <= 0 else 1 + sum((1 for edge in edges if value > edge))
        cells.append({'d': key, 'w': WEEKDAYS[cursor.weekday()], 'c': value, 'l': min(level, 5)})
        cursor += timedelta(days=1)
    return {'cells': cells, 'pad': start.weekday(), 'levels': edges}


def _awards(
    names,
    counts,
    chars,
    text_counts,
    night,
    dead,
    ice,
    revokes,
    laughs,
    repeat_follow,
    pats,
    longest_ha,
    longest_msg,
    active_days,
    span_days,
    kind_king,
) -> list[dict[str, Any]]:
    """群像奖项：每项取第一名；不够门槛的奖项不出。文案全部来自数据。"""

    out = []

    def add(icon: str, title: str, counter: Counter, unit: str, minimum: int, note: str = '') -> None:
        top = counter.most_common(2)
        if not top or top[0][1] < minimum:
            return
        detail = f'{top[0][1]:,} {unit}'
        if len(top) > 1 and top[1][1] >= minimum:
            detail += f'（第二名 {names.name(top[1][0])} {top[1][1]:,}）'
        out.append(
            {
                'icon': icon,
                'title': title,
                'user': top[0][0],
                'winner': names.name(top[0][0]),
                'detail': note + detail if note else detail,
            }
        )

    add('🌙', '深夜守夜人（0–5 点）', night, '条深夜发言', 10)
    add('🔥', '破冰唤醒师', ice, '次在群里安静 1 小时后第一个开口', 3)
    add('❄️', '话题终结者', dead, '次发完消息后群里 30 分钟没人接', 5)
    add('🦜', '复读机之王', repeat_follow, '次跟着复读', 5)
    add('🤣', '捧场笑神', laughs, '条带笑的消息', 20)
    add('🥷', '撤回大师', revokes, '次撤回', 5)
    add('👋', '拍一拍狂魔', pats, '次拍一拍', 5)
    avg_floor = max(30, max(text_counts.values(), default=0) // 20)
    avg = Counter({u: round(chars[u] / text_counts[u], 1) for u in text_counts if text_counts[u] >= avg_floor})
    if avg:
        best = avg.most_common(1)[0]
        if best[1] >= 12:
            out.append(
                {
                    'icon': '📜',
                    'title': '小作文宗师',
                    'user': best[0],
                    'winner': names.name(best[0]),
                    'detail': f'平均每条 {best[1]} 字',
                }
            )
        worst = min(avg.items(), key=(lambda kv: kv[1]))
        if worst[1] <= 6 and text_counts[worst[0]] >= 100:
            out.append(
                {
                    'icon': '⚡',
                    'title': '极致省流王',
                    'user': worst[0],
                    'winner': names.name(worst[0]),
                    'detail': f'{text_counts[worst[0]]:,} 条文字，平均每条 {worst[1]} 字',
                }
            )
    if span_days >= 14:
        loyal = Counter({u: len(d) for u, d in active_days.items()})
        top = loyal.most_common(1)
        if top and top[0][1] >= span_days * 0.6:
            out.append(
                {
                    'icon': '📅',
                    'title': '全勤打卡王',
                    'user': top[0][0],
                    'winner': names.name(top[0][0]),
                    'detail': f'{span_days} 天里有 {top[0][1]} 天在群里发言',
                }
            )
    if longest_ha[0] >= 10:
        out.append(
            {
                'icon': '😆',
                'title': '最长一串哈',
                'user': longest_ha[1],
                'winner': names.name(longest_ha[1]),
                'detail': f'{_local(longest_ha[2]):%m-%d} 一口气打了 {longest_ha[0]} 个「哈」',
            }
        )
    if longest_msg[0] >= 200:
        out.append(
            {
                'icon': '✍️',
                'title': '最长一条消息',
                'user': longest_msg[1],
                'winner': names.name(longest_msg[1]),
                'detail': f'{_local(longest_msg[2]):%m-%d} 单条 {longest_msg[0]:,} 字',
            }
        )
    for kind, icon, title, unit, minimum in (
        ('image', '📷', '发图狂魔', '张图片', 50),
        ('emoji', '🎭', '斗图之王', '个表情包', 50),
        ('video', '🎬', '视频搬运工', '个视频', 20),
        ('voice', '🎙️', '语音达人', '条语音', 30),
        ('link', '🔗', '干货搬运工', '条链接', 20),
    ):
        king = kind_king(kind, minimum)
        if king:
            out.append(
                {
                    'icon': icon,
                    'title': title,
                    'user': king['user'],
                    'winner': king['name'],
                    'detail': f'{king["value"]:,} {unit}',
                }
            )
    return out[:12]


def _newcomers(
    ctx: GroupContext,
    names: Names,
    join_users: dict[str, dict[str, Any]],
    methods: Counter,
    inviters: Counter,
    counts: Counter,
) -> dict[str, Any]:
    rows = sorted(join_users.values(), key=(lambda r: r['ts']))
    resolved = [r for r in rows if r['username']]
    still_in = [r for r in resolved if r['username'] in ctx.members] if ctx.members else []
    talk = Counter({r['username']: counts[r['username']] for r in resolved if counts.get(r['username'])})
    monthly = Counter((_local(r['ts']).strftime('%Y-%m') for r in rows))
    region = _region_counter(ctx, [r['username'] for r in resolved])
    return {
        'total': len(rows),
        'resolved': len(resolved),
        'stillIn': len(still_in) if ctx.members else None,
        'spoke': len(talk),
        'methods': {
            'invite': methods.get('invite', 0),
            'qr': methods.get('qr', 0),
            'join': methods.get('join', 0),
        },
        'inviters': [
            {'user': u, 'name': names.name(u), 'value': v} for u, v in inviters.most_common(5) if v >= 2
        ],
        'months': [{'month': m, 'value': monthly[m]} for m in sorted(monthly)],
        'mostTalkative': [{'user': u, 'name': names.name(u), 'value': v} for u, v in talk.most_common(3)],
        'region': region,
    }


def _region_counter(ctx: GroupContext, users: list[str]) -> dict[str, Any]:
    """按省（国内）/ 国家或地区（海外）汇总；没有公开地区的成员单独计数。"""

    places = Counter()
    cities = Counter()
    domestic = overseas = known = 0
    for user in users:
        member = ctx.members.get(user)
        place = _place(member)
        if member is None or not place:
            continue
        known += 1
        if place in DOMESTIC_PLACES:
            domestic += 1
        else:
            overseas += 1
        if place != '中国大陆':
            places[place] += 1
            if member.city and place in DOMESTIC_PLACES:
                cities[f'{place}·{member.city}' if member.city != place else place] += 1
    return {
        'total': len(users),
        'known': known,
        'domestic': domestic,
        'overseas': overseas,
        'places': [{'name': k, 'value': v} for k, v in places.most_common(40)],
        'cities': [{'name': k, 'value': v} for k, v in cities.most_common(8) if v >= 2],
    }


DOMESTIC_PLACES = frozenset(
    '\n北京 天津 河北 山西 内蒙古 辽宁 吉林 黑龙江 上海 江苏 浙江 安徽 福建 江西 山东 河南 湖北 湖南 广东 广西 海南 重庆 四川\n贵州 云南 西藏 陕西 甘肃 青海 宁夏 新疆 香港 澳门 台湾 中国大陆\n'.split()
)
_SAR = {'中国香港': '香港', '中国澳门': '澳门', '中国台湾': '台湾', 'HK': '香港', 'MO': '澳门', 'TW': '台湾'}


def _place(member: MemberInfo | None) -> str:
    """成员所在的省级地区（国内）或国家/地区（海外）；国内没填省份记为「中国大陆」，只计入国内人数。"""

    if member is None:
        return ''
    if member.country in _SAR:
        return _SAR[member.country]
    if member.country in ('中国大陆', ''):
        province = re.sub('(省|市|自治区|壮族|回族|维吾尔|特别行政区)+$', '', member.province or '')
        return province if province in DOMESTIC_PLACES else '中国大陆' if member.country else ''
    return member.country


def _regions(ctx: GroupContext, counts: Counter) -> dict[str, Any]:
    members = list(ctx.members)
    result = _region_counter(ctx, members)
    talk = Counter()
    for user, value in counts.items():
        place = _place(ctx.members.get(user))
        if place and place != '中国大陆':
            talk[place] += value
    result['talk'] = [{'name': k, 'value': v} for k, v in talk.most_common(5)]
    return result
