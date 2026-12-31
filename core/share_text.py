"""Text redaction adapted from wuuud 2.11 persona/deid.py for Moect offline sharing."""

import re
from string import ascii_uppercase


_PATTERNS = (
    (re.compile(r'https?://[^\s]+', re.I), '[链接]'),
    (re.compile('(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\\.[A-Za-z]{2,}'), '[邮箱]'),
    (re.compile('(?<![0-9A-Za-z])[1-9]\\d{5}[ -]?(?:19|20)\\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\\d|3[01])[ -]?\\d{3}[\\dXx](?![0-9A-Za-z])'), '[证件号]'),
    (re.compile('(?<!\\d)\\d{16,19}(?!\\d)|(?<![\\d-])\\d{4}(?:[ -]\\d{4}){3}(?:[ -]?\\d{1,3})?(?![\\d-])'), '[卡号]'),
    (re.compile('(?<!\\d)(?:\\+?86[- .]?)?1[3-9]\\d(?:[- .]?\\d{4}[- .]?\\d{4}|[- .]\\d{3}[- .]\\d{5}|\\d[- .]\\d{3}[- .]\\d{4}|\\d[- .]\\d{4}[- .]\\d{3})(?!\\d)'), '[手机号]'),
    (re.compile('(?<![\\d(（])(?:[(（]0\\d{2,3}[)）]|0\\d{2,3}-)\\s?\\d{7,8}(?!\\d)'), '[电话]'),
    (re.compile('((?:密码|口令|验证码|password|passwd)\\s*(?:是|为|:|：)?\\s*)[\\x21-\\x7e]{4,40}', re.I), '\\1[已隐藏]'),
    (re.compile('(?<![0-9A-Za-z.])(?=(?:[A-Za-z]*\\d){3})(?=\\d*[A-Za-z])[A-Za-z0-9]{8,}(?![0-9A-Za-z.])'), '[编号或口令]'),
    (re.compile('(?<![\\d.])\\d{10,15}(?![\\d.])'), '[号码]'),
)
_KINDS = {
    'image':'图片', 'emoji':'表情', 'sticker':'表情', 'voice':'语音', 'video':'视频',
    'link':'链接', 'file':'文件', 'transfer':'转账', 'redPacket':'红包', 'location':'位置',
    'voip':'通话', 'card':'名片', 'contactCard':'名片', 'miniprogram':'小程序',
    'system':'系统消息', 'chatrecord':'聊天记录',
}
GENERIC_NAMES = frozenset('宝贝 宝宝 宝贝儿 亲爱的 老婆 老公 媳妇 媳妇儿 老婆大人 老公大人 爱人 对象 男朋友 女朋友 男友 女友\n爸爸 妈妈 老爸 老妈 爸比 妈咪 哥哥 姐姐 弟弟 妹妹 爷爷 奶奶 外公 外婆 姥姥 姥爷 叔叔 阿姨 舅舅 姑姑 老大 老板 领导 师傅 老师\n同学 猪猪 乖乖 小可爱 心肝 baby honey dear'.split())
_SECRET_HINT = re.compile('密码|口令|验证码|password|passwd|wifi', re.I)
_ROSTER = re.compile('\\[(?:证件号|卡号)\\]')
_NUMBERS = re.compile('\\[(?:手机号|电话|号码|邮箱)\\]')
ROSTER_TEXT = '[含证件或多个号码的资料，已省略]'
_LONE_SECRET = re.compile('(?=.*[\\d\\W_])[\\x21-\\x7e]{6,40}')
_NUM_TR = str.maketrans({**{chr(65296 + i): str(i) for i in range(10)}, '－': '-', '‐': '-', '‑': '-', '–': '-', '—': '-', '　': ' ', '＋': '+', '（': '(', '）': ')'})

def _sub(pattern, token, text):
    probe = text.translate(_NUM_TR)
    if probe == text:
        return pattern.sub(token, text)
    out, last = [], 0
    for m in pattern.finditer(probe):
        out += [text[last:m.start()], m.expand(token)]
        last = m.end()
    return ''.join(out) + text[last:]

def mask(text):
    '''先替换号码、链接和口令，再处理姓名。'''

    probe = text.translate(_NUM_TR)
    if probe == text:
        for pattern, token in _PATTERNS:
            text = pattern.sub(token, text)
    else:
        for pattern, token in _PATTERNS:
            text = _sub(pattern, token, text)
    return text

def _roster(masked):
    '''抹号后的文字像名单、证件或账号资料：带证件号、卡号，或两个以上号码。'''

    return bool(_ROSTER.search(masked)) or len(_NUMBERS.findall(masked)) >= 2

ROSTER_ROWS = 3
_ROW_NAME_HEAD = re.compile('姓名|名字|联系人|成员|学生|员工|收件人|负责人|学员|人员|\\bname\\b', re.I)
_ROW_LABEL = re.compile('^\\[[^\\]]*\\]\\s*')

