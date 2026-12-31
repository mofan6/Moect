"""Signed community directory. Legacy themes and separately listed host recipes share one revision."""
import base64
import json
import re
from urllib.parse import quote

from .online_protocol import digest, signed_payload
from .plugin_spec import MAX_LICENSE, MAX_THEME, validate_theme, validate_id, _unique
from . import plugin_contract as contract

CATALOG_PATH = 'plugins/catalog-v1.json'
MAX_CATALOG = 1024 * 1024
MAX_ZIP = 72 * 1024
INVALID = '插件目录无效。'


def validate_repo_name(repo):
    if (not isinstance(repo, str)
            or not re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?/[A-Za-z0-9_.-]{1,100}', repo)
            or repo.split('/')[1] in ('.', '..')):
        raise ValueError('需提供有效的 GitHub 仓库。')
    return repo


def validate_repo(repo, commit):
    validate_repo_name(repo)
    if not isinstance(commit, str) or not re.fullmatch('[0-9a-f]{40}', commit):
        raise ValueError('需提供有效的 GitHub 仓库与完整提交编号。')


def validate_release_tag(tag):
    if (not isinstance(tag, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.+/-]{0,127}', tag)
            or '..' in tag or any(not part or part.startswith('.') or part.endswith(('.', '.lock'))
                                  for part in tag.split('/'))):
        raise ValueError('GitHub 发布标签无效。')
    return tag


def release_reference(entry, tag):
    return dict(tag=validate_release_tag(tag), version=entry['theme']['version'], commit=entry['commit'])


def release_urls(catalog):
    """Optional links from a verified catalog never change the install receipt."""
    releases = catalog.get('releases')
    urls = {}
    if isinstance(releases, dict):
        for key, entry in catalog['plugins'].items():
            ref = releases.get(key)
            if entry['withdrawn'] or not isinstance(ref, dict):
                continue
            try:
                if ref == release_reference(entry, ref.get('tag')):
                    urls[key] = f"https://github.com/{entry['repo']}/releases/tag/{quote(ref['tag'], safe='')}"
            except ValueError:
                continue  # An invalid optional link falls back to the Moect mirror.
    return urls


def receipt_data(entry):
    clean = dict(entry, withdrawn=False)
    clean.pop('signature', None)
    schema='moect-theme-v1' if entry['theme']['type']=='theme' else 'moect-recipe-v1'
    return {'schema': schema, 'entry': clean}


def _json(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()


# The existing reviewer and signed v1 receipts call the descriptor "theme".
# Non-theme recipes travel in a sibling extensions table, invisible to older apps.
PUBLIC_RECIPES = frozenset({'assistant','knowledge'})
MAX_RECIPE = 32 * 1024


def public_manifest(raw, *, future=False):
    if len(raw)>MAX_THEME:
        raise ValueError(INVALID)
    item=json.loads(raw,object_pairs_hook=_unique)
    if not isinstance(item,dict):
        raise ValueError(INVALID)
    if item.get('type')=='theme':
        return validate_theme(raw)
    validate_id(item.get('id'))
    if item.get('type') not in PUBLIC_RECIPES and not future:
        raise ValueError('此功能类型尚未开放，请先完成主程序接口评审。')
    info=contract.describe(item)
    if item.keys()-info.keys():
        raise ValueError(INVALID)
    return item


def theme_spec(key, entry):
    if not isinstance(entry, dict) or entry.keys() != {
            'theme', 'repo', 'commit', 'size', 'sha256', 'files', 'withdrawn', 'signature'}:
        raise ValueError(INVALID)
    validate_repo(entry['repo'], entry['commit'])
    theme = public_manifest(_json(entry['theme']),future=True)
    if (theme['id'] != key or type(entry['withdrawn']) is not bool
            or type(entry['size']) is not int or not 0 < entry['size'] <= MAX_ZIP
            or not isinstance(entry['signature'], str) or len(entry['signature']) != 88):
        raise ValueError(INVALID)
    files = entry['files']
    if theme['type']!='theme' and theme['type'] not in PUBLIC_RECIPES:
        return contract.display_only(contract.describe(theme),False)
    limits = {'plugin.json': MAX_THEME, 'LICENSE': MAX_LICENSE}
    if theme['type'] in PUBLIC_RECIPES:
        limits['content.json']=MAX_RECIPE
    if not isinstance(files, dict) or files.keys() != limits.keys():
        raise ValueError(INVALID)
    for name, value in files.items():
        if (not isinstance(value, list) or len(value) != 2
                or type(value[0]) is not int or not 0 < value[0] <= limits[name]):
            raise ValueError(INVALID)
        digest(value[1])
    return dict(theme, filename=f"Moect-{key}-{theme['version']}.zip", size=entry['size'],
                sha256=digest(entry['sha256']), files=files, author=entry['repo'].split('/')[0],
                source=f"https://github.com/{entry['repo']}/tree/{entry['commit']}",
                receipt=_json(dict(entry, withdrawn=False)))


def read_theme_receipt(raw, key, public_key):
    if len(raw) > 16384:
        raise ValueError(INVALID)
    entry = json.loads(raw)
    spec = theme_spec(key, entry)
    # A single proof travels with the install, independent of later catalog revisions.
    signed_payload({'payload': base64.b64encode(_json(receipt_data(entry))).decode(),
                    'signature': entry['signature']}, public_key)
    return spec


def parse_catalog(raw, public_key):
    if len(raw) > MAX_CATALOG:
        raise ValueError(INVALID)
    data = signed_payload(json.loads(raw), public_key)
    if (not isinstance(data, dict) or data.get('schema') != 'moect-catalog-v1'
            or type(data.get('revision')) is not int or not 0 < data['revision'] < 10**16
            or not isinstance(data.get('plugins'), dict) or len(data['plugins']) > 512):
        raise ValueError(INVALID)
    extensions=data.get('extensions',{})
    if (not isinstance(extensions,dict) or len(data['plugins'])+len(extensions)>512
            or extensions.keys() & data['plugins'].keys()):
        raise ValueError(INVALID)
    entries={**data['plugins'],**extensions}
    for key,entry in entries.items():
        spec=theme_spec(key,entry)
        if key not in extensions and spec['type']!='theme':
            raise ValueError(INVALID)
    return dict({k:v for k,v in data.items() if k!='extensions'}, plugins=entries)


def encode_catalog(entries, revision):
    # V1 clients reject any unfamiliar field inside their theme entries.
    data=dict(schema='moect-catalog-v1', revision=revision, plugins={})
    for key,entry in entries.items():
        item=entry['theme']
        table='plugins' if item['type']=='theme' and 'platforms' not in item.get('compatibility',{}) else 'extensions'
        data.setdefault(table,{})[key]=entry
    return data
