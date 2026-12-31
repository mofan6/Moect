"""Host-owned capabilities. Catalogs choose recipes, never code or arbitrary permissions."""
import json
import re
from .plugin_spec import validate_version, validate_compatibility, _unique

AI = frozenset({'assistant', 'knowledge', 'reply'})
DATA = AI | {'media', 'theme'}
# Native libraries are trusted per engine; a new ID cannot load a new binary.
ENGINES = {'plus-bge': 'bge', 'plus-zipformer': 'voice'}
RESERVED = {**ENGINES, 'plus-assistant': 'assistant', 'plus-library': 'knowledge',
            'plus-reply': 'reply', 'plus-media': 'media', 'plus-dawn': 'theme', 'plus-spring': 'theme'}
# Each entry reflects the maximum scope available through the desktop handlers.
PERMISSIONS = {
    'assistant': ['所选聊天', '确认后调用模型'],
    'knowledge': ['所选聊天', '本地检索', '确认后调用模型'],
    'reply': ['所选聊天', '可选知识库', '确认后调用模型'],
    'media': ['本地图片', '更新指定归档', '后台检查'],
    'voice': ['本地语音转写'],
    'bge': ['本地检索'],
    'theme': [],
}

def check_identity(key, kind):
    if (not isinstance(kind, str) or not re.fullmatch('[a-z][a-z0-9-]{0,39}', kind)
            or kind != RESERVED.get(key,kind)):
        raise ValueError('插件功能类型已变更。')

def describe(spec):
    """Extract just the text and limits from an authenticated listing."""
    key,kind=spec['id'],spec['type']
    check_identity(key,kind)
    validate_version(spec['version'])
    rule=validate_compatibility(spec.get('compatibility',{}))
    for field,limit in (('name',32),('description',240)):
        text=spec[field]
        if not isinstance(text,str) or not text.strip() or len(text)>limit or not text.isprintable():
            raise ValueError('插件信息有误。')
    return dict(id=key,type=kind,name=spec['name'],description=spec['description'],
                version=spec['version'],compatibility=rule)

def display_only(metadata, paid):
    # Unknown capabilities are visible, without a file map, paths or executable entry.
    return dict(metadata, paid=paid, listingOnly=True, files={}, size=0)

def validate_recipe(kind, raw):
    data=json.loads(raw,object_pairs_hook=_unique)
    if not isinstance(data,dict):
        raise ValueError('插件设置必须为对象。')
    if kind in AI:
        tasks=data.get('tasks')
        prompt=data.get('instructions')
        if (set(data)!={'tasks','instructions'} or not isinstance(prompt,str)
                or not prompt.strip() or len(prompt)>4096
                or not isinstance(tasks,list) or not 1<=len(tasks)<=8):
            raise ValueError('请检查 AI 插件的指令和任务。')
        names=set()
        for task in tasks:
            if (not isinstance(task,list) or len(task)!=2
                    or not all(isinstance(v,str) and v.strip() for v in task)
                    or not task[0].isprintable() or len(task[0])>12 or len(task[1])>4096 or task[0] in names):
                raise ValueError('请检查 AI 插件的任务名称和说明。')
            names.add(task[0])
    elif kind=='media':
        intervals=data.get('intervals')
        if (set(data)!={'intervals','defaultInterval'} or not isinstance(intervals,list)
                or not 1<=len(intervals)<=12 or not all(type(i) is int and 15<=i<=10080 for i in intervals)
                or sorted(set(intervals))!=intervals or type(data['defaultInterval']) is not int
                or data['defaultInterval'] not in intervals):
            raise ValueError('请检查媒体归档的检查间隔。')
    return data