def _cells(line):
    """表格的一行 → 格子数（' | '、制表符、逗号分隔；去掉开头的「[标签] 」）；不像表格行时 0。"""

    line = _ROW_LABEL.sub('', str(line or '')).strip()
    for sep in (' | ', '\t', ',', '，'):
        if sep in line:
            return len(line.split(sep))
    return 0

def roster_rows(masked_lines):
    '''抹号后的一块文字像一行一人的名单：至少 ROSTER_ROWS 行各带一个证件号、卡号或号码；或者有一行表头写着姓名、联系人
    这类，下面接着至少 ROSTER_ROWS 行格子数一样的表格行。不改 _roster（逐行的照旧）。'''

    lines = [str(line or '') for line in masked_lines or ()]
    if sum((1 for line in lines if _ROSTER.search(line) or _NUMBERS.search(line))) >= ROSTER_ROWS:
        return True
    for index, line in enumerate(lines):
        width = _cells(line)
        if width < 2 or not _ROW_NAME_HEAD.search(line):
            continue
        run = 0
        for other in lines[index + 1:]:
            if _cells(other) != width:
                break
            run += 1
        if run >= ROSTER_ROWS:
            return True
    return False

def generic(name):
    return re.sub('[^\\w]', '', str(name or '')).casefold() in GENERIC_NAMES

def member_label(index):
    '''成员A…成员Z，之后成员27、成员28。'''

    return '成员' + (ascii_uppercase[index] if index < 26 else str(index + 1))

NAME_MAX = 24
COMMON_WORDS = frozenset('哈哈 嘿嘿 呵呵 嘻嘻 嗯嗯 嗯呐 哦哦 好的 好滴 好吧 可以 收到 谢谢 没事 加油 晚安 早安 午安 你好 再见 拜拜\n随便 随缘 都行 算了 是的 对的 什么 一切 一样 一起 一点 一点点 自己 我们 你们 他们 她们 大家 别人 有人 没人\n今天 明天 昨天 现在 以后 从前 后来 周末 早上 中午 下午 晚上 夜里 春天 夏天 秋天 冬天 国庆 元旦 春节 过年 生日\n开心 快乐 幸福 平安 健康 顺利 简单 安静 淡定 自由 无聊 好奇 有趣 温柔 可爱 认真 努力 坚持 等待 想念 想着 想想 慢慢 好好 天天\n阳光 微笑 晴天 雨天 下雨 小雨 大雨 小雪 大雪 天空 大海 星星 月亮 太阳 云朵 风景 远方 时光 岁月 回忆 未来 梦想 希望 永远 流年 情绪 答案\n咖啡 奶茶 可乐 西瓜 橘子 柠檬 苹果 土豆 地瓜 番茄 坚果 糖果 布丁 饼干 猫咪 小猫 狗狗 小狗 兔子 熊猫 小鱼\n朋友 兄弟 姐妹 同事 室友 舍友 同桌 师兄 师姐 学长 学姐 邻居 客户 老乡 房东 司机 医生 快递 外卖\nthe and you me ok okay hi hello yes no good nice cool love happy lucky sunny star line clear code king queen\nboss bro sir null none test home work life hope free smile simple sweet angel music game fish cat dog apple time'.split())
_RESERVED = frozenset('我 你 他 她 对方 本人 成员 某人 撤回 已隐藏 已省略 手机号 电话 号码 邮箱 证件号 卡号 编号或口令 空消息\n引用 前文 正文 后文'.split()) | frozenset(_KINDS.values())
_LETTER = re.compile('[^\\W\\d_]')
_NOT_WORD = re.compile('[\\W_]')
_EDGES = re.compile('^[\\W_]+|[\\W_]+$')
_LABEL_LIKE = re.compile('^(?:成员|某人|关系)[a-z0-9]*$')
_NUMERAL = re.compile('^[零〇一二三四五六七八九十百千万两几]+[月号日点岁年天个]?$')
_INTERJECTION = re.compile('^[哈嘿呵嘻嗯哦噢喔啊呀吧呢嘛啦哇耶嗷唉哎嘤呜嗨哼]+$')
_GROUP = 64

def person_name(name):
    '''联系人的备注或昵称能否当作第三方的名字登记：至少两个字（纯字母的至少三个字母）、含文字（不是纯数字符号）、
    不长于 NAME_MAX，不是通用称呼、常用词、数字、语气词，也不是去标识自己用的占位和代称。'''

    name = str(name or '').strip()
    if not 2 <= len(name) <= NAME_MAX or generic(name) or not _LETTER.search(name):
        return False
    core = _NOT_WORD.sub('', name).casefold()
    if name.isascii() and len(core) < 3:
        return False
    return not (core in COMMON_WORDS or core in _RESERVED or _LABEL_LIKE.match(core) or _NUMERAL.match(core) or _INTERJECTION.match(core))

def _variants(raw):
    '''原样的名字，以及去掉首尾表情、符号的写法（备注「王五🏀」在正文里写作「王五」）。'''

    name = str(raw or '').strip()
    trimmed = _EDGES.sub('', name)
    return (name, trimmed) if trimmed and trimmed != name else (name,)

def _trie(names):
    '''一组名字编成按前缀合并的正则：同一位置先试较长的名字（「张三丰」先于「张三」）。'''

    root = {}
    for name in names:
        node = root
        for ch in name:
            node = node.setdefault(ch, {})
        node[''] = {}
    def build(node):
        branches = [re.escape(ch) + build(node[ch]) for ch in sorted(node) if ch]
        if not branches:
            return ''
        body = branches[0] if len(branches) == 1 else '(?:' + '|'.join(branches) + ')'
        return f'(?:{body})?' if '' in node else body

    firsts = sorted(root)
    parts = []
    for i in range(0, len(firsts), _GROUP):
        group = firsts[i:i + _GROUP]
        parts.append('(?=[' + ''.join(map(re.escape, group)) + '])' + build({ch: root[ch] for ch in group}))
    return '|'.join(parts)

class Contacts:
    '''账号联系人（第三方）的名字表：名字 → 联系人编号，同一个人的备注、昵称是同一个编号。

    groups：((编号, (备注, 昵称…)), …)。整张表编成一个正则，每次导出只编一次；
    纯字母的名字不分大小写，前后不能紧挨字母或数字（「Tom」不匹配「Tomorrow」）。'''

    def __init__(self, groups=()):
        self.key = {}
        for key, names in groups or ():
            for raw in names or ():
                if not isinstance(raw, str) or len(raw) > 128:
                    continue
                for name in _variants(raw):
                    if key and (person_name(name) or name == key and 2 <= len(key) <= 128):
                        self.key.setdefault(name.casefold() if name.isascii() else name, key)
        words = [n for n in self.key if not n.isascii()]
        latin = [n for n in self.key if n.isascii()]
        parts = [_trie(words)] if words else []
        if latin:
            parts.append('(?<![A-Za-z0-9])(?i:' + _trie(latin) + ')(?![A-Za-z0-9])')
        self.regex = re.compile('|'.join(parts)) if parts else None

    def lookup(self, found):
        return self.key.get(found) or self.key.get(found.casefold())


_HANDLE = re.compile(r'wxid_[\w.-]+|[a-z0-9_.-]{1,128}@(?:chatroom|openim)', re.I | re.ASCII)


class Deid:
    """Use stable labels inside a conversation, and never return raw message dictionaries."""

    def __init__(self, contacts, owner, session, alias):
        self.contacts = contacts
        self.labels = {session: '本群' if session.endswith('@chatroom') else '对方'}
        if owner:
            self.labels[owner] = '我'
        self.alias = alias
        self.count = self.used = self._after_secret = 0

    def _member(self, uid):
        if uid not in self.labels:
            self.labels[uid] = member_label(self.used)
            self.used += 1
        return self.labels[uid]

    def _body(self, text, name, speaker):
        text = str(text or '')
        secret = self._after_secret and _LONE_SECRET.fullmatch(text.strip())
        self._after_secret = 2 if _SECRET_HINT.search(text) else max(0, self._after_secret - 1)
        if secret:
            return '[已隐藏]'
        text = mask(text)
        if _roster(text) or roster_rows(text.splitlines()):
            return ROSTER_TEXT
        if self.contacts.regex:
            text = self.contacts.regex.sub(lambda m: self._member(self.contacts.lookup(m[0])), text)
        if name and person_name(name) and not self.contacts.lookup(name):
            text = text.replace(name, speaker)
        return _HANDLE.sub('[账号]', text)

    def project(self, msg):
        self.count += 1
        uid, name = msg.get('sender_wxid'), msg.get('sender') or ''
        kind = msg.get('kind', 'text')
        if kind == 'system':
            speaker = '系统'
        elif msg.get('is_sender'):
            speaker = '我'
        else:
            speaker = self._member(uid or self.contacts.lookup(name) or name or 'unknown')
        if kind in ('text', 'quote'):
            text = self._body(msg.get('text'), name, speaker)
        else:
            text = '[' + _KINDS.get(kind, '其他消息') + ']'
        # Whitelist instead of stripping a few known fields. New attachment metadata
        # and raw payloads can never flow through into a shareable document.
        result = {key:msg[key] for key in ('kind','type','type_name','time_str','create_time','is_sender') if key in msg}
        result.update(session=self.alias, sender=speaker, sender_wxid=self.alias.split('@')[0]+'_'+speaker,
                      local_id=self.count, server_id=str(self.count), shard=0, text=text, extra={}, resources=[])
        if quote := msg.get('quote'):
            result['quote'] = self.project(quote)
        if forward := msg.get('forward'):
            children = [self.project(m) for m in forward.get('messages', ())]
            result['forward'] = dict(title='转发的聊天记录', count=len(children), total=len(children), messages=children,
                                     truncated=bool(forward.get('truncated')))
        return result
